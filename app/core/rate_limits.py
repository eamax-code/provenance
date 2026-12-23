"""Fixed-window rate limits, shared by every API replica.

On PostgreSQL (or with RATE_LIMIT_STORE=database) each check is one atomic upsert on
`rate_limit_counters` (key, window start) -> count, so two replicas count together. With
RATE_LIMIT_STORE=memory, or on SQLite under the default "auto", counters stay in process memory.

If the database cannot be reached, a check falls back to this process's memory counter and logs a
warning at most once a minute: limits then hold per replica rather than failing every request.
See docs/operations.md.
"""

from __future__ import annotations

import logging
import threading
import time
from dataclasses import dataclass

from sqlalchemy.exc import SQLAlchemyError

logger = logging.getLogger("app.rate_limits")

STORES = ("auto", "memory", "database")
_store = "auto"
_warned_at = 0.0
_checks = 0
CLEANUP_EVERY = 1000  # checks per process between deletions of finished windows
KEEP_SECONDS = 2 * 86400  # longer than the longest window (a day)


def configure(store: str) -> None:
    """Where counters live: "auto" (the database on PostgreSQL), "memory" or "database"."""
    global _store
    if store not in STORES:
        raise ValueError(f"rate_limit_store must be one of {STORES}")
    _store = store


@dataclass
class RateDecision:
    allowed: bool
    limit: int
    remaining: int
    retry_after_seconds: int


def _engine():
    if _store == "memory":
        return None
    from app.db.session import control_engine, get_engine

    if _store == "auto" and get_engine().dialect.name != "postgresql":
        return None
    return control_engine()  # its own small pool: request handlers cannot starve it


