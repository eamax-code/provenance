"""FastAPI application factory."""

from __future__ import annotations

import json
import logging
import posixpath
import re
import secrets
import time
from pathlib import Path
from urllib.parse import unquote, urlencode

from fastapi import Depends, FastAPI, Request
from fastapi.openapi.utils import get_openapi
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse, Response
from fastapi.staticfiles import StaticFiles
from sqlalchemy import select, text
from sqlalchemy.exc import SQLAlchemyError
from starlette.convertors import Convertor, register_url_convertor
from starlette.exceptions import HTTPException as StarletteHTTPException
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.middleware.cors import CORSMiddleware
from starlette.middleware.gzip import GZipMiddleware
from starlette.types import ASGIApp

from app.api import (
    routes_account,
    routes_activists,
    routes_billing,
    routes_calendar,
    routes_changes,
    routes_chat,
    routes_companies,
    routes_developer,
    routes_events,
    routes_exports,
    routes_fails_to_deliver,
    routes_form25,
    routes_fund_holders,
    routes_graph,
    routes_insider_screener,
    routes_ipos,
    routes_key_requests,
    routes_knowledge_graph,
    routes_listing_watches,
    routes_managers,
    routes_markets,
    routes_mcp,
    routes_news,
    routes_nonprofits,
    routes_notifications,
    routes_oauth,
    routes_ownership,
    routes_people,
    routes_private_raises,
    routes_public,
    routes_screen,
    routes_search,
    routes_sections,
    routes_site,
    routes_stats,
    routes_timeline,
    routes_type_watches,
    routes_upgrade,
    routes_valuation,
    routes_watchlists,
)
from app.api.csv_format import CsvFormatMiddleware
from app.api.dependencies import strict_query
from app.api.identifier_middleware import CompanyIdentifierMiddleware
from app.core import rate_limits
from app.core.config import Settings, get_settings
from app.core.errors import error_response, install_error_handlers
from app.core.head_as_get import HeadAsGetMiddleware
from app.core.logging import configure_logging, log_event, request_id_var
from app.core.security_headers import SecurityHeadersMiddleware
from app.db.session import (
    configure_engine,
    control_session_factory,
    get_engine,
    session_factory,
)
from app.services import showcase_cache
from app.services.usage import REFUSED, record_usage

# DX-4 phase 4: what each tag of the API reference covers
OPENAPI_TAGS = [
    {
        "name": "companies",
        "description": "One company: identity, filings, reported figures, "
        "statements, overview, earnings, shares, splits, dividends and the Q-series views, each "
        "figure with its filing.",
    },
    {
        "name": "facts",
        "description": "Figures across companies: screen by a metric for a "
        "period, and the periods a screen can use.",
    },
    {
        "name": "search",
        "description": "Find companies by name, ticker, CIK, ISIN or LEI, and "
        "search filing text (risk factors, MD&A).",
    },
    {
        "name": "connections",
        "description": "People and links between companies: insiders, "
        "interlocks, holders, subsidiaries, 13F managers, activists, executive pay, corporate "
        "trees.",
    },
    {
        "name": "filings",
        "description": "One filing: its 10-K items (risk factors, MD&A) as filed, and what "
        "changed in them since the previous 10-K.",
    },
    {
        "name": "events",
        "description": "What just happened: the event feed (poll or stream) and "
        "the event types it carries.",
    },
    {
        "name": "watches",
        "description": "Your watchlists, company watches, type watches, "
        "calendars and their webhook deliveries.",
    },
    {
        "name": "ipos",
        "description": "Companies going public: confidential and public filings "
        "through pricing, from EDGAR.",
    },
    {
        "name": "markets",
        "description": "New listings and listing events in the UK and the EU, from "
        "each venue's own publications.",
    },
    {
        "name": "announcements",
        "description": "What companies announced in their own 8-Ks: each press release's heading "
        "as written (else the item's label) and first words, with the document. No sentiment.",
    },
    {
        "name": "nonprofits",
        "description": "US exempt organizations (IRS files) and Canadian registered charities "
        "(CRA T3010), each figure as the organization filed it.",
    },
    {"name": "exports", "description": "Bounded bulk exports of figures, as CSV or JSON."},
    {
        "name": "public",
        "description": "Keyless routes behind the public site: plans, coverage, "
        "showcase companies, company stubs, IPOs and live activity. Per-address limits.",
    },
    {
        "name": "chat",
        "description": "Ask questions in plain language; answers cite the filings "
        "they come from. Saved conversations.",
    },
    {"name": "developer", "description": "Your API keys, usage and account."},
    {"name": "operations", "description": "Liveness, readiness and service statistics."},
]
# DX-4 phase 5: explicit operationIds, "<first tag>_<function name>", four made readable; the old
# generated id stays in each operation's x-legacy-operation-id, so an old /docs anchor still lands
OPERATION_ID_OVERRIDES = {  # after the clean-up below; names that still read oddly
    "companies_list_companies": "companies_list",
    "companies_keyed_overview": "companies_overview",
    "ipos_list_ipos": "ipos_list",
    "events_list_events": "events_list",
    "chat_chat": "chat_ask",
    "markets_markets": "markets_list",
    "search_search": "search_all",
    "watches_create": "watches_create_watchlist",
    "watches_list": "watches_list_watchlists",
    "watches_read": "watches_get_watchlist",
    "watches_update": "watches_update_watchlist",
    "watches_remove": "watches_delete_watchlist",
    "watches_rows": "watches_watchlist_rows",
    "watches_events": "watches_watchlist_events",
    "watches_watch": "watches_watch_watchlist",
}


