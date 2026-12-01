"""D-08: which registrant a combined filing's company facts belong to.

A combined 10-K or 10-Q (a parent with subsidiary co-registrants, a REIT with its operating
partnership) is one filing under several CIKs. Its undimensioned XBRL facts are the default
entity's: the registrant whose dei:EntityCentralIndexKey sits in the undimensioned context; the
others appear only on dei:LegalEntityAxis. The SEC's company facts, which hold only undimensioned
facts, can list such a filing under a co-registrant's CIK (NextEra's 2026 10-Qs under Florida Power
& Light), so the loader credits each fact from a combined filing to its default entity instead of
the company-facts file it came in. The default entity is read from the filing's cover report
(R1.htm, "Cover" or "Document and Entity Information"), a small document, through SecClient.
"""

from __future__ import annotations

import html
import re
from datetime import UTC, datetime

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.db.models import Company, Filing, FilingEntity

_ROW = re.compile(r"<tr\b[^>]*>(.*?)</tr>", re.S | re.I)
_DEFREF = re.compile(r"defref_([\w-]+(?:=[\w-]+)?)")
_ENTITY_AXES = ("LegalEntityAxis", "ConsolidatedEntitiesAxis")
_COVER_TITLE = re.compile(r"cover|document\s+and\s+entity|entity\s+information", re.I)


def _text(fragment: str) -> str:
    return re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", fragment))).strip()


def default_cik(report: str) -> str | None:
    """The CIK in the cover report's first dei:EntityCentralIndexKey row outside any entity-axis
    section (a co-registrant's own key follows its LegalEntityAxis row); None when there is
    none (not a cover report, or no key tagged)."""
    first = _ROW.search(report)
    if not first or not _COVER_TITLE.search(_text(first.group(1))):
        return None
    in_entity = False
    for row in _ROW.findall(report):
        ref = _DEFREF.search(row)
        if not ref:
            continue
        name = ref.group(1)
        if "Axis=" in name:
            axis = name.split("=", 1)[0].split("_", 1)[-1]
            in_entity = axis in _ENTITY_AXES
            continue
        if name.endswith("EntityCentralIndexKey") and not in_entity:
            # older reports give each registrant a column of one row ("0001090425 0000899045",
            # Lamar Advertising then Lamar Media): the first column is the undimensioned entity
            keys = re.findall(r"\b\d{1,10}\b", _text(row))
            return keys[0].zfill(10) if keys else None
    return None


def read(sec, filer_cik: str, accession: str) -> str | None:
    """The default entity's CIK, read from the filing's cover report (R1.htm, else the report
    FilingSummary.xml names as the cover); None when unreadable. Stops on 403 or 429."""
    from app.services.sec_client import SecClientError, SecNotFound

    base = f"https://www.sec.gov/Archives/edgar/data/{int(filer_cik)}/{accession.replace('-', '')}/"
    try:
        got = default_cik(sec.get_text(base + "R1.htm").data)
        if got:
            return got
        summary = sec.get_text(base + "FilingSummary.xml").data
    except SecNotFound:
        return None
    except SecClientError as e:
        if e.status_code in (403, 429):
            raise
        return None
    for rep in re.findall(r"<Report\b.*?</Report>", summary, re.S):
        short = re.search(r"<ShortName>(.*?)</ShortName>", rep, re.S)
        url = re.search(r"<HtmlFileName>(.*?)</HtmlFileName>", rep)
        if short and url and _COVER_TITLE.search(html.unescape(short.group(1))):
            try:
                return default_cik(sec.get_text(base + url.group(1).strip()).data)
            except SecNotFound:
                return None
    return None


def combined(db: Session, cik: str, accessions: list[str]) -> dict[str, list[str]]:
    """{accession: CIKs it may belong to} for the accessions in a company's facts that are
    combined filings: filed under more than one CIK in our filings, or whose accession prefix is
    another company we cover (a parent whose older filings we hold only under the subsidiary)."""
    accessions = sorted(set(accessions))
    if not accessions:
        return {}
    out: dict[str, set[str]] = {}
    for i in range(0, len(accessions), 1000):
        chunk = accessions[i:i + 1000]
        for acc, filer in db.execute(select(Filing.accession_number, Filing.cik)
                                     .where(Filing.accession_number.in_(chunk))):  # fmt: skip
            out.setdefault(acc, {cik}).add(filer)
    prefixes = {a[:10] for a in accessions} - {cik}
    covered = set()
    for i in range(0, len(prefixes), 1000):
        chunk = sorted(prefixes)[i:i + 1000]
        covered |= set(db.scalars(select(Company.cik).where(Company.cik.in_(chunk))))
    for acc in accessions:
        if acc[:10] in covered:
            out.setdefault(acc, {cik}).add(acc[:10])
    return {a: sorted(c) for a, c in out.items() if len(c) > 1}


def resolve(db: Session, sec, cik: str, accessions: list[str]) -> dict[str, str]:
    """{accession: default entity CIK} for the combined filings among a company's accessions:
    stored (filing_entities) or read now from the cover and stored. The CIK read counts when it
    is one of the filing's CIKs or a company we cover; otherwise (or unreadable) the filing is
    stored with no default and its facts stay where company facts put them."""
    cands = combined(db, cik, accessions)
    if not cands:
        return {}
    known: dict[str, str | None] = {}
    for i in range(0, len(cands), 1000):
        chunk = list(cands)[i:i + 1000]
        q = select(FilingEntity.accession_number, FilingEntity.default_cik)
        known.update(db.execute(q.where(FilingEntity.accession_number.in_(chunk))).all())
    out = {a: c for a, c in known.items() if c}
    if sec is None or not hasattr(sec, "get_text"):  # the bulk archives hold no documents
        return out
    for acc in (a for a in cands if a not in known):
        read_cik = read(sec, acc[:10] if acc[:10] in cands[acc] else cik, acc)
        ok = read_cik if read_cik and (read_cik in cands[acc] or db.scalar(
            select(Company.cik).where(Company.cik == read_cik))) else None  # fmt: skip
        db.merge(FilingEntity(accession_number=acc, default_cik=ok, read_cik=read_cik,
                              read_at=datetime.now(UTC)))  # fmt: skip
        if ok:
            out[acc] = ok
    db.flush()
    return out


def count(db: Session) -> int:
    return db.scalar(select(func.count()).select_from(FilingEntity)) or 0
