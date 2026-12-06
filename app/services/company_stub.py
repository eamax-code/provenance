"""P1-9: the keyless company stub (docs/contracts/company-stub.md): who a company is and its
latest filings, for any company in the data, so a company page never dead-ends without a key.

Identity as the SEC lists it (name, CIK, tickers, exchanges, SIC, state of incorporation, fiscal
year end, former names) and the latest ten filings, each linked to its sec.gov/Archives index.
No figure from the facts: financial data needs a key. Stored data only, never an SEC request.
"""

from __future__ import annotations

import json

from sqlalchemy import exists, select
from sqlalchemy.orm import Session

from app.db.models import Company, CompanyAlias, Filing
from app.services.form_names import form_label
from app.services.intel import display_name
from app.services.sec_client import filing_index_url

FILINGS = 10
SITEMAP_MAX_URLS = 50_000  # the sitemaps.org limit per file
NOTES = [
    "Identity and filings as the SEC lists them. Financial figures need an API key "
    "(the demo key covers the showcase companies).",
]


def _list(raw: str | None, fallback: str | None) -> list[str]:
    try:
        values = json.loads(raw) if raw else []
    except ValueError:
        values = []
    values = [v for v in values if isinstance(v, str) and v]
    return values or ([fallback] if fallback else [])


def build(db: Session, cik: str, showcase: set[str] | frozenset = frozenset()) -> dict | None:
    c = db.scalar(select(Company).where(Company.cik == cik))
    if c is None:
        return None
    former = db.execute(
        select(CompanyAlias.alias, CompanyAlias.valid_from, CompanyAlias.valid_to)
        .where(CompanyAlias.cik == cik, CompanyAlias.kind == "former")
        .order_by(CompanyAlias.valid_to.desc().nulls_last(), CompanyAlias.alias)
    ).all()
    filings = db.scalars(
        select(Filing).where(Filing.cik == cik)
        .order_by(Filing.filing_date.desc().nulls_last(), Filing.accession_number.desc())
        .limit(FILINGS)
    ).all()  # fmt: skip
    return {
        "cik": c.cik,
        "name": display_name(c.legal_name, c.ticker, c.registrant_name),
        "legal_name": c.legal_name,
        "tickers": _list(c.tickers, c.ticker),
        "exchanges": _list(c.exchanges, c.exchange),
        "sic": {"code": c.sic_code, "label": c.sic_description} if c.sic_code else None,
        "state_of_incorporation": c.state_of_incorporation,
        "fiscal_year_end": c.fiscal_year_end,
        "former_names": [{"name": n, "from": f.isoformat() if f else None,
                          "to": t.isoformat() if t else None} for n, f, t in former],
        "filings": [{"form": f.form_type, "form_label": form_label(f.form_type),
                     "filed_date": f.filing_date.isoformat() if f.filing_date else None,
                     "accession_number": f.accession_number,
                     "source_url": filing_index_url(c.cik, f.accession_number)}
                    for f in filings],
        "showcase": c.cik in showcase,
        "notes": list(NOTES),
    }  # fmt: skip


def sitemap_ciks(db: Session) -> list[str]:
    """Every company with at least one filing, by CIK: the stub sitemap's pages."""
    has_filing = exists().where(Filing.cik == Company.cik)
    return list(db.scalars(select(Company.cik).where(has_filing).order_by(Company.cik)))
