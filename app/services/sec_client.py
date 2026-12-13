"""HTTP client for official SEC endpoints following SEC fair-access guidance.

- Descriptive User-Agent with contact email (required).
- Minimum interval between requests (default 0.25s = 4 req/s) via a process-wide lock.
- ETag / Last-Modified conditional requests with an on-disk JSON cache.
- Exponential backoff with jitter on 429/500/502/503/504 and 408; honours Retry-After.
- Bounded response size and timeouts. Never logs secrets.
"""

from __future__ import annotations

import hashlib
import json
import logging
import random
import re
import threading
import time
import uuid
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import httpx

from app.core.config import Settings
from app.core.logging import log_event

logger = logging.getLogger("app.sec_client")

RETRY_STATUSES = {408, 429, 500, 502, 503, 504}


class SecClientError(Exception):
    def __init__(self, message: str, status_code: int | None = None, url: str = "") -> None:
        super().__init__(message)
        self.status_code = status_code
        self.url = url


class SecNotFound(SecClientError):
    pass


class SecHalted(SecClientError):
    """Every SEC read on this machine is stopped after a second 403 within 24 hours, until the
    halt file is removed by hand once the cause is reviewed."""


class SecUnavailable(SecClientError):
    pass


@dataclass
class SecMetrics:
    """Cumulative outcome counters for one client; callers diff snapshots per run."""

    requests: int = 0
    retries: int = 0
    errors: int = 0
    cached: int = 0
    duration_ms: int = 0
    # "submissions 200", "archives 404", "companyfacts network": responses by endpoint and status
    by_endpoint: dict[str, int] = field(default_factory=dict)

    def count(self, url: str, status: int | str) -> None:
        key = f"{endpoint_kind(url)} {status}"
        self.by_endpoint[key] = self.by_endpoint.get(key, 0) + 1

    def snapshot(self) -> SecMetrics:
        return SecMetrics(
            self.requests,
            self.retries,
            self.errors,
            self.cached,
            self.duration_ms,
            dict(self.by_endpoint),
        )

    def delta(self, before: SecMetrics) -> dict:
        changed = {
            k: n - before.by_endpoint.get(k, 0)
            for k, n in self.by_endpoint.items()
            if n != before.by_endpoint.get(k, 0)
        }
        return {
            "requests": self.requests - before.requests,
            "retries": self.retries - before.retries,
            "errors": self.errors - before.errors,
            "cached": self.cached - before.cached,
            "duration_ms": self.duration_ms - before.duration_ms,
            "by_endpoint": changed,
        }


def endpoint_kind(url: str) -> str:
    """Which SEC endpoint a URL is, for the per-endpoint request counts."""
    path = url.split("://", 1)[-1]
    for marker, kind in (
        ("/submissions/", "submissions"),
        ("/api/xbrl/companyfacts/", "companyfacts"),
        ("/api/xbrl/", "xbrl"),
        ("company_tickers", "tickers"),
        ("/Archives/edgar/daily-index/", "daily-index"),
        ("/Archives/edgar/full-index/", "full-index"),
        ("/Archives/", "archives"),
        ("/cgi-bin/browse-edgar", "current-feed"),
        ("bulkdata", "bulk"),
    ):
        if marker in path:
            return kind
    return "other"


@dataclass
class SecResponse:
    url: str
    status_code: int
    data: Any
    fetched_at: datetime
    from_cache: bool
    etag: str | None
    last_modified: datetime | None
    payload_hash: str
    retries: int


def normalize_cik(value: str | int) -> str:
    """Normalize a CIK to a 10-digit zero-padded string. Raises ValueError if invalid."""
    text = str(value).strip()
    if text.lower().startswith("cik"):
        text = text[3:]
    if not text or not text.isdigit() or len(text) > 10:
        raise ValueError("CIK must be 1-10 digits")
    if int(text) == 0:
        raise ValueError("CIK must be a positive integer")
    return text.zfill(10)


