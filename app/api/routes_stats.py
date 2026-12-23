from __future__ import annotations

from fastapi import APIRouter, Depends, Request, Response
from sqlalchemy.orm import Session

from app.api.dependencies import db_session, enforce_ip_limit, ip_key, settings_dep
from app.core.config import Settings
from app.core.rate_limits import FixedWindowRateLimiter
from app.schemas import documented
from app.schemas.common import ErrorEnvelope
from app.services.stats import CACHE_TTL_SECONDS, cached_stats

router = APIRouter(prefix="/v1", tags=["operations"])

# per address: every page reads it once a minute at most (cached 60 s), and many readers may
# share one address (an office, a mobile carrier's NAT) (PM 11 Dec; was 30)
STATS_RATE_LIMIT_PER_MINUTE = 120
ip_limiter = FixedWindowRateLimiter(window_seconds=60, name="stats-minute")


@router.get(
    "/stats",
    responses={200: {"model": documented.StatsResponse}, 429: {"model": ErrorEnvelope}},
    summary="Public service statistics (no API key)",
    description="Coverage and health counts for this deployment, cached for a short interval. "
    "No customer data, no secrets. Rate limited per client address.",
)
def stats(
    request: Request,
    response: Response,
    db: Session = Depends(db_session),
    settings: Settings = Depends(settings_dep),
):
    enforce_ip_limit(
        ip_limiter,
        "ip:" + ip_key(request),
        settings.stats_rate_limit_per_minute or STATS_RATE_LIMIT_PER_MINUTE,
        "Too many requests to /v1/stats from this address.",
    )
    response.headers["Cache-Control"] = f"public, max-age={CACHE_TTL_SECONDS}"
    # P7: what this deployment offers, for the site to hide what is off (chat at launch; billing
    # and OAuth sign-in until switched on; the keyless MCP demo, ui 23 Dec)
    features = {
        "chat": settings.chat_on,
        "billing": settings.billing_enabled,
        "oauth": settings.oauth_on,
        "mcp_anonymous_demo": settings.mcp_anonymous_demo,
        # F-042: metrics the point-in-time screen refuses at launch (the site does not offer them)
        "dated_screen_blocked": sorted(settings.dated_screen_blocked_metrics),
    }
    return {**cached_stats(db, settings), "features": features}
