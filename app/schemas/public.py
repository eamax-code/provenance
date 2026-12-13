from __future__ import annotations

from decimal import Decimal

from pydantic import BaseModel, Field, field_serializer

from app.schemas.companies import CompanyOut, FactOut, FilingOut, FreshnessOut


class PublicPlan(BaseModel):
    name: str
    label: str
    featured: bool
    price_usd_per_month: int | None = Field(description="Monthly price in USD; null = contact")
    annual_price_usd_per_month: int | None = Field(
        description="Effective monthly price when billed yearly"
    )
    price_display: str = Field(description='List price as shown, e.g. "$159" or "From $3,000"')
    launch_price_usd_per_month: int | None = Field(
        None,
        description="Launch price a month for a customer's first launch_months months "
        "(sign-ups in the launch window, monthly billing; not with yearly); null = none",
    )
    launch_discount_pct: int | None = Field(
        None, description="The launch price's saving on the list price, % rounded down"
    )
    launch_saving_usd: int | None = Field(
        None, description="What the launch price saves over its launch_months months"
    )
    yearly_total_usd: int | None = Field(
        None, description="What a year costs billed yearly (annual_price_usd_per_month x 12)"
    )
    yearly_saving_usd: int | None = Field(
        None, description="What yearly billing saves over twelve months at the list price"
    )
    yearly_saving_pct: int | None = Field(
        None, description="That saving as a % of twelve months at the list price, rounded down"
    )
    audience: str
    use: str = Field(description="What the plan may be used for")
    commercial_use: bool = Field(description="Data may be shown to your own users")
    keys: int = Field(description="Active API keys per account")
    rate_limit_per_minute: int
    monthly_request_quota: int
    max_watches: int
    max_active_watches: int
    max_event_streams: int
    max_export_rows: int
    chat_questions_per_day: int | None = Field(
        description="Chat questions a day; null while chat is off on this deployment"
    )
    max_watchlists: int = Field(description="Saved watchlists per key (X-07)")
    max_watchlist_companies: int = Field(description="Companies per watchlist")
    max_watchlist_columns: int = Field(description="Columns per watchlist")
    forecasts: bool | None = Field(description="Forecasts in chat; null while chat is off")
    support: str
    type_watches: bool = Field(
        False, description="Watches on event types across companies (T-01) are included"
    )
    features: list[str]
    feature_requires: list[str | None] = Field(
        default_factory=list,
        description='One per feature line: "chat" when the line holds only while chat is on, '
        "else null (lines needing chat are left out while it is off)",
    )


class PublicPlans(BaseModel):
    data: list[PublicPlan]
    max_export_rows: int
    pricing_status: str = Field("launch", description="launch: list prices with a launch price")
    launch_months: int = Field(description="Months a launch customer pays the launch price")
    launch_signup_window_months: int = Field(
        description="Months after launch_starts in which a sign-up gets the launch price"
    )
    launch_starts: str | None = Field(
        description="The launch date (YYYY-MM-DD); null until go-live"
    )
    launch_signup_ends: str | None = Field(
        None,
        description="The last day (YYYY-MM-DD) a sign-up gets the launch price; null until go-live",
    )
    disclaimer: str
    generated_at: str


class LatestFilingCard(BaseModel):
    form_type: str
    form_label: str | None = Field(None, description='Plain name, e.g. "Insider trade report '
                                   '(Form 4)" (the overview\'s own helper)')  # fmt: skip
    filing_date: str | None
    accession_number: str
    source_url: str


class LatestRevenueCard(BaseModel):
    value: Decimal | None
    unit: str
    currency: str | None
    period_start: str | None
    period_end: str
    fiscal_year: int | None
    form_type: str | None
    filed_date: str | None
    accession_number: str | None
    source_tag: str
    source_url: str
    quality_status: str

    @field_serializer("value")
    def _value(self, value: Decimal | None):
        if value is None:
            return None
        n = value.normalize()
        return int(n) if n == n.to_integral_value() else float(n)


