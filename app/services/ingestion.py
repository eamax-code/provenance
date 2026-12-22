"""Ingestion: SEC payloads -> companies, filings, facts, runs, notification events.

Idempotent: re-running on the same payload inserts nothing new, preserves
first_detected_at, and updates processed_at / changed metadata only.
"""

from __future__ import annotations

import hashlib
import json
import logging
import re
import uuid
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, timedelta
from typing import Any

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.core.logging import log_event
from app.db.models import (
    Company,
    CompanyAlias,
    DividendFact,
    FinancialFact,
    IngestionRun,
    utcnow,
)
from app.db.models import Filing as FilingRow
from app.db.retraction import MISATTRIBUTED
from app.services import (
    eps_reconcile,
    events,
    filing_conflicts,
    implausible,
    ipo_pipeline,
    notifications,
)
from app.services.fact_normalizer import (
    DIVIDEND_CONCEPTS,
    NormalizedFact,
    normalize_company_facts,
)
from app.services.form8k import normalize_items
from app.services.sec_client import (
    SecClient,
    SecClientError,
    SecNotFound,
    SecUnavailable,
    filing_index_url,
    normalize_cik,
    submissions_url,
    ticker_exchange_url,
)

logger = logging.getLogger("app.ingestion")


class IngestionError(Exception):
    pass


@dataclass
class CompanyRecord:
    cik: str
    legal_name: str
    ticker: str | None
    exchange: str | None
    sic_code: str | None
    sic_description: str | None
    entity_type: str | None
    state_of_incorporation: str | None
    fiscal_year_end: str | None
    source_url: str
    # (name, used from, used to) for each name the SEC lists as the company's former name
    former_names: list[tuple[str, date | None, date | None]] = field(default_factory=list)
    metadata: dict = field(default_factory=dict)  # Company columns from parse_metadata (#9)


@dataclass
class FilingRecord:
    cik: str
    accession_number: str
    form_type: str
    filing_date: date | None
    report_date: date | None
    accepted_at: datetime | None
    primary_document: str | None
    source_url: str
    quality_status: str
    notes: list[str] = field(default_factory=list)
    from_history_page: bool = False
    items: str | None = None  # 8-K item codes, e.g. "5.02,9.01"

    def payload_hash(self) -> str:
        return hashlib.sha256(
            json.dumps(
                {
                    "accn": self.accession_number,
                    "form": self.form_type,
                    "filing_date": self.filing_date.isoformat() if self.filing_date else None,
                    "report_date": self.report_date.isoformat() if self.report_date else None,
                    "accepted_at": self.accepted_at.isoformat() if self.accepted_at else None,
                    "primary_document": self.primary_document,
                },
                sort_keys=True,
            ).encode("utf-8")
        ).hexdigest()


@dataclass
class IngestResult:
    cik: str
    run_id: uuid.UUID
    filings_seen: int = 0
    filings_inserted: int = 0
    filings_updated: int = 0
    facts_seen: int = 0
    facts_inserted: int = 0
    facts_updated: int = 0
    new_filing_ids: list[uuid.UUID] = field(default_factory=list)
    notifications_created: int = 0
    errors: list[str] = field(default_factory=list)
    facts_available: bool = True
    history_pages_fetched: int = 0


# --- parsing --------------------------------------------------------------------------------


def parse_iso_date(value: Any) -> date | None:
    if not value or not isinstance(value, str):
        return None
    try:
        return date.fromisoformat(value[:10])
    except ValueError:
        return None


def parse_timestamp(value: Any) -> datetime | None:
    """Parse an SEC acceptanceDateTime. Returns None unless it is a full timestamp."""
    if not value or not isinstance(value, str):
        return None
    text = value.strip()
    if len(text) < 16:  # date-only strings are not precise timestamps
        return None
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    try:
        dt = datetime.fromisoformat(text)
    except ValueError:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=UTC)  # SEC publishes acceptance times in UTC with a Z suffix
    return dt.astimezone(UTC)


def _str_or_none(value: Any) -> str | None:
    if value is None:
        return None
    text = str(value).strip()
    return text or None


