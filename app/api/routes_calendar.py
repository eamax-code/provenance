"""X-15: calendars for a company, a watchlist and a list of companies
(docs/contracts/calendar.md). Derived dates say derived and give their rule."""

from __future__ import annotations

from datetime import date, timedelta

from fastapi import APIRouter, Depends, Path, Query, Request, Response
from sqlalchemy.orm import Session

from app.api.dependencies import db_session, require_api_key, require_reader, settings_dep
from app.api.routes_companies import _ERRORS, _parse_cik_param, _require_company
from app.api.routes_watchlists import _ciks as watchlist_ciks
from app.api.routes_watchlists import _get as get_watchlist
from app.api.routes_watchlists import _public_id
from app.core.config import Settings
from app.core.errors import APIError
from app.db.models import ApiKey
from app.schemas import documented, fundamentals
from app.services import company_calendar as cal
from app.services.sec_client import normalize_cik

router = APIRouter(tags=["companies"])
MAX_CIKS = 50
_KINDS_DOC = "Comma-separated: " + ", ".join(cal.KINDS)


def _range(from_: date | None, to: date | None, kinds: str | None) -> tuple:
    today = date.today()
    start = from_ or today - timedelta(days=90)
    end = to or today + timedelta(days=180)
    if start > end:
        raise APIError(422, "invalid_parameter", "from must be on or before to.")
    if (end - start).days > cal.MAX_RANGE_DAYS:
        raise APIError(422, "invalid_parameter",
                       f"from and to can be at most {cal.MAX_RANGE_DAYS} days apart.")  # fmt: skip
    wanted = tuple(k.strip() for k in kinds.split(",") if k.strip()) if kinds else cal.KINDS
    unknown = [k for k in wanted if k not in cal.KINDS]
    if unknown:
        raise APIError(422, "invalid_parameter", f"Unknown calendar kind: {', '.join(unknown)}.")
    return start, end, wanted


def _body(start, end, data, **extra) -> dict:
    return {**extra, "from": start.isoformat(), "to": end.isoformat(), "data": data,
            "notes": cal.NOTES}  # fmt: skip


@router.get(
    "/v1/companies/{cik}/calendar",
    responses={**_ERRORS, 200: {"model": documented.CompanyCalendarResponse}},
    summary="Filing deadlines (derived), late notices, IPO dates and Form 144 windows",
)
def company_calendar(
    cik: str = Path(max_length=13),
    from_: date | None = Query(None, alias="from"),
    to: date | None = Query(None),
    kinds: str | None = Query(None, max_length=200, description=_KINDS_DOC),
    db: Session = Depends(db_session),
    _key=Depends(require_reader),
) -> dict:
    cik = _parse_cik_param(cik)
    company = _require_company(db, cik)
    start, end, wanted = _range(from_, to, kinds)
    return _body(start, end, cal.for_company(db, company, start, end, wanted), cik=cik)


@router.get("/v1/watchlists/{wid}/calendar",
            responses={**_ERRORS,
                       200: {"model": documented.WatchlistCalendarResponse}},
            tags=["watches"],
            summary="The calendar of every company in one of your watchlists")  # fmt: skip
def watchlist_calendar(
    wid: str = Path(max_length=40),
    from_: date | None = Query(None, alias="from"),
    to: date | None = Query(None),
    kinds: str | None = Query(None, max_length=200, description=_KINDS_DOC),
    db: Session = Depends(db_session),
    key: ApiKey = Depends(require_api_key),
) -> dict:
    w = get_watchlist(db, key, wid)
    start, end, wanted = _range(from_, to, kinds)
    data, truncated = cal.for_companies(db, watchlist_ciks(db, w), start, end, wanted)
    return _body(start, end, data, id=_public_id(w),
                 meta={"truncated": truncated, "cap": cal.WATCHLIST_CAP})  # fmt: skip