def operation_id(route) -> str:
    """<tag>_<function name>, without a leading get_, a trailing _public or a repeated company_
    or filing_ (companies_get_timeline -> companies_timeline, public_ipo_public -> public_ipo)."""
    tag = route.tags[-1] if route.tags else "api"  # the route's own tag after its router's
    fn = route.name.rstrip("_").removeprefix("get_").removesuffix("_public")
    if tag in ("companies", "connections"):
        fn = fn.removeprefix("company_")
    if tag == "filings":
        fn = fn.removeprefix("filing_")
    name = f"{tag}_{fn}"
    return OPERATION_ID_OVERRIDES.get(name, name)


def _legacy_operation_ids(app, schema: dict) -> None:
    """Each operation's former generated id (FastAPI's default), as x-legacy-operation-id."""
    from fastapi.routing import APIRoute
    from fastapi.utils import generate_unique_id

    def walk(routes):  # included routers hold their routes in original_router
        for r in routes:
            sub = getattr(r, "original_router", None) or getattr(r, "app", None)
            if isinstance(r, APIRoute):
                yield r
            elif sub is not None and hasattr(sub, "routes"):
                yield from walk(sub.routes)

    for r in walk(app.routes):
        if not r.include_in_schema:
            continue
        legacy = generate_unique_id(r)
        for method in r.methods:
            op = schema.get("paths", {}).get(r.path_format, {}).get(method.lower())
            if op is not None:
                op["x-legacy-operation-id"] = legacy


# documented allowed values the runtime checks itself (the route's own 422 message is kept)
_PATTERN_ENUM = re.compile(r"^\^\(([\w|-]+)\)\$$")


def _metric_enums() -> dict[str, list[str]]:
    from app.services.fact_normalizer import SUPPORTED_METRICS
    from app.services.ratios import DERIVED_METRICS

    reported = list(SUPPORTED_METRICS)
    both = reported + list(DERIVED_METRICS)
    return {"/v1/companies/{cik}/facts": both, "/v1/facts/screen": both,
            "/v1/facts/screen/periods": reported, "/v1/exports/facts": reported}  # fmt: skip


def _document_enums_and_examples(schema: dict) -> None:
    """Enums for parameters with a fixed set of values (a ^(a|b)$ pattern, a metric, an IPO
    kind), and each documented 200's example: a real response, validated by
    tests/integration/test_openapi_examples.py (app/schemas/examples/)."""
    from app.schemas.examples import load as load_examples

    metrics = _metric_enums()
    examples = load_examples()
    for path, methods in schema.get("paths", {}).items():
        op = methods.get("get")
        if not op:
            continue
        for param in op.get("parameters", []):
            target = param.get("schema") or {}
            options = target.get("anyOf") or [target]
            for opt in options:
                m = _PATTERN_ENUM.match(opt.get("pattern") or "")
                if m and "enum" not in opt:
                    opt["enum"] = m.group(1).split("|")
            if param.get("name") == "metric" and path in metrics:
                for opt in options:
                    if opt.get("type") == "string":
                        opt["enum"] = metrics[path]
            if path.startswith("/v1/markets/") and param.get("name") == "region":
                from app.api.routes_markets import REGIONS_DOCUMENTED

                for opt in options:
                    if opt.get("type") == "string":
                        opt["enum"] = list(REGIONS_DOCUMENTED)  # canada: accepted, not documented
            if path == "/v1/ipos" and param.get("name") == "kind":
                for opt in options:
                    if opt.get("type") == "string":
                        opt["enum"] = ["ipo", "spin_off"]
        if path in examples:
            content = op.get("responses", {}).get("200", {}).get("content", {})
            if "application/json" in content:
                content["application/json"]["example"] = examples[path]