def _address(value: Any) -> str | None:
    if not isinstance(value, dict):
        return None
    keys = ("street1", "street2", "city", "stateOrCountry", "zipCode")
    parts = {k: _str_or_none(value.get(k)) for k in keys}
    if not any(parts.values()):
        return None
    from app.services.places import clean

    # K-06: the country from the state/country code; EDGAR's isForeignLocation is often missing,
    # which made Toyota (M0) and SAP (2M) "United States"
    return json.dumps(clean(parts))


def _category(value: Any) -> str | None:
    """'Non-accelerated filer<br>Smaller reporting company' -> 'Non-accelerated filer; Smaller
    reporting company' (the SEC separates statuses with an HTML line break)."""
    parts = [p.strip() for p in re.split(r"<br\s*/?>", str(value or ""), flags=re.I)]
    return "; ".join(p for p in parts if p) or None


def _flag(value: Any) -> bool | None:
    return None if value in (None, "") else bool(int(value)) if str(value).isdigit() else None


def parse_metadata(payload: dict) -> dict:
    """Identity fields of a submissions payload, as Company column values (issue #9)."""
    addresses = payload.get("addresses") if isinstance(payload.get("addresses"), dict) else {}
    tickers = [t for t in payload.get("tickers") or [] if _str_or_none(t)]
    exchanges = [e for e in payload.get("exchanges") or [] if _str_or_none(e)]
    ein = _str_or_none(payload.get("ein"))
    lei = _str_or_none(payload.get("lei"))
    return {
        "filer_category": _category(payload.get("category")),
        "sec_office": _str_or_none(payload.get("ownerOrg")),
        "ein": ein if ein and ein.isdigit() and len(ein) == 9 and ein != "000000000" else None,
        "lei": lei if lei and len(lei) == 20 else None,
        "phone": _str_or_none(payload.get("phone")),
        "website": _str_or_none(payload.get("website")),
        "investor_website": _str_or_none(payload.get("investorWebsite")),
        "business_address": _address(addresses.get("business")),
        "mailing_address": _address(addresses.get("mailing")),
        "tickers": json.dumps(tickers) if tickers else None,
        "exchanges": json.dumps(exchanges) if exchanges else None,
        "insider_filings_as_issuer": _flag(payload.get("insiderTransactionForIssuerExists")),
        "insider_filings_as_owner": _flag(payload.get("insiderTransactionForOwnerExists")),
    } | _withheld(payload)


def _withheld(payload: dict) -> dict:
    """A person's address, phone and other contact fields are never stored (PM, 11 Dec;
    app/services/personal.py)."""
    from app.services.personal import PERSONAL_FIELDS, individual_payload

    return dict.fromkeys(PERSONAL_FIELDS) if individual_payload(payload) else {}


def apply_metadata(company: Company, metadata: dict) -> None:
    for column, value in metadata.items():
        setattr(company, column, value)


def parse_former_names(value: Any) -> list[tuple[str, date | None, date | None]]:
    out: list[tuple[str, date | None, date | None]] = []
    for item in value if isinstance(value, list) else []:
        name = _str_or_none(item.get("name")) if isinstance(item, dict) else None
        if name and name.lower() not in {n.lower() for n, _, _ in out}:
            out.append((name, parse_iso_date(item.get("from")), parse_iso_date(item.get("to"))))
    return out


def record_ticker_change(db: Session, company: Company, new_ticker: str | None) -> None:
    """Keep the ticker a company leaves as a former ticker (K-04), so search still finds it.
    The SEC publishes only current tickers: this history starts when a change is first seen."""
    old = company.ticker
    if not old or not new_ticker or old.upper() == new_ticker.upper():
        return
    exists = db.scalar(select(CompanyAlias).where(
        CompanyAlias.cik == company.cik, CompanyAlias.alias == old,
        CompanyAlias.kind == "former_ticker"))  # fmt: skip
    if exists is None:
        db.add(CompanyAlias(cik=company.cik, alias=old, kind="former_ticker",
                            valid_to=datetime.now(UTC).date()))  # fmt: skip


def store_aliases(db: Session, cik: str, current_name: str, former_names) -> None:
    """Replace the company's former names; the current name is never its own alias."""
    db.execute(delete(CompanyAlias).where(CompanyAlias.cik == cik, CompanyAlias.kind == "former"))
    for name, start, end in former_names:
        if name.lower() != current_name.lower():
            db.add(CompanyAlias(cik=cik, alias=name, kind="former", valid_from=start, valid_to=end))