def is_cik_like(value: str) -> bool:
    try:
        normalize_cik(value)
        return True
    except ValueError:
        return False


def submissions_url(cik: str, base: str = "https://data.sec.gov") -> str:
    return f"{base}/submissions/CIK{normalize_cik(cik)}.json"


def company_facts_url(cik: str, base: str = "https://data.sec.gov") -> str:
    return f"{base}/api/xbrl/companyfacts/CIK{normalize_cik(cik)}.json"


def ticker_exchange_url(base: str = "https://www.sec.gov") -> str:
    return f"{base}/files/company_tickers_exchange.json"


def company_filings_url(cik: str, base: str = "https://www.sec.gov") -> str:
    """The company's folder in the EDGAR archive, which lists every filing (UXA-1: links go to
    sec.gov/Archives only, not the EDGAR search pages)."""
    return f"{base}/Archives/edgar/data/{int(normalize_cik(cik))}/"


def filing_index_url(cik: str, accession_number: str, base: str = "https://www.sec.gov") -> str:
    cik_int = str(int(normalize_cik(cik)))
    acc_nodash = accession_number.replace("-", "")
    return f"{base}/Archives/edgar/data/{cik_int}/{acc_nodash}/{accession_number}-index.html"


def _parse_http_date(value: str | None) -> datetime | None:
    if not value:
        return None
    from email.utils import parsedate_to_datetime

    try:
        dt = parsedate_to_datetime(value)
    except (TypeError, ValueError):
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=UTC)
    return dt.astimezone(UTC)


class _IntervalLimiter:
    """Process-wide minimum interval between SEC requests."""

    def __init__(self, min_interval: float) -> None:
        self.min_interval = min_interval
        self._lock = threading.Lock()
        self._next_allowed = 0.0

    def wait(self) -> None:
        with self._lock:
            now = time.monotonic()
            delay = self._next_allowed - now
            if delay > 0:
                time.sleep(delay)
                now = time.monotonic()
            self._next_allowed = now + self.min_interval


# the only links shown to users: filings and their documents (scripts check links against it)
ARCHIVES_BASE = "https://www.sec.gov/Archives/"
_ARCHIVE_DOC = re.compile(r"^https://www\.sec\.gov/Archives/edgar/data/\d+/\d{18}/[^/]+$")


def _immutable(url: str) -> bool:
    """A document inside one filing's folder (its index page included): fixed once filed."""
    return bool(_ARCHIVE_DOC.match(url))


# The machine-wide budget never exceeds this, whatever a process's settings ask (8 Dec 2026: four
# readers at about 5 a second together got a 403; the plan's fair-access budget is 4 a second).
MACHINE_MAX_PER_SECOND = 4.0
FORBIDDEN_PAUSE_SECONDS = 600
HALT_WINDOW_SECONDS = 24 * 3600

# Not every 403 from SEC is about our rate (14 Dec 2026: an unpublished daily index answered 403
# with S3's AccessDenied XML, was counted as a rate 403, paused every reader 10 minutes, and the
# next request's 403 halted staging). SEC's rate block is its own page; a missing object in the
# Archives is S3's error document. A 403 that is neither counts as missing, but three of them on
# different URLs within a minute are treated as a rate block, so a change to SEC's page never lets
# us keep hammering; and ten missing objects on different URLs within a minute are too (a normal
# run sees a handful at most: a burst means something is wrong at SEC's edge, and stopping is the
# safe failure).
RATE_403_MARKERS = (b"request rate threshold exceeded", b"undeclared automated tool")
MISSING_403_MARKERS = (b"<code>accessdenied</code>", b"<code>nosuchkey</code>")
UNCLASSIFIED_403_LIMIT = 3
MISSING_403_LIMIT = 10
BURST_403_WINDOW_SECONDS = 60


