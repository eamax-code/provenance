from __future__ import annotations

import copy
import threading
import time
from datetime import date
from typing import Literal, Union

from fastapi import APIRouter, Depends, Path, Query, Request, Response
from sqlalchemy.orm import Session

from app.api.dependencies import db_session, enforce_ip_limit, ip_key, settings_dep
from app.core.config import Settings
from app.core.errors import APIError
from app.core.rate_limits import FixedWindowRateLimiter
from app.schemas import documented, fundamentals
from app.schemas.common import ErrorEnvelope
from app.schemas.public import CompanyStub, PublicCompanyBundle, PublicPlans, ShowcaseList
from app.services import company_overview as company_overview_service
from app.services import coverage as coverage_service
from app.services import live
from app.services import public as public_service
from app.services.sec_client import normalize_cik

router = APIRouter(prefix="/v1/public", tags=["public"])

PUBLIC_RATE_LIMIT_PER_MINUTE = 60
ip_limiter = FixedWindowRateLimiter(window_seconds=60, name="public-minute")
_ERRORS = {
    404: {"model": ErrorEnvelope},
    422: {"model": ErrorEnvelope},
    429: {"model": ErrorEnvelope},
}


PUBLIC_CACHE_SECONDS = 90  # P1-11: the same answer for every visitor, kept this long
_memo: dict[tuple, tuple[float, object]] = {}
_memo_lock = threading.Lock()


def _cached(key: tuple, compute):
    """P1-11: a keyless answer that is the same for everyone, computed once per
    PUBLIC_CACHE_SECONDS per parameter set (each caller gets its own copy)."""
    now = time.monotonic()
    with _memo_lock:
        hit = _memo.get(key)
    if hit is not None and now - hit[0] < PUBLIC_CACHE_SECONDS:
        return copy.deepcopy(hit[1])
    value = compute()
    with _memo_lock:
        _memo[key] = (now, value)
    return copy.deepcopy(value)


def reset_public_cache() -> None:
    with _memo_lock:
        _memo.clear()


def _guard(request: Request, response: Response) -> None:
    override = getattr(request.app.state.settings, "public_rate_limit_per_minute", 0)
    enforce_ip_limit(
        ip_limiter,
        "public:" + ip_key(request),
        override or PUBLIC_RATE_LIMIT_PER_MINUTE,
        "Too many requests to the public endpoints from this address.",
    )
    response.headers["Cache-Control"] = f"public, max-age={public_service.CACHE_TTL_SECONDS}"


@router.get(
    "/plans",
    response_model=PublicPlans,
    responses=_ERRORS,
    summary="Plan limits and prices: list, launch and yearly (public)",
)
def plans(request: Request, response: Response, settings: Settings = Depends(settings_dep)):
    _guard(request, response)
    return public_service.public_plans(settings)


@router.get(
    "/companies",
    response_model=ShowcaseList,
    responses=_ERRORS,
    summary="Showcase companies this deployment has ingested (public)",
)
def companies(
    request: Request,
    response: Response,
    db: Session = Depends(db_session),
    settings: Settings = Depends(settings_dep),
):
    _guard(request, response)
    return public_service.public_companies(db, settings)


# the keyless list, or its compact view (PM 6 Dec)
PUBLIC_SEARCH_200 = Union[documented.PublicCompanySearchResponse,  # noqa: UP007
                          fundamentals.PublicCompactSearchResponse]  # fmt: skip
SEARCH_RATE_LIMIT_PER_MINUTE = 60  # the compact view, per address: an autocomplete's budget
search_limiter = FixedWindowRateLimiter(window_seconds=60, name="public-search-minute")


@router.get(
    "/companies/search",
    responses={**_ERRORS, 200: {"model": PUBLIC_SEARCH_200}},
    summary="Find a company by name, ticker, former name or CIK (public, at most 10)",
    description="Stored data only, never calls the SEC. is_public_page says whether the "
    "company has a public page. view=compact (PM 6 Dec): the ranked hits of "
    "/v1/companies/search?view=compact with the EU and UK listings, identity fields only; q of "
    "2 characters or more; its own per-address limit of 60 a minute for autocompletes.",
)
def company_search(
    request: Request,
    response: Response,
    q: str = Query(min_length=1, max_length=100),
    view: Literal["full", "compact"] = Query("full", description="compact: ranked, with listings"),
    scope: Literal["us", "intl", "all"] | None = Query(None, description="view=compact only"),
    db: Session = Depends(db_session),
    settings: Settings = Depends(settings_dep),
):
    if view == "full":
        if scope is not None:
            raise APIError(422, "invalid_parameter", "scope goes with view=compact.",
                           details={"param": "view"})  # fmt: skip
        _guard(request, response)
        return live.public_company_search(db, settings, q)
    from app.services import search_v2
    from app.services.notes import with_detail

    enforce_ip_limit(search_limiter, "public-search:" + ip_key(request),
                     SEARCH_RATE_LIMIT_PER_MINUTE,
                     "Too many search requests from this address.")  # fmt: skip
    response.headers["Cache-Control"] = f"public, max-age={PUBLIC_CACHE_SECONDS}"
    key = q.strip()
    if len(key) < search_v2.PUBLIC_MIN_Q:
        raise APIError(422, "invalid_parameter",
                       f"q needs at least {search_v2.PUBLIC_MIN_Q} characters.",
                       details={"param": "q"})  # fmt: skip
    scope = scope or "all"
    return with_detail(
        _cached(
            ("search_compact", key, scope),
            lambda: search_v2.public_search(db, settings, key, scope),
        )
    )