def parse_submissions(
    payload: dict, www_base: str = "https://www.sec.gov"
) -> tuple[CompanyRecord, list[FilingRecord]]:
    if not isinstance(payload, dict) or "cik" not in payload:
        raise IngestionError("submissions payload missing 'cik'")
    try:
        cik = normalize_cik(payload["cik"])
    except ValueError as exc:
        raise IngestionError("submissions payload has an invalid cik") from exc
    name = _str_or_none(payload.get("name"))
    if not name:
        raise IngestionError("submissions payload missing 'name'")

    tickers = payload.get("tickers") if isinstance(payload.get("tickers"), list) else []
    exchanges = payload.get("exchanges") if isinstance(payload.get("exchanges"), list) else []
    company = CompanyRecord(
        cik=cik,
        legal_name=name,
        ticker=_str_or_none(tickers[0]) if tickers else None,
        exchange=_str_or_none(exchanges[0]) if exchanges else None,
        sic_code=_str_or_none(payload.get("sic")),
        sic_description=_str_or_none(payload.get("sicDescription")),
        entity_type=_str_or_none(payload.get("entityType")),
        state_of_incorporation=_str_or_none(payload.get("stateOfIncorporation")),
        fiscal_year_end=_str_or_none(payload.get("fiscalYearEnd")),
        source_url=submissions_url(cik),
        former_names=parse_former_names(payload.get("formerNames")),
        metadata=parse_metadata(payload),
    )

    filings_block = payload.get("filings")
    recent = filings_block.get("recent") if isinstance(filings_block, dict) else None
    filings = parse_filings_block(cik, recent, www_base) if isinstance(recent, dict) else []
    return company, filings


def history_page_names(payload: dict) -> list[str]:
    """Names of the older-filings pages referenced by a submissions payload, in order."""
    filings_block = payload.get("filings") if isinstance(payload, dict) else None
    files = filings_block.get("files") if isinstance(filings_block, dict) else None
    if not isinstance(files, list):
        return []
    names = []
    for entry in files:
        name = entry.get("name") if isinstance(entry, dict) else None
        if isinstance(name, str) and name.endswith(".json") and "/" not in name:
            names.append(name)
    return names


def parse_filings_block(
    cik: str, block: dict, www_base: str = "https://www.sec.gov"
) -> list[FilingRecord]:
    """Parse a column-oriented SEC filings block (the `recent` block or a history page)."""
    filings: list[FilingRecord] = []
    accessions = block.get("accessionNumber") or []
    if not isinstance(accessions, list):
        return filings
    n = len(accessions)

    def col(name: str) -> list:
        values = block.get(name)
        if isinstance(values, list) and len(values) == n:
            return values
        return [None] * n

    forms = col("form")
    filing_dates = col("filingDate")
    report_dates = col("reportDate")
    accepted = col("acceptanceDateTime")
    primary_docs = col("primaryDocument")
    item_codes = col("items")

    seen: set[str] = set()
    for i in range(n):
        accn = _str_or_none(accessions[i])
        if not accn or accn in seen or not _valid_accession(accn):
            continue
        seen.add(accn)
        form = _str_or_none(forms[i])
        notes: list[str] = []
        if not form:
            form = "UNKNOWN"
            notes.append("form type missing in source")
        fdate = parse_iso_date(filing_dates[i])
        if fdate is None:
            notes.append("filing date missing or unparseable in source")
        accepted_at = parse_timestamp(accepted[i])
        if accepted_at is None:
            notes.append("precise acceptance timestamp not provided by source")
        quality = "ok" if not notes else "partial"
        filings.append(
            FilingRecord(
                cik=cik,
                accession_number=accn,
                form_type=form,
                filing_date=fdate,
                report_date=parse_iso_date(report_dates[i]),
                accepted_at=accepted_at,
                primary_document=_str_or_none(primary_docs[i]),
                source_url=filing_index_url(cik, accn, www_base),
                quality_status=quality,
                notes=notes,
                items=normalize_items(item_codes[i]),
            )
        )
    return filings


