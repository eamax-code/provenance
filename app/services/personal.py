"""Individual filers: a person's address, phone and other contact fields are never stored or
served (PM, 11 Dec; F-015, QA 22 Dec: default deny).

EDGAR gives people a CIK too: a reporting owner on Forms 3, 4 and 5, or a filer of Schedule 13D or
13G, has a submissions record with a mailing (and sometimes business) address and a phone number.
The rule keeps contact fields only for a filer positively known to be an organisation: the SEC's
entity type ("operating", "investment"), an SIC code, or a filing only an entity makes (ORG_FORMS).
Everything else is withheld, whatever its name: a trust, family entity or firm that files only
ownership forms loses its address, which is an acceptable loss; a person kept would leak one.
"""

from __future__ import annotations

from typing import Any

from sqlalchemy import exists, select
from sqlalchemy.orm import Session

from app.db.models import Company, Filing

# every contact field of the SEC record (it carries no email or fax)
PERSONAL_FIELDS = ("business_address", "mailing_address", "phone", "website", "investor_website")
PERIODIC_FORMS = (
    "10-K", "10-K/A", "10-KT", "10-KT/A", "10-Q", "10-Q/A", "20-F", "20-F/A", "40-F", "40-F/A",
    "N-CSR", "N-CSR/A", "N-CSRS", "N-CSRS/A", "NPORT-P", "NPORT-P/A", "N-PORT-P",
)  # fmt: skip
# F-015 (QA, 22 Dec): default deny. Contact fields are kept only for a filer positively known to be
# an organisation: the SEC's entity type says so ("operating", "investment"), it has a SIC code, or
# it files forms only an entity files (periodic and current reports, registrations, proxy
# statements, Form D, fund forms). A filer that files only ownership forms (3, 4, 5, 13D, 13G, 144)
# or 13F holdings reports (an individual can be a 13F manager; QA, 22 Dec) is a person unless one of
# those holds: a name proves nothing (a family trust or a personal LLC files as "other" with no
# SIC, like a person).
ORG_TYPES = ("operating", "investment")
ORG_FORMS = PERIODIC_FORMS + (
    "8-K", "8-K/A", "6-K", "6-K/A", "10-12B", "10-12G", "S-1", "S-1/A", "S-3", "S-3/A", "S-4",
    "S-4/A", "S-8", "S-11", "F-1", "F-1/A", "F-3", "F-4", "F-10", "DEF 14A", "DEFA14A", "DEFM14A",
    "PRE 14A", "D", "D/A", "N-CEN", "N-2", "N-1A", "485BPOS",
    "497", "424B1", "424B2", "424B3", "424B4", "424B5", "N-CSR", "NPORT-EX", "40-F", "20-F",
    # unit investment trusts and other registered funds (QA, 22 Dec: 327 of the first 556 cleared)
    "S-6", "S-6/A", "N-8B-2", "N-8A", "N-8F", "24F-2NT", "497J", "497K", "N-6", "N-3", "N-4",
    "N-5", "N-14", "N-1A/A", "N-2/A", "485APOS", "N-CSRS", "N-MFP", "N-MFP2", "N-MFP3",
)  # fmt: skip


def _org_type(entity_type: Any, sic: Any) -> bool:
    return str(entity_type or "").strip().lower() in ORG_TYPES or bool(str(sic or "").strip())


def individual_payload(payload: dict) -> bool:
    """From a submissions record, before anything is stored: True unless positively an
    organisation (F-015: default deny)."""
    if _org_type(payload.get("entityType"), payload.get("sic")):
        return False
    recent = ((payload.get("filings") or {}).get("recent") or {}).get("form") or []
    return not ({str(f).strip().upper() for f in recent} & set(ORG_FORMS))


def individual_company(db: Session | None, company: Company) -> bool:
    """From the stored row, the same rule: True (contact fields withheld) unless the filer is
    positively an organisation by its entity type, SIC code or a filing only an entity makes."""
    if _org_type(company.entity_type, company.sic_code):
        return False
    if db is None:  # no session to look in: withhold
        return True
    return not db.scalar(select(exists().where(
        Filing.cik == company.cik, Filing.form_type.in_(ORG_FORMS))))  # fmt: skip


def withhold(out: Any, db: Session | None, company: Company) -> Any:
    """Null a person's contact fields on a response model (CompanyOut and kin)."""
    if individual_company(db, company):
        for field in PERSONAL_FIELDS:
            setattr(out, field, None)
    return out


def contact_field(company: Company, field: str, db: Session | None = None) -> Any:
    """F-015 (QA, 22 Dec): the one way app code reads a contact field (an address, a phone, a
    website): the stored value for a known organisation, None for anyone else, so no page, graph
    edge or derived state comes from a person's address."""
    if field not in PERSONAL_FIELDS:
        raise ValueError(field)
    value = getattr(company, field, None)
    if value is None:
        return None
    if db is None:
        from sqlalchemy.orm import object_session

        db = object_session(company)
    return None if individual_company(db, company) else value


def organisation_clause():
    """SQL: the Company row is positively an organisation (the rule above, for queries that filter
    on a contact field, such as the graph's companies in a state)."""
    from sqlalchemy import func, or_

    return or_(
        func.lower(Company.entity_type).in_(ORG_TYPES),
        (Company.sic_code.is_not(None)) & (Company.sic_code != ""),
        exists().where(Filing.cik == Company.cik, Filing.form_type.in_(ORG_FORMS)),
    )
