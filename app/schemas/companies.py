from __future__ import annotations

import json
from datetime import date, datetime
from decimal import Decimal

from pydantic import BaseModel, Field, computed_field, field_serializer, field_validator

from app.schemas.common import ORMModel, PageMeta
from app.services.sec_client import company_filings_url


class CompanyOut(ORMModel):
    cik: str = Field(description="10-digit zero-padded SEC Central Index Key")
    legal_name: str
    display_name: str | None = Field(
        default=None, description="The name to show: the overview's rule (cover name, cased)"
    )
    ticker: str | None
    exchange: str | None
    sic_code: str | None = None
    sic_description: str | None = None
    entity_type: str | None = None
    state_of_incorporation: str | None = None
    fiscal_year_end: str | None = Field(default=None, description="MMDD as reported by SEC")
    filer_category: str | None = Field(
        default=None, description="SEC filer status, e.g. Large accelerated filer"
    )
    sec_office: str | None = Field(default=None, description="SEC review office (ownerOrg)")
    ein: str | None = Field(default=None, description="Employer Identification Number")
    lei: str | None = Field(default=None, description="Legal Entity Identifier, when filed")
    # an individual filer's contact fields are never stored or served (PM, 11 Dec;
    # app/services/personal.py): null for a person
    phone: str | None = Field(default=None, description="Null for an individual filer (a person)")
    website: str | None = Field(default=None, description="Null for an individual filer")
    investor_website: str | None = Field(
        default=None, description="Null for an individual filer"
    )
    business_address: dict | None = Field(
        default=None, description="Null for an individual filer: a person's address is never served"
    )
    mailing_address: dict | None = Field(
        default=None, description="Null for an individual filer: a person's address is never served"
    )
    tickers: list[str] = Field(default_factory=list, description="Every ticker the SEC lists")
    exchanges: list[str] = Field(default_factory=list)
    insider_filings_as_issuer: bool | None = Field(
        default=None, description="Insiders file Forms 3, 4 or 5 about this company"
    )
    insider_filings_as_owner: bool | None = None
    last_processed_at: datetime | None
    quality_status: str
    ingestion_status: str = Field(
        default="complete", description="complete | pending | processing | failed"
    )
    match_type: str | None = Field(
        default=None,
        description="Search only: cik | ticker | name_exact (the name, ignoring words such as Inc. "
        "and Corp.) | name_prefix | name_contains | "
        "former_name (a name the company used before; see matched_name) | name_fuzzy (a "
        "spelling one or two letters off; offered only when nothing else matches)",
    )
    matched_name: str | None = Field(
        default=None, description="Search only: the former name that matched, for former_name"
    )

    @field_validator("business_address", "mailing_address", mode="before")
    @classmethod
    def _address(cls, value):
        return json.loads(value) if isinstance(value, str) else value

    @field_validator("tickers", "exchanges", mode="before")
    @classmethod
    def _list(cls, value):
        if value is None:
            return []
        return json.loads(value) if isinstance(value, str) else value

    @computed_field(description="The company's filing list on SEC EDGAR")
    @property
    def filings_url(self) -> str:
        return company_filings_url(self.cik)


class CompanyList(BaseModel):
    data: list[CompanyOut]
    meta: PageMeta


class LegalNameAsFiled(BaseModel):
    name: str = Field(description="Exactly as written on the cover (dei:EntityRegistrantName)")
    source: str
    accession_number: str | None = None
    source_url: str | None = None


class CompanyProfile(CompanyOut):
    legal_name_as_filed: LegalNameAsFiled | None = Field(
        None, description="The legal name as the company wrote it on its latest report's cover"
    )
    filings_count: int = 0
    facts_count: int = 0
    last_fetch_error: str | None = None
    last_fetch_error_at: datetime | None = None