def _valid_accession(accn: str) -> bool:
    parts = accn.split("-")
    return (
        len(parts) == 3
        and len(parts[0]) == 10
        and len(parts[1]) == 2
        and len(parts[2]) == 6
        and all(p.isdigit() for p in parts)
    )


def parse_ticker_exchange(payload: dict) -> list[dict]:
    """Parse company_tickers_exchange.json -> list of {cik, name, ticker, exchange}."""
    if not isinstance(payload, dict):
        return []
    fields = payload.get("fields")
    data = payload.get("data")
    if not isinstance(fields, list) or not isinstance(data, list):
        return []
    idx = {name: i for i, name in enumerate(fields)}
    required = {"cik", "name", "ticker"}
    if not required.issubset(idx):
        return []
    out = []
    for row in data:
        if not isinstance(row, list) or len(row) < len(fields):
            continue
        try:
            cik = normalize_cik(row[idx["cik"]])
        except (ValueError, TypeError):
            continue
        name = _str_or_none(row[idx["name"]])
        if not name:
            continue
        out.append(
            {
                "cik": cik,
                "name": name,
                "ticker": _str_or_none(row[idx["ticker"]]),
                "exchange": _str_or_none(row[idx["exchange"]]) if "exchange" in idx else None,
            }
        )
    return out


# --- persistence ----------------------------------------------------------------------------


def start_run(db: Session, source: str) -> IngestionRun:
    run = IngestionRun(source=source, started_at=utcnow(), status="running")
    db.add(run)
    db.flush()
    return run


def finish_run(db: Session, run: IngestionRun, status: str, error_summary: str | None = None):
    run.finished_at = utcnow()
    run.status = status
    run.error_summary = error_summary[:2000] if error_summary else None
    db.flush()


def import_ticker_mapping(db: Session, payload: dict, now: datetime | None = None) -> dict:
    """Seed/refresh companies from the SEC ticker/exchange file (no filings/facts)."""
    now = now or utcnow()
    rows = parse_ticker_exchange(payload)
    inserted = updated = 0
    # Prefer the first ticker listed for a CIK; the file lists multiple classes per issuer.
    by_cik: dict[str, dict] = {}
    for r in rows:
        by_cik.setdefault(r["cik"], r)
    existing = (
        {c.cik: c for c in db.scalars(select(Company).where(Company.cik.in_(list(by_cik))))}
        if by_cik
        else {}
    )
    for cik, r in by_cik.items():
        c = existing.get(cik)
        if c is None:
            db.add(
                Company(
                    cik=cik,
                    legal_name=r["name"],
                    ticker=r["ticker"],
                    exchange=r["exchange"],
                    source_url=ticker_exchange_url(),
                    first_detected_at=now,
                    quality_status="partial",
                    created_at=now,
                    updated_at=now,
                )
            )
            inserted += 1
        else:
            changed = False
            if c.ticker != r["ticker"] and r["ticker"]:
                record_ticker_change(db, c, r["ticker"])
                c.ticker = r["ticker"]
                changed = True
            if c.exchange != r["exchange"] and r["exchange"]:
                c.exchange = r["exchange"]
                changed = True
            if changed:
                c.updated_at = now
                updated += 1
    db.flush()
    return {"rows": len(rows), "companies": len(by_cik), "inserted": inserted, "updated": updated}


def _statement_context(db: Session, cik: str) -> dict | None:
    """Mapping 1.5.0's inputs: the revenue lines each filing shows on its income statement, and
    whether the company is a bank or credit institution (SIC 6000-6199)."""
    from app.services import statement_tags
    from app.services.fact_normalizer import rules_1_5_0

    if not rules_1_5_0():
        return None
    sic = db.scalar(select(Company.sic_code).where(Company.cik == cik)) or ""
    return {"tags": statement_tags.for_company(db, cik), "bank": "6000" <= sic <= "6199",
            "revenue_tag": statement_tags.company_revenue_tag(db, cik)}  # fmt: skip


