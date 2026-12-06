"""P-01b: filed figures for a price the reader types (docs/contracts/valuation-inputs.md).
No market price: never accepted, stored or returned, and no multiple. Not investment advice."""

from __future__ import annotations

from datetime import date

from fastapi import APIRouter, Depends, Path, Query
from sqlalchemy.orm import Session

from app.api.dependencies import db_session, require_reader
from app.api.routes_companies import _ERRORS, _parse_cik_param, _require_company
from app.schemas import documented
from app.services import valuation_inputs
from app.services.notes import with_detail

router = APIRouter(tags=["companies"])


@router.get(
    "/v1/companies/{cik}/valuation-inputs",
    responses={**_ERRORS, 200: {"model": documented.ValuationInputsResponse}},
    summary="Filed figures for valuing the company at a price you supply",
    description="Only figures from the company's filings, each with its concept, period and "
    "filing: cover-page shares, TTM revenue, net income, operating cash flow, capex, D&A and "
    "operating income (sum of the last 4 quarters), the fiscal year's diluted EPS and dividends "
    "per share as filed, the latest equity, debt and cash. share_basis and sector_basis say when "
    "per-share or EV-based measures do not apply. No market price and no multiple: the page "
    "computes them from a price the reader enters. Not investment advice.",
)
def company_valuation_inputs(
    cik: str = Path(max_length=13),
    as_of: date | None = Query(None, description="Only filings made by this date"),
    db: Session = Depends(db_session),
    _key=Depends(require_reader),
) -> dict:
    cik = _parse_cik_param(cik)
    company = _require_company(db, cik)
    out = valuation_inputs.build(db, company, as_of)
    out["as_of"] = as_of.isoformat() if as_of else None
    return with_detail(out)
