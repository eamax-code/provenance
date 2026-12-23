from __future__ import annotations

import logging
import uuid
from collections.abc import Generator
from contextvars import ContextVar
from datetime import UTC, datetime, timedelta

from fastapi import Depends, Request
from fastapi.security import APIKeyHeader
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import Settings, get_settings, plan_limits
from app.core.errors import APIError
from app.core.rate_limits import FixedWindowRateLimiter
from app.core.security import constant_time_equals, hash_api_key
from app.db.models import ApiKey
from app.db.session import get_db
from app.services.usage import owner_bucket, owner_requests_this_month

logger = logging.getLogger("app.auth")

api_key_header = APIKeyHeader(name="X-API-Key", auto_error=False, scheme_name="ApiKeyAuth")
admin_token_header = APIKeyHeader(name="X-Admin-Token", auto_error=False, scheme_name="AdminToken")

rate_limiter = FixedWindowRateLimiter(window_seconds=60, name="key-minute")
# The API key an MCP call made with an OAuth token acts as (routes_mcp sets it around the calls
# it replays in process). A context variable, so no header or parameter can claim it.
oauth_key_id: ContextVar[uuid.UUID | None] = ContextVar("oauth_key_id", default=None)


def db_session() -> Generator[Session, None, None]:
    yield from get_db()


def settings_dep(request: Request) -> Settings:
    return getattr(request.app.state, "settings", None) or get_settings()


def require_api_key(
    request: Request,
    raw_key: str | None = Depends(api_key_header),
    db: Session = Depends(db_session),
    settings: Settings = Depends(settings_dep),
) -> ApiKey:
    bound = oauth_key_id.get() if not raw_key else None
    if bound is not None:
        key = db.get(ApiKey, bound)
    else:
        if not raw_key:
            raise APIError(401, "missing_api_key", "Provide your API key in the X-API-Key header.")
        if len(raw_key) > 200:
            raise APIError(401, "invalid_api_key", "The API key is invalid.")
        key_hash = hash_api_key(raw_key, settings.api_key_pepper)
        key = db.scalar(select(ApiKey).where(ApiKey.key_hash == key_hash))
    if key is None or not key.is_active or key.revoked_at is not None:
        raise APIError(401, "invalid_api_key", "The API key is invalid or has been revoked.")

    limits = plan_limits(key.plan, settings)
    # F-032: one bucket per owner, so a second key does not double the plan's rate
    bucket = owner_bucket(key.owner_email, key.id)
    decision = rate_limiter.check(bucket, limits["rate_limit_per_minute"])
    request.state.api_key_id = key.id
    request.state.rate_limit = decision
    request.state.rate_bucket = bucket  # F-044: refunded when the request is refused later
    if not decision.allowed:
        raise APIError(
            429,
            "rate_limited",
            "Per-minute rate limit exceeded for this API key.",
            headers={
                "Retry-After": str(decision.retry_after_seconds),
                "X-RateLimit-Limit": str(decision.limit),
                "X-RateLimit-Remaining": "0",
            },
        )
    used = owner_requests_this_month(db, key.id)  # F-032: all of the owner's keys this month
    if used >= limits["monthly_request_quota"]:
        now = datetime.now(UTC)
        next_month = (now.replace(day=28) + timedelta(days=4)).replace(
            day=1, hour=0, minute=0, second=0, microsecond=0
        )
        raise APIError(
            429,
            "quota_exceeded",
            "Monthly request quota exceeded for this plan. It resets at the start of the next UTC "
            "month; plans with more requests are listed at /#pricing.",
            headers={"Retry-After": str(int((next_month - now).total_seconds()))},
        )
    # AV-4: the month's quota on the response (this request included)
    request.state.quota = (limits["monthly_request_quota"],
                           max(0, limits["monthly_request_quota"] - used - 1))  # fmt: skip
    key.last_used_at = datetime.now(UTC)
    db.commit()
    return key


admin_fail_limiter = FixedWindowRateLimiter(window_seconds=3600, name="admin-fail")
ADMIN_FAILURES_PER_HOUR = 10  # SEC-01 L-4: wrong admin tokens from one address