def upsert_company(db: Session, rec: CompanyRecord, now: datetime, source_updated_at=None):
    company = db.scalar(select(Company).where(Company.cik == rec.cik))
    if company is None:
        company = Company(
            cik=rec.cik,
            legal_name=rec.legal_name,
            first_detected_at=now,
            source_url=rec.source_url,
            created_at=now,
            updated_at=now,
            quality_status="partial",
        )
        db.add(company)
    company.legal_name = rec.legal_name
    store_aliases(db, rec.cik, rec.legal_name, rec.former_names)
    if rec.metadata:
        apply_metadata(company, rec.metadata)
    if rec.ticker:
        record_ticker_change(db, company, rec.ticker)
        company.ticker = rec.ticker
    if rec.exchange:
        company.exchange = rec.exchange
    company.sic_code = rec.sic_code
    company.sic_description = rec.sic_description
    company.entity_type = rec.entity_type
    company.state_of_incorporation = rec.state_of_incorporation  # the SEC field, as given;
    # the company's own cover tag is kept beside it (state_of_incorporation_cover, K-06)
    company.fiscal_year_end = rec.fiscal_year_end
    company.source_url = rec.source_url
    if source_updated_at is not None:
        company.source_updated_at = source_updated_at
    company.updated_at = now
    db.flush()
    return company


def upsert_filings(
    db: Session, records: list[FilingRecord], run_id: uuid.UUID, now: datetime
) -> tuple[int, int, list[FilingRow]]:
    """Insert new filings and refresh changed ones. Returns (inserted, updated, new_rows)."""
    if not records:
        return 0, 0, []
    cik = records[0].cik
    existing = {
        f.accession_number: f for f in db.scalars(select(FilingRow).where(FilingRow.cik == cik))
    }
    inserted = updated = 0
    new_rows: list[FilingRow] = []
    for rec in records:
        h = rec.payload_hash()
        row = existing.get(rec.accession_number)
        if row is None:
            row = FilingRow(
                cik=rec.cik,
                accession_number=rec.accession_number,
                form_type=rec.form_type,
                filing_date=rec.filing_date,
                report_date=rec.report_date,
                accepted_at=rec.accepted_at,
                source_published_at=None,
                primary_document=rec.primary_document,
                source_url=rec.source_url,
                source_payload_hash=h,
                first_detected_at=now,
                processed_at=now,
                ingestion_run_id=run_id,
                quality_status=rec.quality_status,
                items=rec.items,
                created_at=now,
            )
            db.add(row)
            existing[rec.accession_number] = row
            new_rows.append(row)
            inserted += 1
        elif row.source_payload_hash != h or row.items != rec.items:
            row.items = rec.items
            row.form_type = rec.form_type
            row.filing_date = rec.filing_date
            row.report_date = rec.report_date
            row.accepted_at = rec.accepted_at
            row.primary_document = rec.primary_document
            row.source_url = rec.source_url
            row.source_payload_hash = h
            row.processed_at = now
            row.ingestion_run_id = run_id
            row.quality_status = rec.quality_status
            updated += 1
    db.flush()
    return inserted, updated, new_rows


# statuses set after ingest from the filing's own figures (S-06); a re-ingest keeps them
# D-08: a fact soft-retracted as another registrant's figure stays retracted on a re-ingest
KEPT = (*eps_reconcile.STATUSES, MISATTRIBUTED)


def upsert_facts(
    db: Session, cik: str, facts: list[NormalizedFact], now: datetime, model=FinancialFact
) -> tuple[int, int]:
    """Insert new fact observations; never delete older ones. Returns (inserted, updated).
    model: FinancialFact, or DividendFact for Q-04's dividends (the same columns).

    D-08: a fact from a combined filing is credited to that filing's default entity
    (filing_entities), not to the company-facts file it came in: NextEra's 10-Qs come in Florida
    Power & Light's file but are NextEra's figures. A default entity we do not cover keeps
    them: they are not the file's company's either, so they are left out."""
    if not facts:
        return 0, 0
    owners = _filing_owners(db, cik, {nf.accession_number for nf in facts if nf.accession_number})
    if owners:
        mine = [nf for nf in facts if nf.accession_number not in owners]
        theirs: dict[str, list[NormalizedFact]] = {}
        for nf in facts:
            if nf.accession_number in owners:
                theirs.setdefault(owners[nf.accession_number], []).append(nf)
        covered = set(db.scalars(select(Company.cik).where(Company.cik.in_(list(theirs)))))
        inserted, updated = _upsert_facts(db, cik, mine, now, model)
        for owner, fs in theirs.items():
            if owner in covered:
                i, u = _upsert_facts(db, owner, fs, now, model)
                inserted, updated = inserted + i, updated + u
        return inserted, updated
    return _upsert_facts(db, cik, facts, now, model)


