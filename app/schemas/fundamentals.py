"""DX-4 phase 1: the documented 200 responses of /earnings, /shares, /splits and
overview?view=compact (docs/contracts/earnings.md, shares.md, splits.md, overview-compact.md).

These models document the responses in the OpenAPI document and give CSV its columns; they are
declared as `responses={200: {"model": ...}}`, not as response_model, so a key is never dropped
at run time. tests/integration/test_response_models.py validates real responses against them;
the models forbid keys they do not declare, so an undocumented key fails there.
"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class NoteDetail(BaseModel):
    text: str
    audience: Literal["reader", "developer"]


class Resolved(BaseModel):
    """Added by the identifier middleware when {cik} was a ticker, ISIN or LEI (AV-1)."""

    model_config = ConfigDict(extra="forbid")

    input: str
    cik: str
    name: str | None
    matched_by: str


class _Documented(BaseModel):
    """A documented response: the conformance test fails on a key not declared here."""

    model_config = ConfigDict(extra="forbid")


# ---- /v1/companies/{cik}/earnings (AV-5) --------------------------------------------------


class EarningsRelease(_Documented):
    form: str = Field(description="8-K or 8-K/A")
    items: list[str] = Field(description='The 8-K items, e.g. ["2.02", "9.01"]')
    filed_date: str | None
    accepted_at: str | None = Field(description="EDGAR acceptance time, UTC")
    time_of_day: Literal["pre-market", "during-market", "post-market"] | None
    time_basis: str
    matched: bool = Field(description="true: a line in the release states the period's figure")
    accession_number: str
    source_url: str


class ReleaseEps(_Documented):
    value: float
    unit: str
    first_reported: bool
    stated_as: str | None
    evidence: str | None = Field(description="The release line the figure was read from")
    release_url: str | None


class FiledEps(_Documented):
    value: float
    unit: str
    form: str | None
    filed_date: str | None
    accession_number: str | None
    source_url: str | None
    restated_later: bool


class EarningsRevenue(_Documented):
    value: float
    unit: str
    first_reported: bool
    form: str | None
    accession_number: str | None
    source_url: str | None


class EarningsPeriod(_Documented):
    period_label: str
    period_start: str | None
    period_end: str
    calendar_period: str | None
    release: EarningsRelease | None
    eps_diluted: ReleaseEps | None = Field(description="The release's own figure, when matched")
    eps_diluted_filed: FiledEps = Field(description="The 10-Q or 10-K figure")
    revenue: EarningsRevenue | None
    derived: bool


class EarningsLabels(_Documented):
    disclaimer: str


class EarningsResponse(_Documented):
    cik: str
    period: Literal["quarterly", "annual"]
    as_of: str | None
    currency: str | None
    data: list[EarningsPeriod]
    labels: EarningsLabels
    notes: list[str]
    notes_detail: list[NoteDetail]
    resolved: Resolved | None = None


# ---- /v1/companies/{cik}/shares (AV-6) ----------------------------------------------------


class PossibleSplit(_Documented):
    after: str
    by: str


class SharesRow(_Documented):
    date: str = Field(description="Cover date (cover) or period end (weighted)")
    kind: Literal["cover", "weighted"]
    shares: float | None = Field(None, description="cover: the cover count")
    period_label: str | None = None
    period_start: str | None = None
    basic: float | None = Field(None, description="weighted: basic, as first filed")
    diluted: float | None = Field(None, description="weighted: diluted, as first filed")
    restated_later: bool | None = None
    form: str | None
    filed_date: str | None
    accession_number: str | None
    source_url: str | None
    diluted_accession_number: str | None = None
    diluted_source_url: str | None = None
    split_basis: Literal["current", "pre_split", "unknown"]
    splits_since: list[str] | None = None
    factor_to_current: float | None = None
    possible_split: PossibleSplit | None = None


class CoverClass(_Documented):
    class_: str = Field(alias="class")
    member: str
    shares: float


class CheckedAgainst(_Documented):
    weighted_basic: float
    period_end: str
    accession_number: str | None


class CoverClasses(_Documented):
    form: str
    filed_date: str
    accession_number: str
    source_url: str
    scale: Literal["units", "thousands", "millions"] | None = None
    checked_against: CheckedAgainst | None = None
    classes: list[CoverClass] | None
    reason: str | None = None


class SplitRef(_Documented):
    ratio: str
    effective_date: str


class SharesResponse(_Documented):
    cik: str
    period: Literal["quarterly", "annual"]
    as_of: str | None
    share_basis: str
    latest_cover_classes: CoverClasses | None
    data: list[SharesRow]
    splits: list[SplitRef]
    notes: list[str]
    notes_detail: list[NoteDetail]
    resolved: Resolved | None = None


# ---- /v1/companies/{cik}/splits (AV-7) ----------------------------------------------------


class SplitDisclosure(_Documented):
    form: str
    filed_date: str
    accession_number: str
    evidence: str = Field(description="The words quoted from the filing")
    source_url: str


class SplitAnnounced(_Documented):
    form: str
    filed_date: str
    accession_number: str
    evidence: str = Field(description="The words quoted from the 8-K")
    source_url: str


class SplitXbrl(_Documented):
    ratio_value: float = Field(description="As tagged: 10 for 10:1, 0.125 for 1:8")
    agrees: Literal["direct", "inverted"] = Field(
        description="direct: the factor (new per old); inverted: old per new"
    )
    accession_number: str
    filed_date: str | None
    source_url: str


class Split(_Documented):
    ratio: str = Field(description="new:old shares, e.g. 10:1 or 1:7")
    numerator: int
    denominator: int
    kind: Literal["forward", "reverse"]
    effective_date: str | None = Field(description="YYYY-MM-DD or YYYY-MM, as the filing gives it")
    effective_precision: Literal["day", "month"] | None
    disclosed: SplitDisclosure
    announced: SplitAnnounced | None = Field(None, description="The 8-K that first announced it")
    xbrl: SplitXbrl | None = Field(None, description="The company's own tagged ratio")
    derived: bool


class SplitsResponse(_Documented):
    cik: str
    as_of: str | None
    data: list[Split]
    notes: list[str]
    notes_detail: list[NoteDetail]
    resolved: Resolved | None = None


# ---- /v1/companies/{cik}/overview?view=compact (AV-8) -------------------------------------


class KeyStatRow(_Documented):
    field: str
    label: str
    basis: Literal["FY", "TTM", "cover"]
    value: float
    unit: str | None = None
    period_label: str | None = None
    period_end: str | None = None
    yoy_pct: float | None = None
    stale: bool
    derived: bool
    formula: str | None = None
    inputs: list[str | None] | None = Field(None, description="Accession numbers of the inputs")
    form: str | None = None
    filed_date: str | None = None
    accession_number: str | None = None
    source_url: str | None = None


class FiscalYearRef(_Documented):
    label: str | None
    period_end: str | None


class CompactOverviewResponse(BaseModel):
    """overview?view=compact. Besides the keys below, each field returned is also a top-level key
    with its row's value (e.g. "revenue": 391035000000.0): the flat values."""

    model_config = ConfigDict(extra="allow")

    cik: str
    ticker: str | None
    name: str | None
    view: Literal["compact"]
    as_of: str | None
    reporting_currency: str | None
    fiscal_year_end: str | None
    latest_fiscal_year: FiscalYearRef
    rows: list[KeyStatRow]
    not_provided: list[str]
    not_provided_reason: str
    notes: list[str]
    notes_detail: list[NoteDetail]
    resolved: Resolved | None = None