def require_admin(
    request: Request,
    token: str | None = Depends(admin_token_header),
    settings: Settings = Depends(settings_dep),
) -> str:
    if not settings.admin_token:
        raise APIError(
            503,
            "admin_endpoint_disabled",
            "Admin operations are disabled: ADMIN_TOKEN is not configured. "
            "Use scripts/create_api_key.py instead.",
        )
    verdict = admin_token_verdict(request, token, settings)
    if verdict == "blocked":
        raise APIError(429, "rate_limited", "Too many failed admin attempts from this address.",
                       headers={"Retry-After": "3600"})  # fmt: skip
    if verdict != "ok":
        raise APIError(403, "forbidden", "A valid X-Admin-Token header is required.")
    return "admin"


def admin_token_verdict(request: Request, token: str | None, settings: Settings) -> str:
    """Returns "ok", "wrong" (counted against the address) or "blocked" (too many wrong from this
    address this hour: even the right token is not compared). Every admin check uses this, so
    no endpoint becomes an unlimited oracle for the token (SEC-01 L-4)."""
    if not settings.admin_token:
        return "wrong"
    who = "admin-fail:" + ip_key(request)
    if admin_fail_limiter.peek(who) >= ADMIN_FAILURES_PER_HOUR:
        return "blocked"
    if token and constant_time_equals(token, settings.admin_token):
        return "ok"
    admin_fail_limiter.check(who, ADMIN_FAILURES_PER_HOUR)  # counts this failure
    return "wrong"


def client_ip(request: Request) -> str:
    """The caller's address (SEC-01 H-1).

    With TRUSTED_PROXY_HOPS=N (default 1: Fly, Render), the Nth X-Forwarded-For entry from the
    right: each trusted proxy appends the peer it saw, so the entries left of it are whatever the
    client sent and never count. Fewer entries than hops (no proxy in the path): the socket peer.
    0: always the socket peer. uvicorn runs without --proxy-headers, so the peer is the socket's.
    """
    peer = request.client.host if request.client else "unknown"
    settings = getattr(request.app.state, "settings", None)
    hops = getattr(settings, "trusted_proxy_hops", 1)
    if hops <= 0:
        return peer
    chain = [p.strip() for h in request.headers.getlist("x-forwarded-for") for p in h.split(",")]
    chain = [p for p in chain if p]
    return chain[-hops] if len(chain) >= hops else peer


def public_origin(request: Request, settings: Settings) -> str:
    """This site's origin for absolute links (sign-in emails, sitemap, robots, page heads).

    SEC-01 H-2: in production it is PUBLIC_BASE_URL only, never anything from the request (the
    Host header is the client's: a forged one would put a real sign-in token in a link to the
    attacker's site); startup refuses to run in production without an https PUBLIC_BASE_URL.
    Elsewhere: PUBLIC_BASE_URL, else the request's own origin (local development, tests)."""
    if settings.is_production or settings.public_base_url:
        return settings.public_base_url.rstrip("/")
    return str(request.base_url).rstrip("/")


def ip_key(request: Request) -> str:
    """The caller's address as a rate-limit key: a salted hash, never the address itself.

    Counters live up to two days (rate_limits.KEEP_SECONDS); hashing with the key pepper means
    the table never holds an IP address.
    """
    from app.services.key_requests import hash_ip

    pepper = getattr(request.app.state.settings, "api_key_pepper", "")
    return hash_ip(client_ip(request), pepper) or "unknown"


def enforce_ip_limit(limiter: FixedWindowRateLimiter, key: str, limit: int, message: str):
    decision = limiter.check(key, limit)
    if not decision.allowed:
        raise APIError(
            429,
            "rate_limited",
            message,
            headers={"Retry-After": str(decision.retry_after_seconds)},
        )
    return decision


# ---- public demo key ---------------------------------------------------------------------

DEMO_KEY = "demo"
demo_minute_limiter = FixedWindowRateLimiter(window_seconds=60, name="demo-minute")
demo_day_limiter = FixedWindowRateLimiter(window_seconds=86400, name="demo-day")
demo_all_limiter = FixedWindowRateLimiter(window_seconds=60, name="demo-all")
DEMO_UPGRADE = "Create a free account at /account/ for your own key and full access."