def _filing_owners(db: Session, cik: str, accessions: set[str]) -> dict[str, str]:
    """{accession: default entity} for the combined filings among the accessions whose default
    entity is another CIK (filing_entities, read from each filing's cover)."""
    if not accessions:
        return {}
    from app.db.models import FilingEntity

    rows = db.execute(select(FilingEntity.accession_number, FilingEntity.default_cik)
                      .where(FilingEntity.accession_number.in_(list(accessions)),
                             FilingEntity.default_cik.is_not(None),
                             FilingEntity.default_cik != cik)).all()  # fmt: skip
    return dict(rows)


def _upsert_facts(
    db: Session, cik: str, facts: list[NormalizedFact], now: datetime, model=FinancialFact
) -> tuple[int, int]:
    if not facts:
        return 0, 0
    q = select(model).where(model.cik == cik).execution_options(include_misattributed=True)
    existing = {f.observation_key: f for f in db.scalars(q)}
    inserted = updated = 0
    seen_keys: set[str] = set()
    for nf in facts:
        key = nf.observation_key
        if key in seen_keys:
            continue  # exact duplicate observation within the payload
        seen_keys.add(key)
        h = nf.source_payload_hash()
        row = existing.get(key)
        if row is None:
            db.add(
                model(
                    cik=cik,
                    metric=nf.metric,
                    value=nf.value,
                    unit=nf.unit,
                    currency=nf.currency,
                    period_start=nf.period_start,
                    period_end=nf.period_end,
                    period_type=nf.period_type,
                    period_class=nf.period_class,
                    fiscal_year=nf.fiscal_year,
                    fiscal_period=nf.fiscal_period,
                    form_type=nf.form_type,
                    filed_date=nf.filed_date,
                    accession_number=nf.accession_number,
                    source_tag=nf.source_tag,
                    source_taxonomy=nf.source_taxonomy,
                    source_url=nf.source_url,
                    mapping_version=nf.mapping_version,
                    quality_status=nf.quality_status,
                    derived=nf.derived,
                    derivation=json.dumps(nf.derivation) if nf.derivation else None,
                    observation_key=key,
                    source_payload_hash=h,
                    first_detected_at=now,
                    processed_at=now,
                    created_at=now,
                )
            )
            inserted += 1
        elif (
            row.source_payload_hash != h
            or (row.quality_status != nf.quality_status and row.quality_status not in KEPT)
            or row.mapping_version != nf.mapping_version
        ):
            row.value = nf.value
            row.fiscal_year = nf.fiscal_year
            row.fiscal_period = nf.fiscal_period
            row.form_type = nf.form_type
            row.filed_date = nf.filed_date
            if row.quality_status not in KEPT:  # S-06: set after ingest, from the filing itself
                row.quality_status = nf.quality_status
            row.mapping_version = nf.mapping_version
            row.period_class = nf.period_class
            row.source_payload_hash = h
            row.processed_at = now
            updated += 1
    db.flush()
    return inserted, updated


def _redact_error(exc: Exception) -> str:
    text = f"{type(exc).__name__}: {exc}"
    return text[:300]