class FilingOut(ORMModel):
    cik: str
    accession_number: str
    form_type: str
    filing_date: date | None
    report_date: date | None = None
    accepted_at: datetime | None = Field(
        description="SEC EDGAR acceptance timestamp when provided by the source; otherwise null"
    )
    source_published_at: datetime | None = Field(
        description="Always null for now: the SEC source does not expose a dissemination timestamp"
    )
    primary_document: str | None = None
    items: list[str] = Field(
        default_factory=list,
        description="8-K item codes listed on the filing, e.g. 5.02 (officer changes)",
    )
    source_url: str = Field(description="The filing's index page on SEC EDGAR")
    processed_at: datetime | None
    quality_status: str

    @field_validator("items", mode="before")
    @classmethod
    def _split_items(cls, value):
        if value is None:
            return []
        if isinstance(value, str):
            return [i for i in value.split(",") if i]
        return value


class FilingList(BaseModel):
    data: list[FilingOut]
    meta: PageMeta


class FirstReportedOut(BaseModel):
    filing_date: date = Field(description="Filing date of the 8-K item 2.02 earnings release")
    form_type: str
    accession_number: str
    source_url: str = Field(description="The release (exhibit 99.1) on sec.gov")
    stated_as: str = Field(description="dollars, thousands, millions, billions or per share")
    evidence: str = Field(description="The release line that states the value")


class FactOut(ORMModel):
    cik: str
    metric: str
    value: Decimal | None
    unit: str
    currency: str | None
    period_start: date | None
    period_end: date
    period_type: str
    period_class: str = Field(
        description="annual | quarterly | ytd | other (derived from duration)"
    )
    fiscal_year: int | None = Field(
        description="SEC fy label of the filing that reported the value. A 10-K repeats last "
        "year's figure as a comparative under its own fy, so use period_fiscal_year for the "
        "year the period belongs to"
    )
    fiscal_period: str | None = Field(description="SEC fp label of the filing; not a duration")
    period_fiscal_year: int | None = Field(
        default=None,
        description="The fiscal year the period itself belongs to, from period_end and the "
        "company's fiscal year end",
    )
    calendar_period: str | None = Field(
        default=None,
        description='The calendar period, as the SEC frames it: "CY2024", "CY2024Q4", or '
        '"CY2024Q3I" for a balance at a date; compare companies with different fiscal years by it',
    )
    period_label: str | None = Field(
        default=None, description='The period as "FY2025" or "Q1 FY2026"; null for other periods'
    )
    form_type: str | None
    filed_date: date | None
    accession_number: str | None
    source_tag: str
    source_taxonomy: str
    source_url: str
    mapping_version: str
    quality_status: str
    derived: bool
    derivation: dict | None = None
    revision_count: int = Field(
        default=1, description="Number of stored observations for the same metric/unit/period"
    )
    is_latest_revision: bool = True
    first_reported: FirstReportedOut | None = Field(
        default=None,
        description="The earnings release that stated this value before the 10-Q or 10-K",
    )
    processed_at: datetime

    @field_serializer("value")
    def _serialize_value(self, value: Decimal | None):
        """Emit JSON numbers: an exact integer when integral, otherwise a float."""
        if value is None:
            return None
        normalized = value.normalize()
        if normalized == normalized.to_integral_value():
            return int(normalized)
        return float(normalized)


class FactList(BaseModel):
    data: list[FactOut]
    meta: PageMeta
    mapping_version: str
    as_of: date | None = Field(
        None, description="Point-in-time date the response was restricted to, if any"
    )
    notes: list[str] = []


class LatestFilingFreshness(BaseModel):
    accession_number: str
    form_type: str
    filing_date: date | None
    accepted_at: datetime | None
    source_published_at: datetime | None
    processed_at: datetime | None
    publication_to_detection_seconds: float | None
    acceptance_to_detection_seconds: float | None
    source_date_age_seconds: int | None
    processing_seconds: float | None
    quality_status: str


class IngestionFreshness(BaseModel):
    last_run_started_at: datetime | None
    last_run_finished_at: datetime | None
    last_run_status: str | None
    last_run_error_count: int | None
    poll_interval_seconds: int
    stale_after_seconds: int


class FreshnessOut(BaseModel):
    cik: str
    last_successful_fetch_at: datetime | None
    last_successful_fetch_age_seconds: int | None
    last_fetch_error_at: datetime | None
    last_fetch_error: str | None
    latest_filing: LatestFilingFreshness | None
    ingestion: IngestionFreshness
    status: str
    notes: list[str]