class DemoPrincipal:
    """Stand-in for an ApiKey on read-only endpoints when the public demo key is used."""

    id = None
    plan = "demo"
    key_prefix = "demo"


def require_reader(
    request: Request,
    raw_key: str | None = Depends(api_key_header),
    db: Session = Depends(db_session),
    settings: Settings = Depends(settings_dep),
):
    """Read-only endpoints: a real key, or the public demo key with tight limits.

    The demo key may be passed as ?api_key=demo so example URLs work in a browser; real keys are
    never accepted from the query string.
    """
    is_demo = raw_key == DEMO_KEY or (
        not raw_key
        and oauth_key_id.get() is None
        and request.query_params.get("api_key") == DEMO_KEY
    )
    if not is_demo:
        return require_api_key(request, raw_key, db, settings)
    if not settings.demo_key_enabled:
        raise APIError(401, "invalid_api_key", "The demo key is disabled on this deployment.")
    if settings.demo_requests_per_minute_all:
        # one ceiling for every keyless visitor together, so rotating addresses gains nothing
        enforce_ip_limit(
            demo_all_limiter,
            "demo-all",
            settings.demo_requests_per_minute_all,
            f"The demo key is busy. Try again in a minute, or use your own key: {DEMO_UPGRADE}",
        )
    ip = ip_key(request)
    request.state.rate_limit = enforce_ip_limit(  # AV-4: its headers on the response
        demo_minute_limiter,
        "demo-min:" + ip,
        settings.demo_rate_limit_per_minute,
        f"Demo key rate limit reached ({settings.demo_rate_limit_per_minute}/minute). "
        f"Request a free key for 60/minute: {DEMO_UPGRADE}",
    )
    enforce_ip_limit(
        demo_day_limiter,
        "demo-day:" + ip,
        settings.demo_requests_per_day,
        f"Demo key daily limit reached. Request a free key for full access: {DEMO_UPGRADE}",
    )
    # D-L1: a larger limit is trimmed to demo_max_limit on every list (main._cap_rows), never
    # refused: a keyless page asking for 20 rows gets 10 with a note
    cik = request.path_params.get("cik")
    if cik is not None:
        from app.services.public import showcase_ciks
        from app.services.sec_client import normalize_cik

        try:
            wanted = normalize_cik(cik)
        except ValueError:
            wanted = None
        allowed, _ = showcase_ciks(db, settings)
        if wanted not in allowed:
            raise APIError(
                403,
                "demo_scope",
                "The demo key covers the public showcase companies only"
                + (
                    f" ({', '.join(allowed[:5])}{'…' if len(allowed) > 5 else ''})"
                    if allowed
                    else ""
                )
                + f". {DEMO_UPGRADE}",
            )
    request.state.demo = True
    return DemoPrincipal()


ALWAYS_ACCEPTED = {
    "api_key",  # the demo key in a browser URL (require_reader reads it)
    "format",  # json | csv on any table (AV-3; app/api/csv_format.py checks the value)
}


def strict_query(request: Request) -> None:
    """Refuse query parameters the endpoint does not take (422), so a typo such as ?type= for
    ?event_type= fails loudly instead of returning unfiltered data."""
    import difflib

    if not request.url.path.startswith("/v1/"):  # the site's pages keep their own parameters
        return
    route = request.scope.get("route")
    dependant = getattr(route, "dependant", None)
    if dependant is None:
        return

    def names(d) -> set[str]:  # the endpoint's and its dependencies' query parameters
        own = {p.alias for p in d.query_params}
        return own.union(*(names(sub) for sub in d.dependencies)) if d.dependencies else own

    known = names(dependant) | ALWAYS_ACCEPTED
    unknown = sorted(set(request.query_params) - known)
    if unknown:
        hints = {u: difflib.get_close_matches(u, known, n=2, cutoff=0.5) for u in unknown}
        said = "; ".join(f"{u}" + (f" (did you mean {' or '.join(h)}?)" if h else "")
                         for u, h in hints.items())  # fmt: skip
        accepted = ", ".join(sorted(known))
        raise APIError(422, "unknown_parameter",
                       f"Unknown query parameter: {said}. Accepted: {accepted}.",
                       details={"param": unknown[0]})  # fmt: skip