def ingest_company(
    db: Session,
    client: SecClient,
    cik: str,
    run: IngestionRun | None = None,
    now: datetime | None = None,
    include_facts: bool = True,
    history_pages: int | None = None,
) -> IngestResult:
    """Full vertical ingestion for one company. Commits on success; records failures."""
    cik = normalize_cik(cik)
    now = now or utcnow()
    own_run = run is None
    if run is None:
        run = start_run(db, source="sec:company")
    result = IngestResult(cik=cik, run_id=run.id)
    before = client.metrics.snapshot()
    try:
        outcome = _ingest_company(
            db, client, cik, run, own_run, now, include_facts, history_pages, result
        )
    except (SecClientError, IngestionError):
        _account(db, run, client, before)
        raise
    except Exception as exc:
        # Unexpected failure mid-ingest: discard partial writes, then record a failed run.
        db.rollback()
        failed = IngestionRun(
            source=run.source,
            started_at=run.started_at,
            finished_at=utcnow(),
            status="failed",
            error_count=1,
            error_summary=_redact_error(exc),
        )
        account_sec_metrics(failed, client.metrics.delta(before))
        db.add(failed)
        db.commit()
        raise
    _account(db, run, client, before)
    _refresh_mart(db, cik)
    return outcome


def _refresh_mart(db: Session, cik: str) -> None:
    """Keep the company's quick-answer rows (issue #8) and profile (#3) in step with what was
    just ingested. A failure here never fails the ingestion; the nightly full build repairs it."""
    from app.services import documents, marts

    try:
        marts.build_company_marts(db, [cik])
        marts.build_financial_marts(db, [cik])
        documents.store_profiles(db, [cik])
    except Exception as exc:  # noqa: BLE001
        db.rollback()
        log_event(logger, logging.WARNING, "mart refresh failed", cik=cik, error=_redact_error(exc))


def _account(db: Session, run: IngestionRun, client: SecClient, before) -> None:
    try:
        run = db.merge(run)
        account_sec_metrics(run, client.metrics.delta(before))
        db.commit()
    except Exception:  # noqa: BLE001 - metrics must never mask the real outcome
        db.rollback()


def account_sec_metrics(run: IngestionRun, delta: dict[str, int]) -> None:
    run.sec_requests = (run.sec_requests or 0) + delta["requests"]
    run.sec_retries = (run.sec_retries or 0) + delta["retries"]
    run.sec_errors = (run.sec_errors or 0) + delta["errors"]
    run.sec_cached = (run.sec_cached or 0) + delta["cached"]
    run.sec_duration_ms = (run.sec_duration_ms or 0) + delta["duration_ms"]
    if delta.get("by_endpoint"):
        counts = json.loads(run.sec_by_endpoint) if run.sec_by_endpoint else {}
        for key, n in delta["by_endpoint"].items():
            counts[key] = counts.get(key, 0) + n
        run.sec_by_endpoint = json.dumps(dict(sorted(counts.items())))