def classify_403(body: bytes) -> str:
    """Which 403 this is: "rate" (SEC's rate-limit page), "missing" (S3's error document), or
    "unclassified"."""
    head = body[:8192].lower()
    if any(m in head for m in RATE_403_MARKERS):
        return "rate"
    if any(m in head for m in MISSING_403_MARKERS):
        return "missing"
    return "unclassified"


class MachineLimiter:
    """One request budget for every process on this machine that uses the SEC contact UA (SEC
    fair access allows 10 requests a second; this machine keeps to MACHINE_MAX_PER_SECOND). The
    next allowed time is kept in a small file under an exclusive lock; a 429 or 403 from SEC
    pauses every process, not only the one that got it. A second 403 within 24 hours writes
    <rate file>.halt, and every process stops reading SEC (SecHalted) until it is removed."""

    def __init__(self, path: str | Path, max_per_second: float) -> None:
        self.path = Path(path).expanduser()
        self.interval = 1.0 / min(max_per_second, MACHINE_MAX_PER_SECOND)
        self.halt_path = self.path.with_name(self.path.name + ".halt")
        self.forbidden_path = self.path.with_name(self.path.name + ".403")
        self.unclassified_path = self.path.with_name(self.path.name + ".403u")
        self.missing_path = self.path.with_name(self.path.name + ".403m")

    def check_halt(self) -> None:
        if self.halt_path.exists():
            raise SecHalted(
                f"SEC reads halted after a second 403 within 24 hours; remove {self.halt_path} "
                "once the cause is reviewed",
                status_code=403,
            )

    def on_403(self, url: str, body: bytes) -> bool:
        """Record a 403 from SEC; True when it is a rate block (paused, and counted toward the
        halt), False when it means the object is missing. Every 403 is logged with its URL and
        the start of its body, so the next one can be traced."""
        kind = classify_403(body)
        if kind == "unclassified" and self._burst(self.unclassified_path, url,
                                                  UNCLASSIFIED_403_LIMIT):  # fmt: skip
            kind = "unclassified-burst"
        elif kind == "missing" and self._burst(self.missing_path, url, MISSING_403_LIMIT):
            kind = "missing-burst"
        log_event(logger, logging.WARNING, "sec 403", url=url, kind=kind,
                  body_head=body[:200].decode("utf-8", "replace"))  # fmt: skip
        if kind in ("rate", "unclassified-burst", "missing-burst"):
            self.forbidden()
            return True
        return False

    def _burst(self, path: Path, url: str, limit: int) -> bool:
        """Whether this 403 makes `limit` of its kind on different URLs within
        BURST_403_WINDOW_SECONDS (kept in a file per kind under a lock: every process counts)."""
        import fcntl

        now = time.time()
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with open(path, "a+") as fh:
            fcntl.flock(fh, fcntl.LOCK_EX)
            try:
                fh.seek(0)
                seen = []
                for line in fh.read().splitlines():
                    at, _, seen_url = line.partition(" ")
                    try:
                        if now - float(at) < BURST_403_WINDOW_SECONDS:
                            seen.append((float(at), seen_url))
                    except ValueError:
                        continue
                seen.append((now, url))
                fh.seek(0)
                fh.truncate()
                fh.write("".join(f"{t!r} {u}\n" for t, u in seen))
                fh.flush()
            finally:
                fcntl.flock(fh, fcntl.LOCK_UN)
        return len({u for _, u in seen}) >= limit

    def forbidden(self) -> None:
        """A 403 from SEC: pause every process; a second one within 24 hours halts them all."""
        import fcntl

        now = time.time()
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with open(self.forbidden_path, "a+") as fh:  # under a lock: two 403s at once both count
            fcntl.flock(fh, fcntl.LOCK_EX)
            try:
                fh.seek(0)
                seen = []
                for x in fh.read().split():
                    try:
                        seen.append(float(x))
                    except ValueError:
                        continue
                recent = [t for t in seen if now - t < HALT_WINDOW_SECONDS]
                fh.seek(0)
                fh.truncate()
                fh.write("".join(f"{t!r}\n" for t in [*recent, now]))
                fh.flush()
                if recent:
                    self.halt_path.write_text(f"403 at {now!r}; earlier 403 at {recent[-1]!r}\n")
            finally:
                fcntl.flock(fh, fcntl.LOCK_UN)
        self.pause(FORBIDDEN_PAUSE_SECONDS)

    def _locked(self, update) -> None:
        import fcntl

        self.path.parent.mkdir(parents=True, exist_ok=True)
        with open(self.path, "a+") as fh:
            fcntl.flock(fh, fcntl.LOCK_EX)
            try:
                fh.seek(0)
                raw = fh.read().strip()
                try:
                    nxt = float(raw) if raw else 0.0
                except ValueError:
                    nxt = 0.0
                new = update(nxt)
                fh.seek(0)
                fh.truncate()
                fh.write(repr(new))
                fh.flush()
            finally:
                fcntl.flock(fh, fcntl.LOCK_UN)

    def wait(self) -> None:
        self.check_halt()

        def take(nxt: float) -> float:
            now = time.time()
            if nxt > now:
                time.sleep(min(nxt - now, 900))
                now = time.time()
            return now + self.interval

        self._locked(take)

    def pause(self, seconds: float) -> None:
        self._locked(lambda nxt: max(nxt, time.time() + seconds))