@router.get(
    "/companies/{cik}",
    response_model=PublicCompanyBundle,
    responses=_ERRORS,
    summary="Public company page bundle: profile, filings, annual facts, freshness",
    description="Only companies in the showcase are available. Never triggers SEC requests.",
)
def company(
    request: Request,
    response: Response,
    cik: str = Path(max_length=13),
    db: Session = Depends(db_session),
    settings: Settings = Depends(settings_dep),
):
    _guard(request, response)
    try:
        normalize_cik(cik)
    except ValueError as exc:
        raise APIError(422, "invalid_parameter", "cik must be 1-10 digits.") from exc
    bundle = public_service.company_bundle(db, settings, cik)
    if bundle is None:
        raise APIError(404, "company_not_found", "This company is not part of the public showcase.")
    return bundle


@router.get(
    "/companies/{cik}/stub",
    response_model=CompanyStub,
    response_model_by_alias=True,
    responses=_ERRORS,
    summary="Any company's identity and latest filings, without a key (public)",
    description="Name, CIK, tickers, exchanges, SIC, state of incorporation, fiscal year end, "
    "former names and the latest 10 filings, each linked to its sec.gov/Archives index. Any "
    "company in the data, not only the showcase; no figures. A ticker, ISIN or LEI works in "
    "place of the CIK. Stored data only, never calls the SEC. Contract: "
    "docs/contracts/company-stub.md.",
)
def company_stub(
    request: Request,
    response: Response,
    cik: str = Path(max_length=13),
    db: Session = Depends(db_session),
    settings: Settings = Depends(settings_dep),
):
    """P1-9: a company page never dead-ends without a key."""
    from app.services import company_stub as stub_service

    _guard(request, response)
    try:
        cik = normalize_cik(cik)
    except ValueError as exc:
        raise APIError(422, "invalid_parameter", "cik must be 1-10 digits.") from exc

    def build():
        showcase, _ = public_service.showcase_ciks(db, settings)
        return stub_service.build(db, cik, set(showcase))

    body = _cached(("stub", cik), build)
    if body is None:
        raise APIError(404, "company_not_found", "No company with this CIK in the data.")
    return body


@router.get(
    "/companies/{cik}/overview",
    responses={**_ERRORS, 200: {"model": documented.OverviewResponse}},
    summary="Everything known about a company, for one page (public)",
    description="Identity and SEC metadata, former names, a cited summary, filing history, key "
    "annual figures, ten fiscal years, recent filings with 8-K item titles, filing activity, "
    "leadership changes, risk factor categories, peers by SIC and international listings. "
    "Showcase companies only; built from stored data, never calls the SEC.",
)
def company_overview(
    request: Request,
    response: Response,
    cik: str = Path(max_length=13),
    as_of: date | None = Query(
        None,
        description="Point in time: figures, filings, leadership and events as filed by this "
        "date (summary, peers, risk factors and listings stay current)",
    ),
    db: Session = Depends(db_session),
    settings: Settings = Depends(settings_dep),
):
    _guard(request, response)
    try:
        cik = normalize_cik(cik)
    except ValueError as exc:
        raise APIError(422, "invalid_parameter", "cik must be 1-10 digits.") from exc
    ciks, _ = public_service.showcase_ciks(db, settings)
    if cik not in ciks:
        raise APIError(404, "company_not_found", "This company is not part of the public showcase.")
    if as_of is not None:
        if as_of > date.today():
            raise APIError(422, "invalid_parameter", "as_of cannot be in the future.")
        first = company_overview_service.first_filing_date(db, cik)
        if first is None or as_of < first:
            when = f"{first.day} {first:%b %Y}" if first else "that date"
            raise APIError(
                422, "invalid_parameter", f"No filings before {when}; pick a later date."
            )
    body = public_service.cached(
        f"overview:{cik}:{as_of}", lambda: company_overview_service.build(db, cik, as_of=as_of)
    )
    if body is None:
        raise APIError(404, "company_not_found", "This company is not part of the public showcase.")
    return body


@router.get(
    "/listings/events",
    responses={**_ERRORS, 200: {"model": documented.PublicListingEventsResponse}},
    summary="Recent new listings, delistings and suspensions on covered venues (public)",
)
def listing_events(
    request: Request,
    response: Response,
    db: Session = Depends(db_session),
):
    _guard(request, response)
    return public_service.public_listing_events(db)


@router.get(
    "/ipos",
    responses={**_ERRORS, 200: {"model": documented.PublicIposResponse}},
    summary="Latest IPO milestones from EDGAR, newest first (public, at most 5)",
)
def live_ipos(
    request: Request,
    response: Response,
    limit: int = Query(live.MAX_LIMIT, ge=1, le=live.MAX_LIMIT),
    db: Session = Depends(db_session),
):
    _guard(request, response)
    return _cached(("ipos", limit), lambda: live.public_ipos(db, limit))


