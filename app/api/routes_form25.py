"""P2-16: a company's Form 25 notices (docs/contracts/form25.md)."""

from __future__ import annotations

from datetime import date

from fastapi import APIRouter, Depends, Path, Query
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.dependencies import db_session, require_reader, strict_query
from app.core.errors import APIError
from app.db.models import Company
from app.schemas import documented
from app.schemas.common import ErrorEnvelope
from app.services.sec_client import normalize_cik

router = APIRouter()

_ERRORS = {
    401: {"model": ErrorEnvelope},
    403: {"model": ErrorEnvelope},
    404: {"model": ErrorEnvelope},
    422: {"model": ErrorEnvelope},
    429: {"model": ErrorEnvelope},
}


@router.get(
    "/v1/companies/{cik}/form25",
    tags=["companies"],
    responses={**_ERRORS, 200: {"model": documented.Form25Response}},
    summary="Form 25 notices: the class of securities each one removes from listing",
    description="Each Form 25 or 25-NSE with its description of the class as filed and the "
    "classes read from it; a class other than the common stock does not mean the company left "
    "the exchange. Contract: docs/contracts/form25.md.",
    dependencies=[Depends(strict_query)],
)
def form25_notices(
    cik: str = Path(max_length=13),
    as_of: date | None = Query(None, description="Only notices filed by this date"),
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0, le=10_000),
    db: Session = Depends(db_session),
    _key=Depends(require_reader),
):
    from app.services import form25

    try:
        cik = normalize_cik(cik)
    except ValueError as exc:
        raise APIError(422, "invalid_parameter", "cik must be 1-10 digits.",
                       details={"param": "cik"}) from exc  # fmt: skip
    if db.scalar(select(Company.cik).where(Company.cik == cik)) is None:
        raise APIError(404, "not_found", f"No company with CIK {cik}.")
    return form25.for_company(db, cik, as_of, limit, offset)