class FixedWindowRateLimiter:
    def __init__(self, window_seconds: int = 60, name: str | None = None) -> None:
        self.window_seconds = window_seconds
        self.name = name or f"w{window_seconds}"
        self._lock = threading.Lock()
        self._counters: dict[str, tuple[int, int]] = {}  # key -> (window_start, count)

    def check(self, key: str, limit: int, now: float | None = None) -> RateDecision:
        current = now if now is not None else time.time()
        window_start = int(current // self.window_seconds) * self.window_seconds
        retry_after = max(1, int(window_start + self.window_seconds - current) + 1)
        engine = _engine()
        if engine is not None:
            try:
                count = self._count_in_db(engine, key, window_start, current, limit)
                if count is None:  # F-044: a refused request is not counted
                    return RateDecision(False, limit, 0, retry_after)
                return RateDecision(True, limit, limit - count, 0)
            except SQLAlchemyError as exc:
                _warn_outage(exc)
        return self._check_memory(key, limit, window_start, retry_after)

    def peek(self, key: str, now: float | None = None) -> int:
        """This window's count for a key, without adding to it (SEC-01 L-4: block an address
        that has failed too often before even comparing what it sent)."""
        current = now if now is not None else time.time()
        window_start = int(current // self.window_seconds) * self.window_seconds
        engine = _engine()
        if engine is not None:
            try:
                from sqlalchemy import select

                from app.db.models import RateLimitCounter

                with engine.connect() as conn:
                    found = conn.execute(select(RateLimitCounter.count).where(
                        RateLimitCounter.key == f"{self.name}:{key}",
                        RateLimitCounter.window_start == window_start)).scalar()  # fmt: skip
                return int(found or 0)
            except SQLAlchemyError as exc:
                _warn_outage(exc)
        with self._lock:
            start, count = self._counters.get(key, (window_start, 0))
            return count if start == window_start else 0

    def _count_in_db(self, engine, key: str, window_start: int, current: float,
                     limit: int | None = None) -> int | None:  # fmt: skip
        """Add this request to the window's count and return it; None, adding nothing, when the
        count already reached the limit (F-044, QA 23 Dec: refused requests are not counted)."""
        from sqlalchemy import delete

        from app.db.models import RateLimitCounter

        if engine.dialect.name == "postgresql":
            from sqlalchemy.dialects.postgresql import insert
        else:
            from sqlalchemy.dialects.sqlite import insert
        stmt = insert(RateLimitCounter).values(
            key=f"{self.name}:{key}", window_start=window_start, count=1
        )
        stmt = stmt.on_conflict_do_update(
            index_elements=["key", "window_start"],
            set_={"count": RateLimitCounter.count + 1},
            where=(RateLimitCounter.count < limit) if limit is not None else None,
        ).returning(RateLimitCounter.count)
        global _checks
        _checks += 1
        with engine.begin() as conn:
            count = conn.execute(stmt).scalar_one_or_none()
            if _checks % CLEANUP_EVERY == 0:
                conn.execute(
                    delete(RateLimitCounter).where(
                        RateLimitCounter.window_start < int(current) - KEEP_SECONDS
                    )
                )
        return None if count is None else int(count)

    def refund(self, key: str, now: float | None = None) -> None:
        """Take back one counted request in the current window (F-044: a request the API went on to
        refuse, 403 or 429 for the quota, does not use up the rate)."""
        current = now if now is not None else time.time()
        window_start = int(current // self.window_seconds) * self.window_seconds
        engine = _engine()
        if engine is not None:
            try:
                from sqlalchemy import update

                from app.db.models import RateLimitCounter

                with engine.begin() as conn:
                    conn.execute(update(RateLimitCounter).where(
                        RateLimitCounter.key == f"{self.name}:{key}",
                        RateLimitCounter.window_start == window_start,
                        RateLimitCounter.count > 0,
                    ).values(count=RateLimitCounter.count - 1))  # fmt: skip
                return
            except SQLAlchemyError as exc:
                _warn_outage(exc)
        with self._lock:
            start, count = self._counters.get(key, (window_start, 0))
            if start == window_start and count > 0:
                self._counters[key] = (start, count - 1)

    def _check_memory(self, key: str, limit: int, window_start: int, retry_after: int):
        with self._lock:
            start, count = self._counters.get(key, (window_start, 0))
            if start != window_start:
                start, count = window_start, 0
            if count >= limit:
                self._counters[key] = (start, count)
                return RateDecision(False, limit, 0, retry_after)
            count += 1
            self._counters[key] = (start, count)
            if len(self._counters) > 50_000:
                stale = [k for k, (s, _) in self._counters.items() if s != window_start]
                for k in stale:
                    self._counters.pop(k, None)
            return RateDecision(True, limit, limit - count, 0)

    def reset(self) -> None:
        """Clear this limiter's counters, in memory and in the shared table (tests, operators)."""
        with self._lock:
            self._counters.clear()
        engine = _engine()
        if engine is None:
            return
        from sqlalchemy import delete

        from app.db.models import RateLimitCounter

        try:
            with engine.begin() as conn:
                conn.execute(
                    delete(RateLimitCounter).where(RateLimitCounter.key.startswith(self.name + ":"))
                )
        except SQLAlchemyError as exc:
            _warn_outage(exc)


def _warn_outage(exc: Exception) -> None:
    global _warned_at
    now = time.monotonic()
    if now - _warned_at >= 60:
        _warned_at = now
        logger.warning(
            "rate-limit store unavailable; limits are per replica until it returns",
            extra={"extra_fields": {"error": type(exc).__name__}},
        )


def holds_raw_identifier(key: str) -> bool:
    """True when a counter key ends in an IP address or contains an email address.

    Keys are "<limiter>:<prefix>:<caller>"; callers are API key ids or salted hashes
    (dependencies.ip_key), never an address. Used by the purge and by the privacy test.
    """
    import ipaddress

    if "@" in key:
        return True
    for i, ch in enumerate(key):
        if ch == ":":
            try:
                ipaddress.ip_address(key[i + 1 :])
                return True
            except ValueError:
                continue
    return False


def purge_raw_identifiers(engine) -> int:
    """Delete counter rows whose key holds an IP or email address (2026-11-23 hashing change)."""
    from sqlalchemy import delete, select

    from app.db.models import RateLimitCounter

    with engine.begin() as conn:
        keys = {k for (k,) in conn.execute(select(RateLimitCounter.key).distinct())}
        bad = sorted(k for k in keys if holds_raw_identifier(k))
        for i in range(0, len(bad), 500):
            conn.execute(delete(RateLimitCounter).where(RateLimitCounter.key.in_(bad[i : i + 500])))
    return len(bad)
