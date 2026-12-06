"""AV-1: a company identifier as a caller writes it (CIK, ticker, ISIN or LEI), resolved to the
CIK every route works with, before any route or demo-scope check runs.

Order: a CIK (``320193``, ``0000320193``, ``CIK320193``); an LEI (20 characters, ISO 17442
check digits); an ISIN (12 characters, ISO 6166 check digit) through the listed instrument's
issuer LEI, or for a US or Canadian ISIN through the security identifier it embeds (used here
only to find the company; it is never returned); otherwise a ticker (``BRK.B``, ``BRK-B``,
``brk/b`` are one ticker), a current ticker before a former one. Two companies with the same
current ticker are ambiguous: the caller gets the candidates and chooses, nothing is picked.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import date

from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from app.services.sec_client import normalize_cik

_CIK = re.compile(r"(?i)(?:cik)?0*\d{1,10}")
_LEI = re.compile(r"[A-Z0-9]{18}\d{2}")
_ISIN = re.compile(r"[A-Z]{2}[A-Z0-9]{9}\d")
_TICKER = re.compile(r"[A-Z0-9][A-Z0-9.\-/]{0,11}")
EMBEDDED_ID_PREFIXES = ("US", "CA")  # ISINs that embed a CUSIP: never echoed back


@dataclass
class Resolved:
    cik: str
    name: str | None
    matched_by: str  # cik | ticker | former_ticker | isin | lei
    input: str | None  # as the caller wrote it (None for an ISIN that embeds a CUSIP)

    def as_dict(self) -> dict:
        return {"input": self.input, "cik": self.cik, "name": self.name,
                "matched_by": self.matched_by}  # fmt: skip


@dataclass
class Unresolved(Exception):
    """No company (``candidates`` empty, ``suggestions`` from the name matcher) or more than one
    (``candidates``: the caller chooses)."""

    text: str
    candidates: list[dict] = field(default_factory=list)
    suggestions: list[dict] = field(default_factory=list)


def looks_like_identifier(text: str) -> bool:
    """A CIK, ticker, ISIN or LEI by shape. Anything else is left to the route's own 422."""
    t = text.strip().upper()
    return is_cik(t) or bool(_TICKER.fullmatch(t)) or is_isin(t) or is_lei(t)


def is_cik(text: str) -> bool:
    return bool(_CIK.fullmatch(text.strip()))


def _mod97(text: str) -> int:
    digits = "".join(str(int(c, 36)) for c in text)
    return int(digits) % 97


def is_lei(text: str) -> bool:
    return bool(_LEI.fullmatch(text)) and _mod97(text) == 1


def is_isin(text: str) -> bool:
    if not _ISIN.fullmatch(text):
        return False
    digits = "".join(str(int(c, 36)) for c in text[:-1])
    total = 0
    for i, ch in enumerate(reversed(digits)):
        n = int(ch) * (2 if i % 2 == 0 else 1)
        total += n // 10 + n % 10
    return (10 - total % 10) % 10 == int(text[-1])


def ticker_forms(text: str) -> list[str]:
    """The spellings a share-class ticker is stored under ("BRK-B" in the SEC's file)."""
    t = text.strip().upper()
    forms = [t, re.sub(r"[./]", "-", t), re.sub(r"[-/]", ".", t)]
    return list(dict.fromkeys(forms))


def _company_row(c) -> dict:
    from app.services.intel import display_name

    return {"cik": c.cik, "name": display_name(c.legal_name, c.ticker, c.registrant_name),
            "ticker": c.ticker, "exchange": c.exchange}  # fmt: skip


def resolve(db: Session, text: str, as_of: date | None = None) -> Resolved:
    from app.db.models import Company, CompanyAlias, CompanyLei, IssuerCusip, ListedInstrument

    raw = text.strip()
    if is_cik(raw):
        cik = normalize_cik(raw)
        name = db.scalar(select(Company.legal_name).where(Company.cik == cik))
        return Resolved(cik, name, "cik", raw)
    up = raw.upper()

    def one(ciks: set[str], how: str, echo: str | None) -> Resolved | None:
        if not ciks:
            return None
        rows = list(db.scalars(select(Company).where(Company.cik.in_(ciks))))
        if len(rows) == 1:
            return Resolved(rows[0].cik, _company_row(rows[0])["name"], how, echo)
        if len(rows) > 1:
            raise Unresolved(raw, candidates=[{**_company_row(c), "active": True} for c in rows])
        return None

    if is_lei(up):
        found = one(set(db.scalars(select(CompanyLei.cik).where(CompanyLei.lei == up))), "lei", up)
        if found:
            return found
    if is_isin(up):
        if up[:2] in EMBEDDED_ID_PREFIXES:  # the embedded security identifier, kept internal
            ciks = set(db.scalars(select(IssuerCusip.cik).where(IssuerCusip.cusip == up[2:11])))
            echo = None
        else:
            leis = select(ListedInstrument.issuer_lei).where(ListedInstrument.isin == up)
            ciks = set(db.scalars(select(CompanyLei.cik).where(CompanyLei.lei.in_(leis))))
            echo = up
        found = one(ciks, "isin", echo)
        if found:
            return found
    if _TICKER.fullmatch(up):
        forms = ticker_forms(up)
        listed = [Company.tickers.like(f'%"{f}"%') for f in forms]  # every class ticker
        current = set(db.scalars(select(Company.cik).where(
            or_(Company.ticker.in_(forms), *listed))))  # fmt: skip
        found = one(current, "ticker", raw)
        if found:
            return found
        alias = select(CompanyAlias).where(CompanyAlias.kind == "former_ticker",
                                           CompanyAlias.alias.in_(forms))  # fmt: skip
        former = list(db.scalars(alias))
        if as_of is not None:
            former = [a for a in former if (a.valid_from is None or a.valid_from <= as_of)
                      and (a.valid_to is None or as_of <= a.valid_to)]  # fmt: skip
        by_cik = {a.cik: a for a in former}
        if len(by_cik) > 1:
            rows = {c.cik: c for c in db.scalars(select(Company).where(Company.cik.in_(by_cik)))}
            raise Unresolved(raw, candidates=[
                {**_company_row(rows[c]), "active": False,
                 "former_ticker": a.alias, "until": a.valid_to.isoformat() if a.valid_to else None}
                for c, a in by_cik.items() if c in rows])  # fmt: skip
        found = one(set(by_cik), "former_ticker", raw)
        if found:
            return found
    raise Unresolved(raw, suggestions=_suggest(db, raw))


def _suggest(db: Session, text: str) -> list[dict]:
    from app.services.company_lookup import search_companies

    try:
        hits, _ = search_companies(db, text, limit=5)
    except Exception:  # noqa: BLE001 - suggestions are a courtesy, never the error
        return []
    return [_company_row(h.company) for h in hits][:5]
