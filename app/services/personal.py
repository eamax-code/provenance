"""Individual filers: a person's address, phone and other contact fields are never stored or
served (PM, 11 Dec).

EDGAR gives people a CIK too. A reporting owner on Forms 3, 4 and 5 has a submissions record
with a mailing (and sometimes business) address and a phone number, and ingesting that CIK
stored them on its Company row. The overview then served them. The rule errs toward removal: a
trust or family entity that looks like a person loses its address, which is an acceptable loss.

A filer counts as an individual when all of these hold:
- the SEC's entity type is "other";
- it has no SIC code;
- it files no periodic report of its own (10-K, 10-Q, 20-F, 40-F, N-CSR, N-PORT);
- it files Forms 3, 4 or 5 as a reporting owner;
- its legal name as filed carries no legal-form word (LLC, L.P., Inc., Ltd, Corp, GmbH, ...;
  FIRM_WORDS), matched as a whole word. A firm such as Goldman Sachs & Co. LLC files as "other"
  with no SIC too. "Trust" is not a firm word: many trusts are personal (PM, 11 Dec, option b).
  The check is weighted toward the error that matters: a person kept would leak an address, a
  firm withheld only loses one.
"""

from __future__ import annotations

import re
from typing import Any

from sqlalchemy import exists, select
from sqlalchemy.orm import Session

from app.db.models import Company, Filing, InsiderFiling

# every contact field of the SEC record (it carries no email or fax)
PERSONAL_FIELDS = ("business_address", "mailing_address", "phone", "website", "investor_website")
PERIODIC_FORMS = (
    "10-K", "10-K/A", "10-KT", "10-KT/A", "10-Q", "10-Q/A", "20-F", "20-F/A", "40-F", "40-F/A",
    "N-CSR", "N-CSR/A", "N-CSRS", "N-CSRS/A", "NPORT-P", "NPORT-P/A", "N-PORT-P",
)  # fmt: skip
OWNER_FORMS = ("3", "3/A", "4", "4/A", "5", "5/A")
FIRM_WORDS = (
    "llc", "l.l.c.", "l.l.c", "lp", "l.p.", "l.p", "llp", "l.l.p.", "inc", "inc.", "incorporated",
    "ltd", "ltd.", "limited", "corp", "corp.", "corporation", "plc", "gmbh", "ag", "s.a.", "n.v.",
    "b.v.", "fund", "holdings", "securities", "financial", "management", "partners", "capital",
)  # fmt: skip
# whole words: not preceded or followed by a letter or digit ("Incorvaia", "Capitano" are people)
_FIRM = re.compile(
    r"(?<![a-z0-9])(?:"
    + "|".join(re.escape(w) for w in sorted(FIRM_WORDS, key=len, reverse=True))
    + r")(?![a-z0-9])",
    re.I,
)


def firm_name(name: Any) -> bool:
    return bool(_FIRM.search(str(name or "")))


def _other_without_sic(entity_type: Any, sic: Any) -> bool:
    return str(entity_type or "").strip().lower() == "other" and not str(sic or "").strip()


def individual_payload(payload: dict) -> bool:
    """From a submissions record, before anything is stored."""
    if not _other_without_sic(payload.get("entityType"), payload.get("sic")):
        return False
    if firm_name(payload.get("name")):
        return False
    recent = ((payload.get("filings") or {}).get("recent") or {}).get("form") or []
    forms = {str(f).strip().upper() for f in recent}
    if forms & set(PERIODIC_FORMS):
        return False
    owner = str(payload.get("insiderTransactionForOwnerExists") or "").strip() in ("1", "True")
    return owner or bool(forms & set(OWNER_FORMS))


def individual_company(db: Session | None, company: Company) -> bool:
    """From the stored row: the same rule, read from our tables."""
    if not _other_without_sic(company.entity_type, company.sic_code):
        return False
    if firm_name(company.legal_name):
        return False
    if db is None:  # no session to look in: treat the candidate as a person
        return True
    periodic = db.scalar(select(exists().where(
        Filing.cik == company.cik, Filing.form_type.in_(PERIODIC_FORMS))))  # fmt: skip
    if periodic:
        return False
    owner = db.scalar(select(exists().where(InsiderFiling.owner_cik == company.cik)))
    return bool(company.insider_filings_as_owner) or bool(owner)


def withhold(out: Any, db: Session | None, company: Company) -> Any:
    """Null a person's contact fields on a response model (CompanyOut and kin)."""
    if individual_company(db, company):
        for field in PERSONAL_FIELDS:
            setattr(out, field, None)
    return out