# ---- /v1/calendar/market (AV-9, UX P2-3) --------------------------------------------------


class CalendarCompany(_Documented):
    cik: str
    name: str | None
    ticker: str | None


class CalendarSource(_Documented):
    accession_number: str | None
    form: str | None
    filed_date: str | None
    source_url: str | None


class MarketCalendarItem(_Documented):
    date: str
    kind: Literal["earnings", "filing_deadline", "late_notice", "ipo", "split"]
    title: str
    derived: bool
    expected: bool | None = Field(None, description="earnings: true for an expected date")
    time_of_day: Literal["pre-market", "during-market", "post-market"] | None = None
    basis: str | None = Field(None, description="The rule behind a derived date")
    company: CalendarCompany | None = None
    source: CalendarSource | None = None
    form: str | None = Field(None, description="filing_deadline: 10-K, 10-Q or 20-F")
    filer_status: str | None = Field(None, description="filing_deadline: large accelerated, …")
    companies: int | None = Field(None, description="filing_deadline: companies due that day")
    met: int | None = Field(None, description="filing_deadline: how many have filed")
    period_end: str | None = None
    upcoming: bool | None = None
    ratio: str | None = Field(None, description="split: new:old")


class MarketCalendarMeta(_Documented):
    limit: int
    offset: int
    has_more: bool
    total: int