class FiscalYearFigure(BaseModel):
    """A filed fiscal-year figure with its period and filing (the statements' fiscal years)."""

    fiscal_year: str = Field(description='The company\'s own fiscal year label, e.g. "FY2025"')
    period_end: str
    value: float
    unit: str | None
    form: str | None
    filed_date: str | None
    accession_number: str | None
    source_url: str | None


class MarginFigure(FiscalYearFigure):
    formula: str
    inputs: list[str] = Field(description="Accession numbers of the inputs")


class ShowcaseCompany(BaseModel):
    cik: str
    legal_name: str
    ticker: str | None
    exchange: str | None
    sic_description: str | None
    last_processed_at: str | None
    filings_count: int
    facts_count: int
    latest_filing: LatestFilingCard | None
    latest_annual_revenue: LatestRevenueCard | None
    revenue_prior_year: FiscalYearFigure | None = Field(
        None, description="Revenue for the fiscal year before the latest, when it is the year "
        "just before (330-400 days earlier)")  # fmt: skip
    revenue_yoy_pct: float | None = Field(
        None, description="Latest fiscal year's revenue against revenue_prior_year, %"
    )
    operating_margin: MarginFigure | None = Field(
        None,
        description="Operating income / revenue for the latest fiscal year of revenue_history; "
        "null when that year does not report both",
    )
    revenue_history: list[FiscalYearFigure] = Field(
        default_factory=list, description="Up to five fiscal years of revenue, oldest first"
    )


class ShowcaseList(BaseModel):
    data: list[ShowcaseCompany]
    meta: dict
    generated_at: str
    disclaimer: str


class PublicMetricSeries(BaseModel):
    metric: str
    label: str
    status: str = Field(description="ok | ambiguous_mapping | unavailable")
    note: str
    facts: list[FactOut]


class PublicCompanyBundle(BaseModel):
    company: CompanyOut
    filings: list[FilingOut]
    metrics: list[PublicMetricSeries]
    cover: dict | None = Field(
        default=None,
        description="Cover page: shares_outstanding and public_float (value, unit, as_of_date, "
        "form_type, filed_date, accession_number, source_url, or null), filer_category, "
        "fiscal_year_end (MMDD)",
    )
    freshness: FreshnessOut
    mapping_version: str
    notes: list[str]
    generated_at: str


class StubSic(BaseModel):
    code: str
    label: str | None


class StubFormerName(BaseModel):
    name: str
    from_: str | None = Field(alias="from", description="First used, when the SEC gives it")
    to: str | None = Field(description="Last used, when the SEC gives it")

    model_config = {"populate_by_name": True, "serialize_by_alias": True}


class StubFiling(BaseModel):
    form: str
    form_label: str = Field(description='Plain name, e.g. "Annual report (10-K)"')
    filed_date: str | None
    accession_number: str
    source_url: str = Field(description="The filing's sec.gov/Archives index")


class StubResolved(BaseModel):
    input: str
    cik: str
    name: str | None
    matched_by: str


class CompanyStub(BaseModel):
    """P1-9 (docs/contracts/company-stub.md): any company's identity and latest filings,
    keyless. No figures."""

    cik: str
    name: str = Field(description="Display name")
    legal_name: str = Field(description="The SEC's conformed name")
    tickers: list[str]
    exchanges: list[str]
    sic: StubSic | None
    state_of_incorporation: str | None
    fiscal_year_end: str | None = Field(description='MMDD, e.g. "0927"')
    former_names: list[StubFormerName]
    filings: list[StubFiling] = Field(description="The latest 10, newest first")
    showcase: bool = Field(description="true: the company has a full public page")
    notes: list[str]
    # left out when empty, so the identifier middleware adds it for a ticker, ISIN or LEI (it
    # never overwrites a key the body already has)
    resolved: StubResolved | None = Field(
        None,
        exclude_if=lambda v: v is None,
        description="Added when the path held a ticker, ISIN or LEI (AV-1)",
    )