@router.get(
    "/v1/calendar",
    responses={**_ERRORS, 200: {"model": documented.CalendarResponse}},
    summary="The calendar of up to 50 companies (a watchlist kept in the browser)",
)
def calendar_for_ciks(
    request: Request,
    ciks: str = Query(..., max_length=700, description="Comma-separated CIKs, at most 50"),
    from_: date | None = Query(None, alias="from"),
    to: date | None = Query(None),
    kinds: str | None = Query(None, max_length=200, description=_KINDS_DOC),
    db: Session = Depends(db_session),
    settings: Settings = Depends(settings_dep),
    _key=Depends(require_reader),
) -> dict:
    try:
        wanted_ciks = list(dict.fromkeys(normalize_cik(c) for c in ciks.split(",") if c.strip()))
    except ValueError as exc:
        raise APIError(422, "invalid_parameter", "ciks must be 1-10 digit CIKs.") from exc
    if not wanted_ciks or len(wanted_ciks) > MAX_CIKS:
        raise APIError(422, "invalid_parameter", f"Give 1 to {MAX_CIKS} CIKs.")
    if getattr(request.state, "demo", False):
        from app.services.public import showcase_ciks

        allowed = set(showcase_ciks(db, settings)[0])
        if any(c not in allowed for c in wanted_ciks):
            raise APIError(403, "demo_scope",
                           "The demo key covers the public showcase companies only.")  # fmt: skip
    start, end, wanted = _range(from_, to, kinds)
    data, truncated = cal.for_companies(db, wanted_ciks, start, end, wanted)
    return _body(start, end, data, ciks=wanted_ciks,
                 meta={"truncated": truncated, "cap": cal.WATCHLIST_CAP})  # fmt: skip


# ---- AV-9 and UX P2-3: the market-wide calendar ------------------------------------------

MARKET_DOC = ("Comma-separated: earnings, filing_deadline, late_notice, ipo, split (all when "
              "omitted)")  # fmt: skip


def _market_range(from_: date | None, to: date | None, kinds: str | None,
                  today: date) -> tuple[date, date, tuple[str, ...]]:  # fmt: skip
    from app.services import market_calendar as mc

    start = from_ or today - timedelta(days=7)
    end = to or today + timedelta(days=30)
    if start > end:
        raise APIError(422, "invalid_parameter", "from must not be after to.",
                       details={"param": "from"})  # fmt: skip
    if (end - start).days > mc.MAX_RANGE_DAYS:
        raise APIError(422, "invalid_parameter",
                       f"from and to are at most {mc.MAX_RANGE_DAYS} days apart.",
                       details={"param": "to"})  # fmt: skip
    wanted = tuple(k.strip() for k in kinds.split(",") if k.strip()) if kinds else mc.KINDS
    bad = [k for k in wanted if k not in mc.KINDS]
    if bad or not wanted:
        raise APIError(422, "invalid_parameter",
                       f"Unknown kind: {', '.join(bad) or '(none)'}. Kinds: "
                       f"{', '.join(mc.KINDS)}.", details={"param": "kinds"})  # fmt: skip
    return start, end, tuple(dict.fromkeys(wanted))


@router.get(
    "/v1/calendar/market",
    tags=["events"],
    responses={**_ERRORS, 200: {"model": fundamentals.MarketCalendarResponse}},
    summary="What happens across every company in a date range: earnings, deadlines, late "
    "notices, IPOs, splits",
    description="Earnings releases filed (8-K Item 2.02) and expected (52 weeks after the same "
    "quarter last year, labelled), 10-K and 10-Q due dates by filer status, late notices, IPO "
    "pricings and lock-up ends, stock splits. At most 92 days; paged. As iCalendar: "
    "/v1/calendar/market.ics. Contract: docs/contracts/market-calendar.md.",
)
def market_calendar(
    from_: date | None = Query(None, alias="from", description="Default: 7 days ago"),
    to: date | None = Query(None, description="Default: 30 days ahead; at most 92 days on"),
    kinds: str | None = Query(None, max_length=200, description=MARKET_DOC),
    limit: int = Query(200, ge=1, le=1000),
    offset: int = Query(0, ge=0, le=100_000),
    db: Session = Depends(db_session),
    _key=Depends(require_reader),
) -> dict:
    from app.services import market_calendar as mc
    from app.services.notes import with_detail

    start, end, wanted = _market_range(from_, to, kinds, date.today())
    body = mc.cached_build(db, start, end, wanted, date.today())
    total = len(body["data"])
    body["data"] = body["data"][offset : offset + limit]
    body["meta"] = {"limit": limit, "offset": offset, "has_more": offset + limit < total,
                    "total": total}  # fmt: skip
    return with_detail(body)


ICS_LIMIT_PER_MINUTE = 30  # per address: a calendar app polls, people do not
ICS_BACK, ICS_AHEAD = 7, 30  # the keyless window, in days around today