_limiters: dict[float, _IntervalLimiter] = {}
_limiters_lock = threading.Lock()


def _shared_limiter(min_interval: float) -> _IntervalLimiter:
    with _limiters_lock:
        if min_interval not in _limiters:
            _limiters[min_interval] = _IntervalLimiter(min_interval)
        return _limiters[min_interval]


class SecClient:
    def __init__(
        self,
        settings: Settings,
        http: httpx.Client | None = None,
        sleep=time.sleep,
        cache_dir: str | Path | None = None,
    ) -> None:
        ua = settings.sec_user_agent
        if not ua or "contact=" not in ua:
            raise ValueError("SEC_USER_AGENT must include a product name and contact=<email>")
        self.settings = settings
        self._sleep = sleep
        self._limiter = _shared_limiter(settings.sec_min_request_interval_seconds)
        # the 403 record and the halt file are a safety stop, kept at any rate setting, 0
        # included (PM, 11 Dec); the pacing is used only when a rate is set
        rate = settings.sec_max_requests_per_second
        self._state = MachineLimiter(settings.sec_rate_file,
                                     rate if rate > 0 else MACHINE_MAX_PER_SECOND)  # fmt: skip
        self._machine = self._state if rate > 0 else None
        self._cache_dir = Path(cache_dir or settings.sec_cache_dir)
        self.metrics = SecMetrics()
        self._own_http = http is None
        self.http = http or httpx.Client(
            timeout=httpx.Timeout(settings.sec_timeout_seconds, connect=10.0),
            headers={
                "User-Agent": ua,
                "Accept": "application/json",
                "Accept-Encoding": "gzip, deflate",
            },
            follow_redirects=False,
        )

    def close(self) -> None:
        if self._own_http:
            self.http.close()

    def with_retries(self, retries: int) -> SecClient:
        """The same connection, pacing and cache, giving up after `retries` retries."""
        return SecClient(
            self.settings.model_copy(update={"sec_max_retries": retries}),
            http=self.http, sleep=self._sleep, cache_dir=self._cache_dir,
        )  # fmt: skip

    # -- cache -------------------------------------------------------------------------
    # The cache is gzipped JSON (<sha256 of the URL>.json.gz, about 11 times smaller); entries
    # written before 8 Dec 2026 are plain <sha256>.json and are still read (scripts/
    # gzip_sec_cache.py converts them).
    def _cache_path(self, url: str) -> Path:
        name = hashlib.sha256(url.encode("utf-8")).hexdigest()
        return self._cache_dir / f"{name}.json.gz"

    def _legacy_cache_path(self, url: str) -> Path:
        return self._cache_path(url).with_suffix("")  # <sha256>.json

    def _cache_read(self, url: str) -> dict | None:
        import gzip

        path = self._cache_path(url)
        try:
            if path.exists():
                with gzip.open(path, "rt", encoding="utf-8") as fh:
                    return json.load(fh)
            legacy = self._legacy_cache_path(url)
            if legacy.exists():
                return json.loads(legacy.read_text("utf-8"))
        except (OSError, ValueError, EOFError):
            return None
        return None

    def _cache_write(self, url: str, entry: dict) -> None:
        import gzip

        try:
            self._cache_dir.mkdir(parents=True, exist_ok=True)
            path = self._cache_path(url)
            tmp = path.with_name(path.name + ".tmp")
            with gzip.open(tmp, "wt", encoding="utf-8") as fh:
                json.dump(entry, fh)
            tmp.replace(path)
            self._legacy_cache_path(url).unlink(missing_ok=True)  # never a stale plain copy
        except OSError as exc:  # cache is best effort
            log_event(logger, logging.WARNING, "sec cache write failed", error=str(exc))

    # -- fetch -------------------------------------------------------------------------
    def get_json(self, url: str) -> SecResponse:
        return self._get(url, as_text=False)

    def get_text(self, url: str, store: bool = True) -> SecResponse:
        """An EDGAR document (HTML or text) as a string in `data`, cached like JSON. With store
        False the response is read but not written to the cache (an existing entry still
        serves): for bulk reads whose documents are parsed once and not kept (AV-14, AV-17)."""
        return self._get(url, as_text=True, store=store)

    def _get(self, url: str, as_text: bool, store: bool = True) -> SecResponse:
        cached = self._cache_read(url)
        headers: dict[str, str] = {"Accept": "text/html, text/plain"} if as_text else {}
        if cached:
            if cached.get("etag"):
                headers["If-None-Match"] = cached["etag"]
            if cached.get("last_modified_raw"):
                headers["If-Modified-Since"] = cached["last_modified_raw"]

        if cached and _immutable(url):  # a filed document never changes: no request at all
            self.metrics.cached += 1
            return SecResponse(
                url=url,
                status_code=304,
                data=cached["body"],
                fetched_at=datetime.now(UTC),
                from_cache=True,
                etag=cached.get("etag"),
                last_modified=_parse_http_date(cached.get("last_modified_raw")),
                payload_hash=cached["payload_hash"],
                retries=0,
            )
        correlation_id = f"sec_{uuid.uuid4().hex[:12]}"
        attempt = 0
        while True:
            self._state.check_halt()  # every request, whatever the rate setting
            self._limiter.wait()
            if self._machine:
                self._machine.wait()
            started = time.monotonic()
            self.metrics.requests += 1
            if attempt > 0:
                self.metrics.retries += 1
            try:
                resp = self.http.get(url, headers=headers)
            except httpx.HTTPError as exc:
                duration = time.monotonic() - started
                self.metrics.duration_ms += int(duration * 1000)
                self.metrics.count(url, "network")
                log_event(
                    logger,
                    logging.WARNING,
                    "sec request error",
                    url=url,
                    error=type(exc).__name__,
                    attempt=attempt,
                    duration_ms=round(duration * 1000),
                    correlation_id=correlation_id,
                )
                if attempt >= self.settings.sec_max_retries:
                    raise SecUnavailable("SEC endpoint unavailable after retries", url=url) from exc
                self._sleep(self._backoff(attempt, None))
                attempt += 1
                continue

            duration = time.monotonic() - started
            self.metrics.duration_ms += int(duration * 1000)
            self.metrics.count(url, resp.status_code)
            log_event(
                logger,
                logging.INFO,
                "sec request",
                url=url,
                status=resp.status_code,
                attempt=attempt,
                duration_ms=round(duration * 1000),
                correlation_id=correlation_id,
            )
            now = datetime.now(UTC)

            if resp.status_code == 304 and cached:
                self.metrics.cached += 1
                return SecResponse(
                    url=url,
                    status_code=304,
                    data=cached["body"],
                    fetched_at=now,
                    from_cache=True,
                    etag=cached.get("etag"),
                    last_modified=_parse_http_date(cached.get("last_modified_raw")),
                    payload_hash=cached["payload_hash"],
                    retries=attempt,
                )
            # A 403 for our rate: every process backs off, and a second within 24 hours halts
            # them all (at any rate setting). A 403 for a missing object is a not-found.
            if resp.status_code == 403 and not self._state.on_403(url, resp.content):
                self.metrics.errors += 1
                raise SecNotFound("Not found at SEC (403)", status_code=403, url=url)
            if resp.status_code == 429 and self._machine:
                self._machine.pause(30)
            if resp.status_code in RETRY_STATUSES:
                if attempt >= self.settings.sec_max_retries:
                    self.metrics.errors += 1
                    raise SecUnavailable(
                        f"SEC endpoint returned {resp.status_code} after retries",
                        status_code=resp.status_code,
                        url=url,
                    )
                self._sleep(self._backoff(attempt, resp.headers.get("Retry-After")))
                attempt += 1
                continue
            if resp.status_code == 404:
                self.metrics.errors += 1
                raise SecNotFound("Resource not found at SEC", status_code=404, url=url)
            if resp.status_code >= 400:
                self.metrics.errors += 1
                raise SecClientError(
                    f"SEC endpoint returned {resp.status_code}",
                    status_code=resp.status_code,
                    url=url,
                )
            if resp.status_code in (301, 302, 303, 307, 308):
                raise SecClientError(
                    "Unexpected redirect from SEC endpoint", status_code=resp.status_code, url=url
                )

            body_bytes = resp.content
            if len(body_bytes) > self.settings.sec_max_response_bytes:
                raise SecClientError("SEC response exceeded size limit", url=url)
            if as_text:
                data = body_bytes.decode(resp.encoding or "utf-8", errors="replace")
            else:
                try:
                    data = json.loads(body_bytes)
                except ValueError as exc:
                    raise SecClientError("SEC response was not valid JSON", url=url) from exc

            payload_hash = hashlib.sha256(body_bytes).hexdigest()
            etag = resp.headers.get("ETag")
            lm_raw = resp.headers.get("Last-Modified")
            if store:
                self._cache_write(
                    url,
                    {
                        "etag": etag,
                        "last_modified_raw": lm_raw,
                        "body": data,
                        "payload_hash": payload_hash,
                        "fetched_at": now.isoformat(),
                    },
                )
            return SecResponse(
                url=url,
                status_code=resp.status_code,
                data=data,
                fetched_at=now,
                from_cache=False,
                etag=etag,
                last_modified=_parse_http_date(lm_raw),
                payload_hash=payload_hash,
                retries=attempt,
            )

    def _backoff(self, attempt: int, retry_after: str | None) -> float:
        if retry_after:
            try:
                return min(float(retry_after), 120.0)
            except ValueError:
                parsed = _parse_http_date(retry_after)
                if parsed:
                    return max(0.0, min((parsed - datetime.now(UTC)).total_seconds(), 120.0))
        base = min(60.0, 1.0 * (2**attempt))
        return base + random.uniform(0, base * 0.25)

    # -- bulk files --------------------------------------------------------------------------
    def download_file(self, url: str, dest: Path, max_bytes: int | None = None) -> dict:
        """Stream a large SEC file to disk under the same fair-access rules as get_json.

        Sends If-Modified-Since when a previous copy exists and keeps it on 304. Returns
        {"path", "bytes", "last_modified", "from_cache"}. Retries 408/429/5xx with backoff.
        """
        dest = Path(dest)
        meta_path = dest.with_suffix(dest.suffix + ".meta.json")
        limit = max_bytes or self.settings.sec_bulk_max_bytes
        headers = {"Accept": "application/zip, */*"}
        meta = {}
        if dest.exists() and meta_path.exists():
            try:
                meta = json.loads(meta_path.read_text("utf-8"))
            except ValueError:
                meta = {}
            if meta.get("last_modified_raw"):
                headers["If-Modified-Since"] = meta["last_modified_raw"]
        attempt = 0
        while True:
            self._state.check_halt()  # every request, whatever the rate setting
            self._limiter.wait()
            if self._machine:
                self._machine.wait()
            self.metrics.requests += 1
            if attempt:
                self.metrics.retries += 1
            started = time.monotonic()
            tmp = dest.with_suffix(dest.suffix + ".part")
            try:
                with self.http.stream("GET", url, headers=headers) as resp:
                    status = resp.status_code
                    self.metrics.count(url, status)
                    if status == 403 and not self._state.on_403(url, resp.read()):
                        self.metrics.errors += 1
                        raise SecNotFound("Bulk file not found at SEC (403)", status_code=403,
                                          url=url)  # fmt: skip
                    if status == 429 and self._machine:
                        self._machine.pause(30)
                    if status == 304 and dest.exists():
                        self.metrics.cached += 1
                        return {
                            "path": dest,
                            "bytes": dest.stat().st_size,
                            "last_modified": _parse_http_date(meta.get("last_modified_raw")),
                            "from_cache": True,
                        }
                    if status in RETRY_STATUSES:
                        retry_after = resp.headers.get("Retry-After")
                    elif status == 404:
                        self.metrics.errors += 1
                        raise SecNotFound("Bulk file not found at SEC", status_code=404, url=url)
                    elif status != 200:
                        self.metrics.errors += 1
                        raise SecClientError(
                            f"SEC bulk download returned {status}", status_code=status, url=url
                        )
                    else:
                        dest.parent.mkdir(parents=True, exist_ok=True)
                        size = 0
                        with tmp.open("wb") as fh:
                            for chunk in resp.iter_bytes(1024 * 1024):
                                size += len(chunk)
                                if size > limit:
                                    raise SecClientError(
                                        "SEC bulk file exceeded size limit", url=url
                                    )
                                fh.write(chunk)
                        tmp.replace(dest)
                        lm_raw = resp.headers.get("Last-Modified")
                        meta_path.write_text(
                            json.dumps({"url": url, "last_modified_raw": lm_raw}), "utf-8"
                        )
                        self.metrics.duration_ms += int((time.monotonic() - started) * 1000)
                        log_event(logger, logging.INFO, "sec bulk downloaded", url=url, bytes=size)
                        return {
                            "path": dest,
                            "bytes": size,
                            "last_modified": _parse_http_date(lm_raw),
                            "from_cache": False,
                        }
            except httpx.HTTPError as exc:
                tmp.unlink(missing_ok=True)
                retry_after = None
                if attempt >= self.settings.sec_max_retries:
                    self.metrics.errors += 1
                    raise SecUnavailable("SEC bulk download failed after retries", url=url) from exc
            except SecClientError:
                tmp.unlink(missing_ok=True)
                raise
            self.metrics.duration_ms += int((time.monotonic() - started) * 1000)
            if attempt >= self.settings.sec_max_retries:
                self.metrics.errors += 1
                raise SecUnavailable("SEC bulk download unavailable after retries", url=url)
            self._sleep(self._backoff(attempt, retry_after))
            attempt += 1

    # -- convenience -----------------------------------------------------------------------
    def fetch_submissions(self, cik: str) -> SecResponse:
        return self.get_json(submissions_url(cik, self.settings.sec_base_data_url))

    def fetch_company_facts(self, cik: str) -> SecResponse:
        return self.get_json(company_facts_url(cik, self.settings.sec_base_data_url))

    def fetch_ticker_exchange(self) -> SecResponse:
        return self.get_json(ticker_exchange_url(self.settings.sec_base_www_url))