@router.get(
    "/ipos/pipeline",
    responses={**_ERRORS, 200: {"model": documented.PublicIpoPipelineResponse}},
    summary="Companies going public by stage, with deal terms (public)",
    description="Stored data only, never calls the SEC. The active pipeline only: activity in "
    "the last 120 days (or lock-ups ending within 180 days with lockup_within_days); the full "
    "history is on /v1/ipos with a key. Paged (limit at most 200, offset; P1-13): counts are "
    "the whole window's, total and meta the filtered list's. The first page includes featured, "
    "the opening deal with its evidence (as /v1/public/ipos/{cik}).",
)
def ipo_pipeline_public(
    request: Request,
    response: Response,
    days: int = Query(live.ACTIVE_DAYS, ge=1, le=live.ACTIVE_DAYS),
    lockup_within_days: int | None = Query(None, ge=1, le=live.LOCKUP_WINDOW_DAYS),
    stage: Literal[
        "confidential", "filed", "amended", "effective", "listing", "priced", "withdrawn"
    ]
    | None = Query(None, description="One stage"),  # fmt: skip
    blank_check: bool | None = Query(None, description="false leaves blank-check companies out"),
    limit: int = Query(live.PIPELINE_MAX, ge=1, le=live.PIPELINE_MAX),
    offset: int = Query(0, ge=0, le=10_000),
    db: Session = Depends(db_session),
):
    _guard(request, response)
    body = live.pipeline_page(
        _cached(
            ("pipeline", days, lockup_within_days),
            lambda: live.public_pipeline(db, days, "ipo", lockup_within_days),
        ),
        stage,
        blank_check,
        limit,
        offset,
    )
    cik = body.pop("featured_cik", None)
    if offset == 0:
        featured = copy.deepcopy(live.public_ipo(db, cik)) if cik else None
        body["featured"] = None if not featured or featured.get("outside_window") else featured
    return body


@router.get(
    "/ipos/{cik}",
    responses={**_ERRORS, 200: {"model": documented.PublicIpoResponse}},
    summary="One company going public: milestones and deal terms with their evidence (public)",
)
def ipo_public(
    request: Request,
    response: Response,
    cik: str = Path(max_length=13),
    db: Session = Depends(db_session),
):
    _guard(request, response)
    try:
        cik = normalize_cik(cik)
    except ValueError as exc:
        raise APIError(422, "invalid_parameter", "cik must be 1-10 digits.") from exc
    body = live.public_ipo(db, cik)
    if body is None:
        raise APIError(404, "not_going_public", "No IPO filings for this company in two years.")
    if body.get("outside_window"):
        raise APIError(
            403,
            "key_required",
            "This IPO is older than the public window (filings in the last 120 days, lock-ups "
            "ending in the next 180). Use GET /v1/ipos with an API key.",
        )
    return body


@router.get(
    "/coverage",
    responses={**_ERRORS, 200: {"model": documented.PublicCoverageResponse}},
    summary="What this service covers: filers, metrics with quality, forms read, history (public)",
    description="Served from a snapshot made when the quality report runs (and daily); its "
    "generated_at says when.",
)
def coverage(
    request: Request,
    response: Response,
    db: Session = Depends(db_session),
    settings: Settings = Depends(settings_dep),
):
    _guard(request, response)
    from app.services import filing_search

    body = dict(coverage_service.stored(db, settings))
    # P1-5: what /v1/search/filings can find, before anyone searches (the same shape as its
    # own coverage: section, items, forms, sections, companies, first and last filed)
    body["search_sections"] = _cached(("search_sections",), lambda: filing_search.coverage(db))
    from app.services.notes import dev, with_detail

    notes = list(body.get("notes") or [])
    if body.get("metrics_note"):
        notes += [coverage_service.METRICS_NOTE_READER, dev(body["metrics_note"])]
    body["notes"] = notes
    return with_detail(body)


@router.get(
    "/insider-activity",
    responses={**_ERRORS, 200: {"model": documented.PublicInsiderActivityResponse}},
    summary="Latest insider activity found in Forms 4 (public, at most 5)",
)
def live_insider_activity(
    request: Request,
    response: Response,
    limit: int = Query(live.MAX_LIMIT, ge=1, le=live.MAX_LIMIT),
    db: Session = Depends(db_session),
):
    _guard(request, response)
    return live.public_insider_activity(db, limit)


@router.get(
    "/events",
    responses={**_ERRORS, 200: {"model": documented.PublicEventsResponse}},
    summary="Latest notable filings: restatements, bankruptcies, officer changes and more "
    "(public, at most 5)",
)
def live_events(
    request: Request,
    response: Response,
    limit: int = Query(live.MAX_LIMIT, ge=1, le=live.MAX_LIMIT),
    db: Session = Depends(db_session),
):
    _guard(request, response)
    return _cached(("events", limit), lambda: live.public_events(db, limit))