# P2-1: Snapshot is the only company page; the old layouts' links land on its parts (Report is
# its print view, Dossier its downloadable brief), and the cookie that remembered them is cleared
OLD_LAYOUT_TARGET = {"snapshot": "", "report": "#print", "dossier": "#brief"}
OLD_LAYOUT_COOKIE = "company_layout"

logger = logging.getLogger("app.http")
MCP_CHANNEL_HEADER = "x-provenance-channel"

# The site's files are not fingerprinted, so everything is revalidated on every use (no-cache: a
# 304 by ETag when unchanged): a deploy shows at once, and a page never runs yesterday's script
# against today's API (PM, 14 Dec: a cached home-live.js read a changed plans.json for hours).
# Only files that never change at their URL are cached long: vendor/<name>-<version>/ (a new
# version is a new folder, tested), and the fonts for a week (their files are replaced only with
# a site change, never in place in a day).
IMMUTABLE = "public, max-age=31536000, immutable"
FONTS = "public, max-age=604800"


def cache_policy(path: str, content_type: str, status: int = 200) -> str | None:
    """The Cache-Control for a site response that did not set its own; None for the API. An
    error is never cached long: a 404 kept a year would outlive the file being added."""
    if path.startswith(("/v1/", "/mcp", "/openapi.json", "/healthz", "/readyz")):
        return None
    if status >= 400:
        return "no-cache"
    if path.startswith("/vendor/"):
        return IMMUTABLE
    if path.startswith("/fonts/") and path.lower().endswith(".woff2"):
        return FONTS
    return "no-cache"


DESCRIPTION = """
**Provenance** is a developer API for US public-company identity, SEC filings, normalized
XBRL financial facts, freshness tracking, filing notifications and bounded exports.

**Data source:** SEC EDGAR filings. Every filing and fact carries a `source_url` pointing at
the filing it came from.

**Independence:** this service is independent and is not affiliated with or endorsed by the
U.S. Securities and Exchange Commission.

**Limitations:** no stock prices or market data; facts are limited to standard us-gaap tags
reported in XBRL filings; timestamps that the SEC does not provide are `null`;
coverage is limited to companies that have been ingested. Nothing here is investment advice.
Review the underlying filing before relying on a value.
"""


# The lists of rows a response can carry: `data` everywhere, and the named lists of the
# 24 Nov endpoints (insider plans and proposed sales, comment-letter threads, the corporate
# tree's parents, children and subsidiaries, each possibly as {"total", "data"}).
DEMO_ROW_KEYS = ("data", "plans", "proposed_sales", "threads", "parents", "children",
                 "subsidiaries")  # fmt: skip


def _cap_rows(data: dict, cap: int) -> bool:
    """Trim every row list of a demo response to `cap`; True when anything was trimmed."""
    cut = False
    for k in DEMO_ROW_KEYS:
        v = data.get(k)
        if isinstance(v, dict) and isinstance(v.get("data"), list) and len(v["data"]) > cap:
            v["data"], cut = v["data"][:cap], True  # {"total": n, "data": [...]}: total stays
        elif isinstance(v, list) and len(v) > cap:
            data[k], cut = v[:cap], True
    if cut:  # D-L1: the first page only, as the demo's filing search (no paging past it)
        meta = data.get("meta")
        if isinstance(meta, dict):
            meta["has_more"] = False
            if "next_offset" in meta:
                meta["next_offset"] = None
            if isinstance(meta.get("limit"), int) and meta["limit"] > cap:
                meta["limit"] = cap
        note = f"The demo key returns at most {cap} rows per list; this list was trimmed."
        if isinstance(data.get("notes"), list):
            data["notes"] = [*data["notes"], note]
        elif "notes" not in data:
            data["notes"] = [note]
    return cut