class MarketCalendarResponse(_Documented):
    from_: str = Field(alias="from")
    to: str
    kinds: list[str]
    counts: dict[str, int] = Field(description="Items per kind in the whole range")
    data: list[MarketCalendarItem]
    meta: MarketCalendarMeta
    notes: list[str]
    notes_detail: list[NoteDetail]


# ---- /v1/companies/search?view=compact (AV-10) -------------------------------------------


class SearchHitCompact(_Documented):
    id: str = Field(description='"cik:0000320193", or "isin:GB00BLGZ9862" for a listing')
    name: str
    type: Literal["operating", "fund", "spac", "other", "equity"]
    region: str | None = Field(None, description="us, europe or uk")
    ticker: str | None = None
    exchange: str | None = None
    symbol: str | None = None
    mic: str | None = Field(None, description="A listing's home venue")
    isin: str | None = None
    lei: str | None = None
    cik: str | None = None
    match_type: str
    match_score: float = Field(description="0-1: CIK, ISIN, LEI, ticker, exact, prefix, …")
    matched_name: str | None = Field(None, description="The former name that matched")
    has_financials: bool
    source: str | None = Field(None, description="ESMA FIRDS or FCA FIRDS, for a listing")
    listings: list[str] | None = Field(None, description="Venues (MICs) the shares list on")


class SearchCompactMeta(_Documented):
    limit: int
    has_more: bool


class CompactSearchResponse(_Documented):
    query: str
    scope: Literal["us", "intl", "all"]
    data: list[SearchHitCompact]
    meta: SearchCompactMeta
    notes: list[str]
    notes_detail: list[NoteDetail]


def _search_200():
    from typing import Union

    from app.schemas.companies import CompanyList

    return Union[CompanyList, CompactSearchResponse]  # noqa: UP007


SEARCH_200 = _search_200()  # the full view (CompanyList) or the compact one (AV-10)


class PublicSearchHit(_Documented):
    id: str = Field(description='"cik:0000320193", or "isin:GB00BLGZ9862" for a listing')
    name: str
    type: Literal["operating", "fund", "spac", "other", "equity"]
    region: str | None = Field(None, description="us, europe or uk")
    ticker: str | None = None
    exchange: str | None = None
    symbol: str | None = None
    mic: str | None = Field(None, description="A listing's home venue")
    isin: str | None = None
    lei: str | None = None
    cik: str | None = None
    match_type: str
    match_score: float = Field(description="0-1: CIK, ISIN, LEI, ticker, exact, prefix, …")
    matched_name: str | None = Field(None, description="The former name that matched")
    source: str | None = Field(None, description="ESMA FIRDS or FCA FIRDS, for a listing")
    listings: list[str] | None = Field(None, description="Venues (MICs) the shares list on")
    is_public_page: bool | None = Field(None, description="US hits: the company has a public page")


class PublicCompactSearchResponse(_Documented):
    query: str
    scope: Literal["us", "intl", "all"]
    data: list[PublicSearchHit]
    meta: SearchCompactMeta
    notes: list[str]
    notes_detail: list[NoteDetail]