def _ingest_company(
    db: Session,
    client: SecClient,
    cik: str,
    run: IngestionRun,
    own_run: bool,
    now: datetime,
    include_facts: bool,
    history_pages: int | None,
    result: IngestResult,
) -> IngestResult:
    www_base = client.settings.sec_base_www_url

    try:
        sub = client.fetch_submissions(cik)
    except SecNotFound:
        _record_fetch_failure(db, cik, "submissions not found at SEC", now)
        run.error_count += 1
        if own_run:
            finish_run(db, run, "failed", "submissions not found")
        db.commit()
        raise
    except (SecUnavailable, SecClientError) as exc:
        _record_fetch_failure(db, cik, _redact_error(exc), now)
        run.error_count += 1
        if own_run:
            finish_run(db, run, "failed", _redact_error(exc))
        db.commit()
        raise

    try:
        company_rec, filing_recs = parse_submissions(sub.data, www_base)
    except IngestionError as exc:
        _record_fetch_failure(db, cik, _redact_error(exc), now)
        run.error_count += 1
        if own_run:
            finish_run(db, run, "failed", _redact_error(exc))
        db.commit()
        raise

    company = upsert_company(db, company_rec, now, source_updated_at=sub.last_modified)
    run.companies_seen += 1

    pages = client.settings.sec_filings_history_pages if history_pages is None else history_pages
    for name in history_page_names(sub.data)[: max(0, pages)]:
        try:
            page = client.get_json(f"{client.settings.sec_base_data_url}/submissions/{name}")
        except (SecUnavailable, SecClientError) as exc:
            result.errors.append(f"history page {name}: {_redact_error(exc)}")
            run.error_count += 1
            continue
        result.history_pages_fetched += 1
        if isinstance(page.data, dict):
            for rec in parse_filings_block(cik, page.data, www_base):
                rec.from_history_page = True
                filing_recs.append(rec)
    # de-duplicate across recent + pages, first occurrence wins
    seen_accn: set[str] = set()
    deduped: list[FilingRecord] = []
    for rec in filing_recs:
        if rec.accession_number not in seen_accn:
            seen_accn.add(rec.accession_number)
            deduped.append(rec)
    filing_recs = deduped
    ins, upd, new_rows = upsert_filings(db, filing_recs, run.id, now)
    result.filings_seen = len(filing_recs)
    result.filings_inserted, result.filings_updated = ins, upd
    run.filings_seen += len(filing_recs)
    run.inserted_count += ins
    run.updated_count += upd

    # Notifications: one per active watch per newly detected filing (idempotent event ids).
    # Backfill never notifies (ADR 0004): not the company's first ingestion, not rows that came
    # from older-filings history pages, and not filings older than NOTIFY_MAX_FILING_AGE_DAYS.
    # The same rows, and only those, go to the event feed (ADR 0007).
    if any(r.form_type == "424B4" for r in new_rows):
        ipo_pipeline.tag_priced(db, [cik])  # sec.ipo_priced before anyone is notified
    first_ingestion = company.last_processed_at is None
    if not first_ingestion:
        history_accessions = {r.accession_number for r in filing_recs if r.from_history_page}
        max_age = timedelta(days=client.settings.notify_max_filing_age_days)
        for row in new_rows:
            if row.accession_number in history_accessions:
                continue
            if row.filing_date is not None and (now.date() - row.filing_date) > max_age:
                continue
            row.stream_status = "pending"
            created = notifications.create_deliveries_for_filing(db, row, now)
            result.notifications_created += created
    result.new_filing_ids = [r.id for r in new_rows]

    if include_facts:
        try:
            facts_resp = client.fetch_company_facts(cik)
            facts = normalize_company_facts(facts_resp.data, cik, www_base,
                                            _statement_context(db, cik))  # fmt: skip
            # D-08: whose figures a combined filing's facts are, read from its cover
            from app.services import filing_entities

            filing_entities.resolve(
                db, client, cik, [nf.accession_number for nf in facts if nf.accession_number]
            )
            fi, fu = upsert_facts(db, cik, facts, now)
            eps_reconcile.apply(db, [cik])  # S-06: EPS that does not add up, flagged as filed
            implausible.apply(db, [cik])  # F-001: share counts 1,000 times below the cover
            filing_conflicts.apply(db, [cik])  # M-01: IFRS beside US GAAP in one filing
            # Q-04: dividends per share from the same payload, in the same transaction
            dps = normalize_company_facts(facts_resp.data, cik, www_base,
                                          concepts=DIVIDEND_CONCEPTS)  # fmt: skip
            upsert_facts(db, cik, dps, now, model=DividendFact)
            result.facts_seen = len(facts)
            result.facts_inserted, result.facts_updated = fi, fu
            run.facts_seen += len(facts)
            run.inserted_count += fi
            run.updated_count += fu
        except SecNotFound:
            result.facts_available = False
            result.errors.append("company facts not available at SEC for this CIK")
        except (SecUnavailable, SecClientError) as exc:
            result.facts_available = False
            result.errors.append(_redact_error(exc))
            run.error_count += 1

    company.last_successful_fetch_at = now
    company.last_processed_at = utcnow()
    company.last_fetch_error = None
    company.last_fetch_error_at = None
    company.quality_status = "ok" if result.facts_available and not result.errors else "partial"
    if own_run:
        finish_run(
            db,
            run,
            "succeeded" if not result.errors else "partial",
            "; ".join(result.errors) or None,
        )
    db.commit()
    events.publish_pending(db)
    log_event(
        logger,
        logging.INFO,
        "company ingested",
        cik=cik,
        filings_inserted=ins,
        filings_updated=upd,
        facts_inserted=result.facts_inserted,
        notifications=result.notifications_created,
    )
    return result


def _record_fetch_failure(db: Session, cik: str, message: str, now: datetime) -> None:
    company = db.scalar(select(Company).where(Company.cik == cik))
    if company is not None:
        company.last_fetch_error = message
        company.last_fetch_error_at = now
        company.updated_at = now
        db.flush()