async def _demo_capped(request: Request, response):
    """The demo key's limits on every response: at most demo_max_limit rows in a list, whatever
    the endpoint's default page size, and its rate limit stated in the headers."""
    settings = request.app.state.settings
    cap = settings.demo_max_limit
    if response.headers.get("content-type", "").startswith("application/json"):
        body = b"".join([chunk async for chunk in response.body_iterator])
        try:
            data = json.loads(body)
        except ValueError:
            data = None
        if isinstance(data, dict) and _cap_rows(data, cap):
            body = json.dumps(data, separators=(",", ":"), default=str).encode()
        headers = {k: v for k, v in response.headers.items() if k.lower() != "content-length"}
        response = Response(content=body, status_code=response.status_code, headers=headers,
                            media_type="application/json")  # fmt: skip
    response.headers["X-RateLimit-Limit"] = str(settings.demo_rate_limit_per_minute)
    return response


def _rate_limit_headers(request: Request, response: Response) -> None:
    """AV-4: every keyed or demo response says where the caller stands: the per-minute limit, what
    is left of it and the seconds until it resets; with a key, the month's quota and its rest."""
    decision = getattr(request.state, "rate_limit", None)
    if decision is not None:
        reset = decision.retry_after_seconds or max(1, int(60 - time.time() % 60))
        response.headers["X-RateLimit-Limit"] = str(decision.limit)
        response.headers["X-RateLimit-Remaining"] = str(max(0, decision.remaining))
        response.headers["X-RateLimit-Reset"] = str(reset)
    quota = getattr(request.state, "quota", None)
    if quota is not None:
        response.headers["X-Quota-Limit"] = str(quota[0])
        response.headers["X-Quota-Remaining"] = str(quota[1])


_CONTROL = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")


def control_character_param(request: Request) -> str | None:
    """F-008 (QA, 22 Dec): the name of the first query parameter (or "path") holding a control
    character (tab, newline and carriage return allowed), or None."""
    if _CONTROL.search(request.url.path):
        return "path"
    for key, value in request.query_params.multi_items():
        if _CONTROL.search(key) or _CONTROL.search(value):
            return key if not _CONTROL.search(key) else "query"
    return None


class RequestContextMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request: Request, call_next):
        rid = "req_" + secrets.token_hex(8)
        request.state.request_id = rid
        bad = control_character_param(request)
        if bad is not None:  # F-008: a NUL reached PostgreSQL and answered 500
            return error_response(
                request,
                422,
                "invalid_parameter",
                f"{bad}: control characters are not allowed.",
                {"param": bad},
            )
        token = request_id_var.set(rid)
        started = time.monotonic()
        cacheable = request.app.state.settings.demo_key_enabled and showcase_cache.is_demo_read(
            request
        )
        hit = showcase_cache.get(request) if cacheable else None
        leader = False
        if cacheable and hit is None:  # single-flight: one request computes a cold page
            leader = await showcase_cache.lead_or_wait(request)
            if not leader:
                hit = showcase_cache.get(request)
        try:
            if hit is not None:  # a repeat keyless view: no handler, no demo counters
                response = Response(content=hit[0], status_code=200, headers=hit[1])
                response.headers["X-Cache"] = "hit"
            else:
                response = await call_next(request)
            duration_ms = round((time.monotonic() - started) * 1000, 1)
            if hit is None and getattr(request.state, "demo", False):
                response = await _demo_capped(request, response)
                if cacheable and response.status_code == 200 and hasattr(response, "body"):
                    showcase_cache.put(request, response.body, dict(response.headers))
                    response.headers["X-Cache"] = "miss"
        except Exception:
            request_id_var.reset(token)
            raise
        finally:
            if leader:
                showcase_cache.finish(request)
        response.headers["X-Request-ID"] = rid
        _rate_limit_headers(request, response)
        if "cache-control" not in response.headers:
            policy = cache_policy(request.url.path, response.headers.get("content-type", ""),
                                  response.status_code)  # fmt: skip
            if policy:
                response.headers["Cache-Control"] = policy
        route = request.scope.get("route")
        route_template = getattr(route, "path", request.url.path)
        if request.headers.get(MCP_CHANNEL_HEADER) == "mcp":
            route_template += " (mcp)"  # calls an agent made through the MCP server (GH #22)
        api_key_id = getattr(request.state, "api_key_id", None)
        decision = getattr(request.state, "rate_limit", None)
        bucket = getattr(request.state, "rate_bucket", None)
        if bucket and decision is not None and decision.allowed and response.status_code in REFUSED:
            try:  # F-044: a request refused after the rate check gives its slot back
                from app.api.dependencies import rate_limiter

                rate_limiter.refund(bucket)
            except Exception:  # noqa: BLE001 - never break a response
                logger.exception("rate refund failed")
        if api_key_id is not None:
            try:
                length = response.headers.get("content-length")
                db = control_session_factory()()  # never waits behind request sessions
                try:
                    record_usage(
                        db,
                        api_key_id,
                        rid,
                        route_template,
                        response.status_code,
                        units=1,
                        response_bytes=int(length) if length else None,
                        export_rows=getattr(request.state, "export_rows", None),
                    )
                finally:
                    db.close()
            except Exception:  # noqa: BLE001 - metering must never break a response
                logger.exception("usage metering failed")
        log_event(
            logger,
            logging.INFO,
            "request",
            method=request.method,
            path=route_template,
            status=response.status_code,
            duration_ms=duration_ms,
            keyed=bool(api_key_id),  # "api_key" is a redacted name: it logged "[redacted]"
        )
        request_id_var.reset(token)
        return response


