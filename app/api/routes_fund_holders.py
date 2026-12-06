"""Q-05: the funds and ETFs that reported holding a company on Form N-PORT
(docs/contracts/fund-holders.md). Information about what funds reported, not signals. Not
investment advice."""

from __future__ import annotations

from datetime import date

from fastapi import APIRouter, Depends, Path, Query, Request
from sqlalchemy.orm import Session

from app.api.dependencies import db_session, require_reader
from app.api.routes_companies import _ERRORS, _parse_cik_param, _require_company
from app.core.errors import APIError
from app.schemas import documented
from app.services import nport
from app.services.notes import with_detail

router = APIRouter(tags=["connections"])  # beside 13F and 13D/G on the Ownership tab
MAX_DAYS = 366
DEMO_ROWS = 10


@router.get(
    "/v1/companies/{cik}/fund-holders",
    responses={**_ERRORS, 200: {"model": documented.FundHoldersResponse}},
    summary="Registered funds and ETFs that reported holding the company on Form N-PORT",
    description="Each fund series' latest report (an NPORT-P/A replaces its original) with a "
    "report date in the window, and its holdings of this company as filed: shares, value in US "
    "dollars and the percentage of the fund's net assets, long or short. Funds report on "
    "different dates; never add classes or funds together. Only holdings identified as this "
    "company's are shown. Information about what funds reported, not signals. Not investment "
    "advice.",
)
def company_fund_holders(
    request: Request,
    cik: str = Path(max_length=13),
    since: date | None = Query(None, description="Report dates on or after this date"),
    until: date | None = Query(None, description="Report dates on or before this date"),
    as_of: date | None = Query(
        None, description="Only filings made, and data sets published, by this date"
    ),  # fmt: skip
    sort: str = Query("value", pattern="^(" + "|".join(nport.SORTS) + ")$"),
    limit: int = Query(100, ge=1, le=500),
    offset: int = Query(0, ge=0, le=10000),
    db: Session = Depends(db_session),
    _key=Depends(require_reader),
) -> dict:
    cik = _parse_cik_param(cik)
    _require_company(db, cik)
    if since and until and since > until:
        raise APIError(422, "invalid_parameter", "since must be on or before until.")
    if since and until and (until - since).days > MAX_DAYS:
        raise APIError(422, "invalid_parameter", f"At most {MAX_DAYS} days from since to until.")
    demo = getattr(request.state, "demo", False)
    if demo:
        limit, offset = min(limit, DEMO_ROWS), 0
    out = nport.build(db, cik, since, until, as_of, sort, limit, offset)
    if demo and out["meta"]["has_more"]:
        out["meta"].update(has_more=False, next_offset=None)
        shown, total = f"{len(out['data']):,}", f"{out['total']:,}"  # 2,232, as the page counts
        cap = f"The demo key shows at most {DEMO_ROWS} rows."
        out["notes"].append(f"Showing {shown} of {total}. {cap}")
    out["as_of"] = as_of.isoformat() if as_of else None
    out["sort"] = sort
    return with_detail(out)