def _keyless_range(from_: date | None, to: date | None, kinds: str | None,
                   today: date) -> tuple[date, date, tuple[str, ...]]:  # fmt: skip
    """The keyless window (the .ics feed and /v1/public/calendar/market): 7 days back to 30
    ahead; other ranges are on /v1/calendar/market with a key."""
    start, end, wanted = _market_range(from_, to, kinds, today)
    if start < today - timedelta(days=ICS_BACK) or end > today + timedelta(days=ICS_AHEAD):
        raise APIError(422, "invalid_parameter",
                       f"Without a key the calendar covers {ICS_BACK} days back to {ICS_AHEAD} "
                       "ahead; other ranges are on /v1/calendar/market with a key.",
                       details={"param": "from" if start < today - timedelta(days=ICS_BACK)
                                else "to"})  # fmt: skip
    return start, end, wanted


@router.get(
    "/v1/calendar/market.ics",
    tags=["events"],
    responses={
        **_ERRORS,
        200: {
            "content": {"text/calendar": {}},
            "description": "iCalendar (RFC 5545), one all-day event per item",
        },
    },
    summary="The market calendar as iCalendar, without a key, to subscribe to in a calendar app",
    description="Keyless (PM 6 Dec): a calendar app stores and syncs the URL, so an API key never "
    "goes in it; api_key in the query is refused (422), the demo key aside. Covers 7 days back "
    "to 30 ahead; kinds as /v1/calendar/market. Per-address limit.",
)
def market_calendar_ics(
    request: Request,
    from_: date | None = Query(None, alias="from", description="From 7 days ago at the earliest"),
    to: date | None = Query(None, description="30 days ahead at the latest"),
    kinds: str | None = Query(None, max_length=200, description=MARKET_DOC),
    db: Session = Depends(db_session),
):
    from datetime import UTC, datetime

    from fastapi.responses import Response

    from app.api.dependencies import enforce_ip_limit, ip_key
    from app.api.routes_public import ip_limiter
    from app.services import market_calendar as mc

    key = request.query_params.get("api_key")
    if key is not None and key != "demo":
        raise APIError(422, "invalid_parameter",
                       "API keys never go in URLs: a calendar app stores, syncs and logs this "
                       "one. The calendar feed needs no key; send keys in the X-API-Key header "
                       "elsewhere.", details={"param": "api_key"})  # fmt: skip
    enforce_ip_limit(ip_limiter, "ics:" + ip_key(request), ICS_LIMIT_PER_MINUTE,
                     "Too many calendar requests from this address.")  # fmt: skip
    today = date.today()
    start, end, wanted = _keyless_range(from_, to, kinds, today)
    body = mc.cached_build(db, start, end, wanted, today)
    stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    return Response(
        mc.to_ics(body, stamp),
        media_type="text/calendar; charset=utf-8",
        headers={
            "Content-Disposition": 'inline; filename="market-calendar.ics"',
            "Cache-Control": f"public, max-age={mc.CACHE_SECONDS}",
        },
    )


@router.get(
    "/v1/public/calendar/market",
    tags=["public"],
    responses={**_ERRORS, 200: {"model": fundamentals.MarketCalendarResponse}},
    summary="The market calendar without a key, 7 days back to 30 ahead (public)",
    description="The same items, counts and notes as /v1/calendar/market, for the keyless window "
    "only (as the .ics feed); other ranges, and CSV, are on /v1/calendar/market with a key. "
    "Per-address public limit; kept 10 minutes.",
)
def market_calendar_public(
    request: Request,
    response: Response,
    from_: date | None = Query(None, alias="from", description="From 7 days ago at the earliest"),
    to: date | None = Query(None, description="30 days ahead at the latest"),
    kinds: str | None = Query(None, max_length=200, description=MARKET_DOC),
    limit: int = Query(200, ge=1, le=1000),
    offset: int = Query(0, ge=0, le=100_000),
    db: Session = Depends(db_session),
) -> dict:
    from app.api.csv_format import wants_csv
    from app.api.routes_public import _guard
    from app.services import market_calendar as mc
    from app.services.notes import with_detail

    _guard(request, response)
    if wants_csv(request.scope) == "csv":  # CSV stays keyed (PM 6 Dec)
        raise APIError(422, "invalid_parameter",
                       "CSV of the calendar is on /v1/calendar/market with a key.",
                       details={"param": "format"})  # fmt: skip
    response.headers["Cache-Control"] = f"public, max-age={mc.CACHE_SECONDS}"
    today = date.today()
    start, end, wanted = _keyless_range(from_, to, kinds, today)
    body = mc.cached_build(db, start, end, wanted, today)
    total = len(body["data"])
    body["data"] = body["data"][offset : offset + limit]
    body["meta"] = {"limit": limit, "offset": offset, "has_more": offset + limit < total,
                    "total": total}  # fmt: skip
    return with_detail(body)