class _CikDigits(Convertor):
    """A path segment of 1 to 10 digits, kept as written (zero padding included)."""

    regex = "[0-9]{1,10}"

    def convert(self, value: str) -> str:
        return value

    def to_string(self, value: str) -> str:
        return value


register_url_convertor("cikdigits", _CikDigits())


class _Accession(Convertor):
    """An accession number, 0000320193-26-000026 (Q-09 reader pages)."""

    regex = "[0-9]{10}-[0-9]{2}-[0-9]{6}"

    def convert(self, value: str) -> str:
        return value

    def to_string(self, value: str) -> str:
        return value


class _TenKItem(Convertor):
    """A 10-K item the reader shows: 1A or 7."""

    regex = "1A|7"

    def convert(self, value: str) -> str:
        return value

    def to_string(self, value: str) -> str:
        return value


register_url_convertor("accession", _Accession())
register_url_convertor("tenkitem", _TenKItem())


def _no_chat():
    raise StarletteHTTPException(status_code=404)


def _llms_without_chat(path: Path):
    from fastapi.responses import PlainTextResponse

    from app.services.llms_txt import without_chat

    def serve():
        if not path.is_file():
            raise StarletteHTTPException(status_code=404)
        return PlainTextResponse(without_chat(path.read_text(encoding="utf-8")),
                                 headers={"Cache-Control": "public, max-age=3600"})  # fmt: skip

    return serve


