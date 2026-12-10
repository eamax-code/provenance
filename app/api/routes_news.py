"""AV-14: company announcements from their own 8-Ks (docs/contracts/announcements.md)."""

from __future__ import annotations

from datetime import date

from fastapi import APIRouter, Depends, Path, Query, Request
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.api.dependencies import db_session, require_reader, settings_dep, strict_query
from app.core.config import Settings
from app.core.errors import APIError
from app.db.models import Company
from app.schemas import documented
from app.schemas.common import ErrorEnvelope
from app.services import announcements
from app.services.sec_client import normalize_cik

router = APIRouter(tags=["announcements"])

_ERRORS = {
    401: {"model": ErrorEnvelope},
    403: {"model": ErrorEnvelope},
    404: {"model": ErrorEnvelope},
    422: {"model": ErrorEnvelope},
    429: {"model": ErrorEnvelope},
}
MAX_SYMBOLS = 25


def _items(items: str | None) -> list[str] | None:
    if not items:
        return None
    got = [i.strip() for i in items.split(",") if i.strip()]
    bad = [i for i in got if i not in announcements.PHASE1_ITEMS]
    if bad:
        raise APIError(422, "invalid_parameter",
                       f"items must be among {', '.join(announcements.PHASE1_ITEMS)}.",
                       details={"param": "items"})  # fmt: skip
    return got


def _page(rows: list[dict], has_more: bool, limit: int, offset: int) -> dict:
    return {"data": rows, "meta": {"limit": limit, "offset": offset, "has_more": has_more},
            "notes": announcements.NOTES}  # fmt: skip


@router.get(
    "/v1/companies/{cik}/news",
    responses={**_ERRORS, 200: {"model": documented.AnnouncementsResponse}},
    summary="What a company announced in its 8-Ks: its press releases' own headings and first "
    "words",
    description="Items 2.02, 1.01, 2.01 and 5.02. The title is the release's heading as written, "
    "else the item's label; no sentiment or score. Contract: docs/contracts/announcements.md.",
    dependencies=[Depends(strict_query)],
)
def company_news(
    cik: str = Path(max_length=13),
    from_: date | None = Query(None, alias="from", description="Filed on or after"),
    to: date | None = Query(None, description="Filed on or before"),
    items: str | None = Query(None, max_length=40, description="e.g. 2.02,5.02"),
    as_of: date | None = Query(None, description="Only filings made by this date"),
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0, le=10_000),
    db: Session = Depends(db_session),
    _key=Depends(require_reader),
):
    try:
        cik = normalize_cik(cik)
    except ValueError as exc:
        raise APIError(422, "invalid_parameter", "cik must be 1-10 digits.",
                       details={"param": "cik"}) from exc  # fmt: skip
    if db.scalar(select(Company.cik).where(Company.cik == cik)) is None:
        raise APIError(404, "not_found", f"No company with CIK {cik}.")
    rows, more = announcements.search(db, [cik], from_, to, _items(items), as_of, limit, offset)
    return _page(rows, more, limit, offset)


@router.get(
    "/v1/news",
    responses={**_ERRORS, 200: {"model": documented.AnnouncementsResponse}},
    summary="Announcements for several companies, newest first (tickers or CIKs)",
    description="The same rows as /v1/companies/{cik}/news for up to 25 companies. Contract: "
    "docs/contracts/announcements.md.",
    dependencies=[Depends(strict_query)],
)
def news(
    request: Request,
    symbols: str = Query(..., max_length=400, description="Tickers or CIKs, comma-separated"),
    from_: date | None = Query(None, alias="from", description="Filed on or after"),
    to: date | None = Query(None, description="Filed on or before"),
    items: str | None = Query(None, max_length=40, description="e.g. 2.02,5.02"),
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0, le=10_000),
    db: Session = Depends(db_session),
    settings: Settings = Depends(settings_dep),
    _key=Depends(require_reader),
):
    wanted = [s.strip() for s in symbols.split(",") if s.strip()]
    if not wanted or len(wanted) > MAX_SYMBOLS:
        raise APIError(422, "invalid_parameter",
                       f"symbols takes 1 to {MAX_SYMBOLS} tickers or CIKs.",
                       details={"param": "symbols"})  # fmt: skip
    ciks = []
    for s in wanted:
        cik = None
        if s.isdigit():
            cik = db.scalar(select(Company.cik).where(Company.cik == normalize_cik(s)))
        else:
            cik = db.scalar(select(Company.cik).where(func.upper(Company.ticker) == s.upper()))
        if cik is None:
            raise APIError(404, "not_found", f"No company for symbol {s}.",
                           details={"param": "symbols"})  # fmt: skip
        ciks.append(cik)
    if getattr(request.state, "demo", False):
        from app.services.public import showcase_ciks

        allowed = set(showcase_ciks(db, settings)[0])
        if any(c not in allowed for c in ciks):
            raise APIError(403, "demo_scope", "The demo key covers the showcase companies; use "
                           "a free key for any company.")  # fmt: skip
    rows, more = announcements.search(db, ciks, from_, to, _items(items), None, limit, offset)
    return _page(rows, more, limit, offset)
