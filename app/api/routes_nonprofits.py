"""NP-4: US exempt organizations (IRS) and Canadian registered charities (CRA)
(docs/contracts/nonprofits.md)."""

from __future__ import annotations

import re
from datetime import date

from fastapi import APIRouter, Depends, Path, Query
from sqlalchemy.orm import Session

from app.api.dependencies import db_session, require_reader
from app.core.errors import APIError
from app.schemas import nonprofits as npm
from app.services import nonprofits_api as np_api

router = APIRouter(tags=["nonprofits"])

_BN = r"^\d{9}RR\d{4}$"


def _years(value: str | None) -> list[int] | None:
    if not value:
        return None
    if not re.fullmatch(r"\d{4}(,\d{4})*", value):
        raise APIError(
            422, "invalid_parameter", "years takes comma-separated years, e.g. 2023,2024."
        )
    return [int(y) for y in value.split(",")]


@router.get(
    "/v1/nonprofits/search",
    responses={200: {"model": npm.NonprofitSearchResponse}},
    summary="Find US exempt organizations and Canadian charities",
)
def search(
    q: str | None = Query(None, max_length=200, description="A name, an EIN or a CRA BN (9 or 15)"),
    country: str | None = Query(None, pattern="^(US|CA)$"),
    region: str | None = Query(None, max_length=3, description="State or province code"),
    status: str | None = Query(None, pattern="^(active|revoked|unknown)$",
                               description="US status (CA status is not in the open data)"),
    designation: str | None = Query(None, pattern="^[ABCabc]$",
                                    description="CRA designation: A, B or C"),
    limit: int = Query(20, ge=1, le=np_api.MAX_LIMIT),
    offset: int = Query(0, ge=0, le=10_000),
    db: Session = Depends(db_session),
    _key=Depends(require_reader),
) -> dict:  # fmt: skip
    return np_api.search(db, q, country, region, status, designation, limit, offset)


@router.get(
    "/v1/nonprofits/{ein}",
    responses={200: {"model": npm.NonprofitUsProfile}},
    summary="A US exempt organization (IRS)",
)
def us_profile(
    ein: str = Path(..., pattern=r"^\d{2}-?\d{7}$", description="EIN, 9 digits"),
    db: Session = Depends(db_session),
    _key=Depends(require_reader),
) -> dict:
    try:
        return np_api.us_profile(db, ein)
    except np_api.NotFound:
        raise APIError(
            404, "nonprofit_not_found", f"No exempt organization with EIN {ein}."
        ) from None


@router.get(
    "/v1/charities/ca/{bn}",
    responses={200: {"model": npm.CharityProfile}},
    summary="A Canadian registered charity (CRA)",
)
def ca_profile(
    bn: str = Path(..., pattern=_BN, description="Business number, e.g. 118961838RR0001"),
    db: Session = Depends(db_session),
    _key=Depends(require_reader),
) -> dict:
    try:
        return np_api.ca_profile(db, bn)
    except np_api.NotFound:
        raise APIError(404, "charity_not_found", f"No registered charity with BN {bn}.") from None


@router.get(
    "/v1/charities/ca/{bn}/financials",
    responses={200: {"model": npm.CharityFinancials}},
    summary="A charity's T3010 figures, by year",
)
def ca_financials(
    bn: str = Path(..., pattern=_BN),
    years: str | None = Query(None, description="Comma-separated fiscal-period-end years"),
    db: Session = Depends(db_session),
    _key=Depends(require_reader),
) -> dict:
    try:
        return np_api.ca_financials(db, bn, _years(years))
    except np_api.NotFound:
        raise APIError(404, "charity_not_found", f"No registered charity with BN {bn}.") from None


@router.get(
    "/v1/charities/ca/{bn}/status",
    responses={200: {"model": npm.CharityStatus}},
    summary="A charity's registration status",
)
def ca_status(
    bn: str = Path(..., pattern=_BN),
    db: Session = Depends(db_session),
    _key=Depends(require_reader),
) -> dict:
    try:
        return np_api.ca_status(db, bn)
    except np_api.NotFound:
        raise APIError(404, "charity_not_found", f"No registered charity with BN {bn}.") from None


@router.get(
    "/v1/nonprofit-revocations",
    responses={200: {"model": npm.NonprofitRevocationsResponse}},
    summary="US automatic revocations (IRS)",
)
def revocations(
    since: date | None = Query(None, description="Posted on or after this date"),
    region: str | None = Query(None, max_length=3, description="State code"),
    limit: int = Query(20, ge=1, le=np_api.MAX_LIMIT),
    offset: int = Query(0, ge=0, le=10_000),
    db: Session = Depends(db_session),
    _key=Depends(require_reader),
) -> dict:
    return np_api.revocations(db, since, region, limit, offset)