class PrototypePathGuard:
    """SEC-01 L-1 (production): a path that reaches /poc/ under any spelling ("//poc/",
    "/%2Fpoc/", "/./poc/", "/x/../poc/", "/POC/") is routed as /poc/..., so the 404 route
    answers instead of the static files."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] == "http":
            path = scope.get("path", "")
            norm = posixpath.normpath("/" + unquote(path).lstrip("/"))
            if (norm.lower() + "/").startswith("/poc/") and not path.startswith("/poc/"):
                rest = norm[4:].lstrip("/")
                scope = dict(scope, path="/poc/" + rest, raw_path=("/poc/" + rest).encode())
        await self.app(scope, receive, send)


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or get_settings()
    problems = settings.fatal_problems()
    if problems:
        raise RuntimeError("; ".join(problems))
    configure_logging(settings.log_level, settings.log_json)
    configure_engine(settings.database_url)
    rate_limits.configure(settings.rate_limit_store)

    app = FastAPI(
        title=settings.app_name,
        version=settings.app_version,
        description=DESCRIPTION,
        docs_url=None,  # the reference is site/docs/, in the site's own layout
        redoc_url=None,
        openapi_url="/openapi.json",
        # AV-2: every API route refuses query parameters it does not take (422 with the
        # accepted list), so a typo or an unsupported format=csv never returns other data
        dependencies=[Depends(strict_query)],
        generate_unique_id_function=operation_id,  # DX-4 phase 5: companies_facts, ...
    )
    app.state.settings = settings
    for warning in settings.startup_warnings():  # SEC-01 H-1: the proxy hop count, etc.
        logger.warning(warning)
    if settings.app_env != "test":  # public statistics refresh in the background (P-01)
        from app.services.stats import start_refresher

        start_refresher(session_factory(), settings)
    site_dir = Path(__file__).resolve().parent.parent / "site"
    # AV-1: a ticker, ISIN or LEI becomes the CIK before routing and the demo-scope check
    app.add_middleware(CompanyIdentifierMiddleware)
    app.add_middleware(RequestContextMiddleware)
    # AV-3: format=csv / Accept: text/csv, after the demo row cap and before compression
    app.add_middleware(CsvFormatMiddleware)
    app.add_middleware(GZipMiddleware, minimum_size=1024)  # never compresses event streams
    origins = [o.strip() for o in settings.cors_allow_origins.split(",") if o.strip()]
    if origins:
        app.add_middleware(
            CORSMiddleware,
            allow_origins=origins,
            allow_methods=["GET", "POST", "PATCH", "DELETE"],
            allow_headers=["X-API-Key", "Content-Type", "Last-Event-ID"],
            expose_headers=[
                "X-Request-ID",
                "Retry-After",
                "X-RateLimit-Limit",
                "X-RateLimit-Remaining",
                "X-RateLimit-Reset",
                "X-Quota-Limit",
                "X-Quota-Remaining",
                "X-Resolved-CIK",
            ],  # fmt: skip
            allow_credentials=False,
        )
    app.add_middleware(
        SecurityHeadersMiddleware,
        site=site_dir if site_dir.is_dir() else None,
        hsts=settings.is_production,
    )
    # outermost: a HEAD runs as the GET it stands for and is sent without the body
    app.add_middleware(HeadAsGetMiddleware)
    install_error_handlers(app, site_dir if site_dir.is_dir() else None)

    app.include_router(routes_companies.router)
    app.include_router(routes_form25.router)
    app.include_router(routes_news.router)
    app.include_router(routes_graph.router)
    app.include_router(routes_knowledge_graph.router)
    if settings.graph_prewarm_showcase:
        routes_knowledge_graph.start_prewarm(settings)
    app.include_router(routes_ownership.router)
    app.include_router(routes_timeline.router)
    app.include_router(routes_people.router)
    app.include_router(routes_changes.router)
    app.include_router(routes_calendar.router)
    app.include_router(routes_private_raises.router)
    app.include_router(routes_insider_screener.router)
    app.include_router(routes_activists.router)
    app.include_router(routes_fails_to_deliver.router)
    app.include_router(routes_fund_holders.router)
    app.include_router(routes_valuation.router)
    app.include_router(routes_sections.router)
    app.include_router(routes_managers.router)
    app.include_router(routes_watchlists.router)
    app.include_router(routes_ipos.router)
    if settings.nonprofits_enabled:  # NP-4: on since the IRS and CRA data loaded (7 Dec)
        app.include_router(routes_nonprofits.router)
    app.include_router(routes_notifications.router)
    app.include_router(routes_listing_watches.router)
    app.include_router(routes_type_watches.router)
    app.include_router(routes_developer.router)
    app.include_router(routes_exports.router)
    app.include_router(routes_stats.router)
    app.include_router(routes_key_requests.router)
    app.include_router(routes_public.router)
    app.include_router(routes_markets.router)
    app.include_router(routes_events.router)
    app.include_router(routes_events.types_router)
    if settings.chat_on:  # P7: off at launch; off, every chat route is a 404 and unlisted
        app.include_router(routes_chat.router)
    app.include_router(routes_screen.router)
    app.include_router(routes_search.router)
    app.include_router(routes_site.router)
    app.include_router(routes_mcp.router)
    app.include_router(routes_account.router)
    app.include_router(routes_billing.router)  # off without a provider: 503 billing_not_enabled
    app.include_router(routes_upgrade.router)  # /account/upgrade, whatever OAuth's setting
    if settings.oauth_on:  # MCP sign-in (docs/contracts/mcp-auth.md)
        from app.services.oauth.clients import CimdFetcher

        app.state.cimd_fetcher = CimdFetcher()
        app.include_router(routes_oauth.router)

    @app.get("/healthz", tags=["operations"], summary="Process liveness")
    def healthz():
        return {"status": "ok"}

    @app.get("/readyz", tags=["operations"], summary="Configuration and database readiness")
    def readyz(request: Request):
        """Public: {"status": "ready" | "not_ready"} only (200 or 503). With X-Admin-Token, the
        database, schema, configuration and email details too (SEC-01 L-5)."""
        from app.api.dependencies import admin_token_verdict

        token = request.headers.get("x-admin-token")
        detailed = bool(token) and admin_token_verdict(request, token, settings) == "ok"
        problems = settings.validate_for_runtime()
        db_ok = True
        try:
            with get_engine().connect() as conn:
                conn.execute(text("SELECT 1"))
        except Exception:  # noqa: BLE001
            db_ok = False
        schema = None
        if db_ok:
            from app.db.schema_guard import problem as schema_problem

            schema = schema_problem(get_engine())
        ready = db_ok and not problems and not schema
        body = {
            "status": "ready" if ready else "not_ready",
            "database": "ok" if db_ok else "unavailable",
            "schema": "ok" if not schema else schema,
            "configuration": "ok" if not problems else problems,
            "email_notifications": "configured" if settings.email_configured else "not_configured",
        }
        if not detailed:
            body = {"status": body["status"]}
        return JSONResponse(status_code=200 if ready else 503, content=body)

    def custom_openapi():
        if app.openapi_schema:
            return app.openapi_schema
        schema = get_openapi(
            title=app.title,
            version=app.version,
            description=app.description,
            routes=app.routes,
            tags=[t for t in OPENAPI_TAGS if settings.chat_on or t["name"] != "chat"],
        )
        _document_enums_and_examples(schema)
        _legacy_operation_ids(app, schema)
        for item in schema.get("paths", {}).values():  # each operation under its own tag only
            for op in item.values():
                if len(op.get("tags", [])) > 1:
                    op["tags"] = op["tags"][-1:]
        components = schema.setdefault("components", {}).setdefault("securitySchemes", {})
        components["ApiKeyAuth"] = {"type": "apiKey", "in": "header", "name": "X-API-Key"}
        components["AdminToken"] = {"type": "apiKey", "in": "header", "name": "X-Admin-Token"}
        for path, methods in schema.get("paths", {}).items():
            for method in methods.values():
                for param in method.get("parameters", []):  # AV-1: any company identifier
                    if param.get("name") in ("cik", "ciks") and not path.startswith("/v1/managers"):
                        param["description"] = (
                            "A company: its CIK, or a ticker (BRK.B or BRK-B), ISIN or LEI, "
                            "resolved to the CIK (X-Resolved-CIK; ambiguous: 409 with candidates)"
                            + (", comma-separated" if param["name"] == "ciks" else "")
                        )
                names = {p.get("name") for p in method.get("parameters", [])}
                if (
                    path.startswith("/v1/")
                    and "format" not in names
                    and method is methods.get("get")
                ):
                    method.setdefault("parameters", []).append({
                        "name": "format", "in": "query", "required": False,
                        "schema": {"type": "string", "enum": ["json", "csv"], "default": "json"},
                        "description": "csv: the response's table as CSV with its citation "
                        "columns (statements one row per cell); also Accept: text/csv (AV-3)",
                    })  # fmt: skip
                if path.startswith("/v1/"):
                    if path in (
                        "/v1/stats",
                        "/v1/developer/key-requests",
                        "/v1/calendar/market.ics",
                    ) or path.startswith(("/v1/public/", "/v1/account")):
                        method["security"] = []
                    elif path == "/v1/developer/api-keys" and method.get("summary", "").startswith(
                        "Create"
                    ):
                        method["security"] = [{"AdminToken": []}]
                    else:
                        method["security"] = [{"ApiKeyAuth": []}]
                        # F-007 (QA, 22 Dec): every keyed operation documents its 401
                        method.setdefault("responses", {}).setdefault("401", {
                            "description": "Unauthorized",
                            "content": {"application/json": {
                                "schema": {"$ref": "#/components/schemas/ErrorEnvelope"}}},
                        })  # fmt: skip
        app.openapi_schema = schema
        return schema

    app.openapi = custom_openapi  # type: ignore[method-assign]

    # Static marketing site (index.html, llms.txt). Mounted last so API routes win.
    if site_dir.is_dir():
        layout_dir = site_dir / "companies" / "page"

        @app.get("/companies/{cik:cikdigits}", include_in_schema=False,
                 response_class=HTMLResponse)  # fmt: skip  # digits: files fall through
        def public_company_page(request: Request, cik: str, layout: str | None = None):
            # Shareable URL; the page script reads the CIK from the path and calls the API.
            if not (cik.isdigit() and len(cik) <= 10):
                raise StarletteHTTPException(status_code=404)  # browsers get the 404 page
            if layout in OLD_LAYOUT_TARGET:  # P2-1: an old ?layout= link, kept working
                rest = urlencode([(k, v) for k, v in request.query_params.multi_items()
                                  if k != "layout"])  # fmt: skip
                target = f"/companies/{cik}" + (f"?{rest}" if rest else "")
                response = RedirectResponse(target + OLD_LAYOUT_TARGET[layout], status_code=301)
                if OLD_LAYOUT_COOKIE in request.cookies:
                    response.delete_cookie(OLD_LAYOUT_COOKIE, path="/companies")
                return response
            page = (layout_dir / "snapshot.html").read_text(encoding="utf-8")
            from app.db.models import Company
            from app.services.sec_client import normalize_cik as _norm

            db = session_factory()()
            try:
                # UXA-1: a CIK no company here has is a real 404 (the not-found page, with its
                # search), and a database that cannot answer is a real 503, never a 200 page
                try:
                    known = db.scalar(select(Company.cik).where(Company.cik == _norm(cik)))
                except SQLAlchemyError:
                    logger.exception("company page lookup failed")
                    raise StarletteHTTPException(status_code=503) from None
                if known is None:
                    raise StarletteHTTPException(status_code=404)
                try:  # a server-rendered head from stored data, for search and link previews
                    from app.api.routes_site import origin as site_origin
                    from app.services import seo

                    head = seo.head_for(db, settings, _norm(cik), site_origin(request, settings))
                    page = seo.render(page, head)
                except Exception:  # noqa: BLE001 - the page still works with its generic head
                    logger.exception("company page head failed")
            finally:
                db.close()
            response = HTMLResponse(page)
            if OLD_LAYOUT_COOKIE in request.cookies:  # a remembered Report or Dossier: forgotten
                response.delete_cookie(OLD_LAYOUT_COOKIE, path="/companies")
            return response

        # 1-10 digits only, zero padding kept: /managers/manager.js and the page's other files
        # fall through to the static mount (a str parameter answered them with a JSON 404)
        @app.get("/managers/{cik:cikdigits}", include_in_schema=False, response_class=HTMLResponse)
        @app.get("/managers/{cik:cikdigits}/", include_in_schema=False,
                 response_class=HTMLResponse)  # fmt: skip
        def manager_page(cik: str):
            # Q-02: one page for every 13F manager; the page script reads the CIK from the path
            page = site_dir / "managers" / "manager.html"
            if not page.is_file():
                raise StarletteHTTPException(status_code=404)  # browsers get the 404 page
            return HTMLResponse(page.read_text(encoding="utf-8"))

        # Q-09: the section reader, /filings/{accession}/{1A|7}/; only that shape matches, so
        # the page's own files under /filings/ fall through to the static mount
        @app.get("/filings/{accession:accession}/{item:tenkitem}", include_in_schema=False,
                 response_class=HTMLResponse)  # fmt: skip
        @app.get("/filings/{accession:accession}/{item:tenkitem}/", include_in_schema=False,
                 response_class=HTMLResponse)  # fmt: skip
        def section_page(accession: str, item: str):
            page = site_dir / "filings" / "section.html"
            if not page.is_file():
                raise StarletteHTTPException(status_code=404)  # browsers get the 404 page
            return HTMLResponse(page.read_text(encoding="utf-8"))

        if not settings.chat_on:
            # P7: chat is not offered: its page and every method on its routes answer 404 (the
            # static mount would answer 405 to a POST or DELETE)
            for path in ("/chat", "/chat/{rest:path}", "/v1/chat", "/v1/chat/{rest:path}"):
                app.add_api_route(path, _no_chat, methods=["GET", "HEAD", "POST", "PUT", "PATCH",
                                  "DELETE", "OPTIONS"], include_in_schema=False)  # fmt: skip
            # and the files that describe the API for language models leave it out
            for name in ("llms.txt", "llms-full.txt"):
                app.add_api_route(f"/{name}", _llms_without_chat(site_dir / name),
                                  include_in_schema=False)  # fmt: skip

        if settings.is_production:
            # the design prototypes are for review, never for visitors (GH #18)
            @app.get("/poc/{rest:path}", include_in_schema=False)
            def no_prototypes(rest: str):
                raise StarletteHTTPException(status_code=404)

            app.add_middleware(PrototypePathGuard)

        app.mount("/", StaticFiles(directory=str(site_dir), html=True), name="site")
    return app


app = create_app()
