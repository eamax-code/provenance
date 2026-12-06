"""DX-4 phase 2: the documented 200 responses of the overview, dividends, segments, valuation
inputs and the Q-series routes (calendar, changes, activists, comment letters, private raises,
insider plans, fails-to-deliver, fund holders, filing sections, the insider screener and 13F
managers).

Drafted from real responses (the local data and every response the test suite makes), then
reviewed: a field seen only as null is typed from the code. Declared as responses={200:
{"model": ...}} like phase 1 (app/schemas/fundamentals.py), so nothing is dropped at run time;
the models forbid undeclared keys and tests/integration/test_response_models.py validates real
responses against them. Contracts: docs/contracts/.
"""

from __future__ import annotations

from typing import Any, Union

from pydantic import Field

from app.schemas.fundamentals import (
    CompactOverviewResponse,
    NoteDetail,
    Resolved,
    _Documented,
)


class OverviewListing(_Documented):
    isin: str | None
    mic: str | None
    status: str | None
    first_trade_date: str | None
    currency: str | None


class OverviewResponseCompanyBusinessAddress(_Documented):
    street1: str | None
    street2: str | None
    city: str | None
    stateorcountry_: str | None = Field(..., alias="stateOrCountry")
    zipcode_: str | None = Field(..., alias="zipCode")
    country: str | None


class OverviewResponseCompanyLastPeriodicReport(_Documented):
    form: str | None
    filed_date: str | None


class OverviewResponseCompanyLegalNameAsFiled(_Documented):
    name: str | None
    source: str | None
    accession_number: str | None
    source_url: str | None


class OverviewResponseCompanyIncorporation(_Documented):
    code: str | None
    source: str | None
    accession_number: str | None
    source_url: str | None
    sec_submissions_code: str | None


class OverviewResponseCompanyFormerName(_Documented):
    name: str | None
    from_: str | None = Field(..., alias="from")
    to: str | None


class OverviewResponseCompanyPredecessorEvidence(_Documented):
    form_type: str | None
    accession_number: str | None
    source_url: str | None


class OverviewResponseCompanyPredecessor(_Documented):
    cik: str | None
    name: str | None
    display_name: str | None
    effective_date: str | None
    evidence: OverviewResponseCompanyPredecessorEvidence
    match_method: str | None
    confidence: str | None
    quote: str | None
    quote_url: str | None


class OverviewResponseCompanySuccessor(_Documented):
    cik: str | None
    name: str | None
    display_name: str | None
    effective_date: str | None
    evidence: OverviewResponseCompanyPredecessorEvidence
    match_method: str | None
    confidence: str | None
    quote: str | None
    quote_url: str | None


class OverviewResponseCompanySucceededBy(_Documented):
    cik: str | None
    name: str | None
    name_as_filed: str | None
    display_name: str | None
    kind: str | None
    label: str | None
    quote: str | None
    filed_date: str | None
    form: str | None
    document_url: str | None
    basis: str | None


class OverviewResponseCompanyFormerTicker(_Documented):
    ticker: str | None
    to: str | None


class OverviewResponseCompany(_Documented):
    cik: str | None
    legal_name: str | None
    display_name: str | None
    ticker: str | None
    exchange: str | None
    sic_code: str | None
    sic_description: str | None
    entity_type: str | None
    state_of_incorporation: str | None
    fiscal_year_end: str | None
    filer_category: str | None
    sec_office: str | None
    ein: str | None
    lei: str | None
    phone: str | None
    website: str | None
    investor_website: str | None
    business_address: OverviewResponseCompanyBusinessAddress | None
    mailing_address: OverviewResponseCompanyBusinessAddress | None
    tickers: list[str]
    exchanges: list[str]
    insider_filings_as_issuer: bool | None
    insider_filings_as_owner: bool | None
    last_processed_at: str | None
    filings_url: str | None
    reporting_currency: str | None
    periodic_active: bool | None
    last_periodic_report: OverviewResponseCompanyLastPeriodicReport
    legal_name_as_filed: OverviewResponseCompanyLegalNameAsFiled | None
    incorporation: OverviewResponseCompanyIncorporation | None
    fiscal_year_end_month: str | None = None
    former_names: list[OverviewResponseCompanyFormerName]
    predecessors: list[OverviewResponseCompanyPredecessor]
    successor: OverviewResponseCompanySuccessor | None
    succeeded_by: OverviewResponseCompanySucceededBy | None
    former_tickers: list[OverviewResponseCompanyFormerTicker]


class OverviewResponseAsOfScope(_Documented):
    point_in_time: list[str]
    current: list[str]


class OverviewResponseSummaryCitation(_Documented):
    n: int | None
    label: str | None
    url: str | None


class OverviewResponseSummary(_Documented):
    text: str | None
    citations: list[OverviewResponseSummaryCitation]


class OverviewResponseHistoryFirstRegistration(_Documented):
    form: str | None
    filing_date: str | None


class OverviewResponseHistoryIpoProspectus(_Documented):
    filing_date: str | None
    source_url: str | None


class OverviewResponseHistory(_Documented):
    first_filing_date: str | None
    latest_filing_date: str | None
    filings_last_12_months: int | None
    active: bool | None
    first_registration: OverviewResponseHistoryFirstRegistration | None
    ipo_prospectus: OverviewResponseHistoryIpoProspectus | None
    latest_annual_report: OverviewResponseHistoryFirstRegistration | None


class OverviewResponseKeyFigureTtmInput(_Documented):
    period_start: str | None
    period_end: str | None
    accession_number: str | None
    source_url: str | None
    derived: bool | None


class OverviewResponseKeyFigureTtm(_Documented):
    value: float | None
    unit: str | None
    period_end: str | None
    derived: bool | None
    formula: str | None
    inputs: list[OverviewResponseKeyFigureTtmInput]


class OverviewResponseKeyFigure(_Documented):
    metric: str | None
    value: float | None
    unit: str | None
    currency: str | None
    period_end: str | None
    fiscal_label: str | None
    form_type: str | None
    filed_date: str | None
    source_url: str | None
    change_pct: float | None = None
    accession_number: str | None = None
    source_tag: str | None = None
    mapping_version: str | None = None
    quality_status: str | None = None
    ttm: OverviewResponseKeyFigureTtm | None = None


class OverviewResponseYearSources(_Documented):
    net_income: str | None = None
    operating_cash_flow: str | None = None
    operating_income: str | None = None
    revenue: str | None = None
    total_assets: str | None = None


class OverviewResponseYearProvenanceItem(_Documented):
    accession_number: str | None
    source_tag: str | None
    mapping_version: str | None
    quality_status: str | None


class OverviewResponseYearProvenance(_Documented):
    net_income: OverviewResponseYearProvenanceItem | None = None
    operating_cash_flow: OverviewResponseYearProvenanceItem | None = None
    operating_income: OverviewResponseYearProvenanceItem | None = None
    revenue: OverviewResponseYearProvenanceItem | None = None
    total_assets: OverviewResponseYearProvenanceItem | None = None


class OverviewResponseYear(_Documented):
    fiscal_year: int | None
    fiscal_label: str | None
    period_end: str | None
    revenue: float | None
    operating_income: float | None
    net_income: float | None
    total_assets: float | None
    operating_cash_flow: float | None
    operating_margin_pct: float | None
    sources: OverviewResponseYearSources
    registrant_cik: str | None = None
    predecessor: bool | None = None
    currency: str | None
    provenance: OverviewResponseYearProvenance
    registrant_label: str | None = None


class OverviewResponseStatementsSectionRowCellInput(_Documented):
    metric: str | None
    value: float | None
    accession_number: str | None
    source_url: str | None


class OverviewResponseStatementsSectionRowCell(_Documented):
    registrant_cik: str | None
    predecessor: bool | None
    fiscal_label: str | None
    period_end: str | None
    value: float | None
    form_type: str | None = None
    filed_date: str | None = None
    accession_number: str | None
    source_url: str | None = None
    source_tag: str | None = None
    mapping_version: str | None = None
    quality_status: str | None = None
    derived: bool | None
    inputs: list[OverviewResponseStatementsSectionRowCellInput] | None = None


class OverviewResponseStatementsSectionRow(_Documented):
    metric: str | None
    label: str | None
    unit: str | None
    currency: str | None
    derived: bool | None
    cells: list[OverviewResponseStatementsSectionRowCell | None]
    formula: str | None = None
    inputs: list[str] | None = None


class OverviewResponseStatementsSectionGapNote(_Documented):
    fiscal_label: str | None
    predecessor_cik: str | None
    predecessor_name: str | None
    metrics: list[str]
    text: str | None


class OverviewResponseStatementsSection(_Documented):
    key: str | None
    title: str | None
    rows: list[OverviewResponseStatementsSectionRow]
    gap_notes: list[OverviewResponseStatementsSectionGapNote] | None = None


class OverviewResponseStatements(_Documented):
    fiscal_years: list[str]
    sections: list[OverviewResponseStatementsSection]


class OverviewResponseCoverSharesOutstanding(_Documented):
    value: float | None
    unit: str | None
    as_of_date: str | None
    form_type: str | None
    filed_date: str | None
    accession_number: str | None
    source_url: str | None


class OverviewResponseCover(_Documented):
    filer_category: str | None
    fiscal_year_end: str | None
    shares_outstanding: OverviewResponseCoverSharesOutstanding | None
    public_float: OverviewResponseCoverSharesOutstanding | None


class OverviewResponseFilingItem(_Documented):
    code: str | None
    title: str | None


class OverviewResponseFiling(_Documented):
    form_type: str | None
    form_label: str | None
    filing_date: str | None
    report_date: str | None
    accession_number: str | None
    items: list[OverviewResponseFilingItem]
    source_url: str | None


class OverviewResponseFilingActivity(_Documented):
    group: str | None
    total: int | None
    last_12_months: int | None


class OverviewResponseLeadershipChange(_Documented):
    filing_date: str | None
    accession_number: str | None
    source_url: str | None
    person: str | None
    role: str | None
    change: str | None
    change_label: str | None
    what: str | None
    effective: str | None
    reason: str | None
    successor: str | None
    evidence: str | None
    verified: bool | None
    sentence: str | None


class OverviewResponseLeadershipCurrentLeadershipCeo(_Documented):
    name: str | None
    title: str | None
    since: str | None
    basis: str | None
    reporting_since: str | None
    filing_date: str | None
    source_url: str | None


class OverviewResponseLeadershipCurrentLeadershipCfo(_Documented):
    name: str | None
    title: str | None
    since: str | None
    reporting_since: str | None
    basis: str | None
    filing_date: str | None
    source_url: str | None


class OverviewResponseLeadershipCurrentLeadership(_Documented):
    ceo: OverviewResponseLeadershipCurrentLeadershipCeo | None
    cfo: OverviewResponseLeadershipCurrentLeadershipCfo | None
    chair: OverviewResponseLeadershipCurrentLeadershipCeo | None


class OverviewResponseLeadershipPeopleMatch(_Documented):
    method: str | None
    confidence: str | None
    reporting_owner_cik: str | None


class OverviewResponseLeadershipPeopleEvent(_Documented):
    filing_date: str | None
    change: str | None
    change_label: str | None
    role: str | None
    effective: str | None
    sentence: str | None
    verified: bool | None
    source_url: str | None


class OverviewResponseLeadershipPeople(_Documented):
    name: str | None
    aliases: list[str]
    match: OverviewResponseLeadershipPeopleMatch | None
    current: bool | None
    role: str | None
    status: str | None
    reporting_since: str | None
    leaving_on: str | None
    events: list[OverviewResponseLeadershipPeopleEvent]


class OverviewResponseLeadership(_Documented):
    since: str | None
    item_502_filings: int | None
    changes: list[OverviewResponseLeadershipChange]
    current_leadership: OverviewResponseLeadershipCurrentLeadership
    people: list[OverviewResponseLeadershipPeople]


class OverviewResponseEvent(_Documented):
    type: str | None
    label: str | None
    short_label: str | None
    cik: str | None
    company_name: str | None
    ticker: str | None
    date: str | None
    form_type: str | None
    form_label: str | None
    filing_url: str | None


class OverviewResponseIpoTermItem(_Documented):
    value: list[str] | float | str
    evidence: str | None
    derived: bool | None
    form_type: str | None
    filing_date: str | None
    source_url: str | None


class OverviewResponseIpoTerms(_Documented):
    price_final: OverviewResponseIpoTermItem | None = None
    shares_offered: OverviewResponseIpoTermItem | None = None
    gross_proceeds: OverviewResponseIpoTermItem | None = None
    underwriting_discount_per_share: OverviewResponseIpoTermItem | None = None
    underwriting_discount_total: OverviewResponseIpoTermItem | None = None
    closing_date: OverviewResponseIpoTermItem | None = None
    underwriters: OverviewResponseIpoTermItem | None = None
    lead_underwriters: OverviewResponseIpoTermItem | None = None
    lockup_days: OverviewResponseIpoTermItem | None = None
    lockup_expiry: OverviewResponseIpoTermItem | None = None
    quiet_period_end: OverviewResponseIpoTermItem | None = None
    currency: OverviewResponseIpoTermItem | None = None
    price_low: OverviewResponseIpoTermItem | None = None
    price_high: OverviewResponseIpoTermItem | None = None
    exchange: OverviewResponseIpoTermItem | None = None
    ticker: OverviewResponseIpoTermItem | None = None


class OverviewResponseInsiderActivityOwner(_Documented):
    owner_cik: str | None
    name: str | None
    role: str | None


class OverviewResponseInsiderActivityDetail(_Documented):
    value_usd: float | None
    shares: float | None = None
    plan_10b5_1: bool | None = None
    previous_purchase: str | None = None
    insiders: int | None = None
    days: int | None = None
    first_trade: str | None = None


class OverviewResponseInsiderActivityPreviousValuesDetail(_Documented):
    previous_purchase: str | None = None
    value_usd: float | None
    shares: float | None
    plan_10b5_1: bool | None = None


class OverviewResponseInsiderActivityPreviousValues(_Documented):
    activity_date: str | None
    owners: list[OverviewResponseInsiderActivityOwner]
    detail: OverviewResponseInsiderActivityPreviousValuesDetail


class OverviewResponseInsiderActivity(_Documented):
    type: str | None
    label: str | None
    short_label: str | None
    cik: str | None
    activity_date: str | None
    filing_date: str | None
    accession_number: str | None
    owners: list[OverviewResponseInsiderActivityOwner]
    detail: OverviewResponseInsiderActivityDetail
    filing_url: str | None
    status: str | None
    company_name: str | None
    ticker: str | None
    corrected_at: str | None = None
    previous_values: OverviewResponseInsiderActivityPreviousValues | None = None


class OverviewResponseOwnershipClass(_Documented):
    title: str | None
    class_label: str | None
    held_as: str | None
    ratio: int | None


class OverviewResponseOwnershipInstitutionalPctDerivedInput(_Documented):
    name: str | None
    value: float | None
    quarter: str | None = None
    as_of_date: str | None = None
    source_url: str | None = None


class OverviewResponseOwnershipInstitutionalPctDerived(_Documented):
    formula: str | None
    inputs: list[OverviewResponseOwnershipInstitutionalPctDerivedInput]


class OverviewResponseOwnershipFlows(_Documented):
    new: int | None
    added: int | None
    reduced: int | None
    exited: int | None
    not_filed: int | None


class OverviewResponseOwnershipTopHolder(_Documented):
    filer_cik: str | None
    name: str | None
    value_usd: float | None
    shares: float | None
    pct_of_outstanding: float | None
    change: str | None
    shares_change: float | None
    shares_change_pct: float | None
    filing_date: str | None
    form_type: str | None
    accession_number: str | None
    filing_url: str | None


class OverviewResponseOwnership(_Documented):
    quarter: str | None = None
    previous_quarter: str | None = None
    filed_through: str | None = None
    lag_note: str | None = None
    holders_count: int | None = None
    holders_count_change: int | None = None
    value_usd: float | None = None
    shares_held: float | None = None
    shares_outstanding: OverviewResponseCoverSharesOutstanding | None = None
    classes: list[OverviewResponseOwnershipClass] | None = None
    institutional_pct: float | None = None
    institutional_pct_derived: OverviewResponseOwnershipInstitutionalPctDerived | None = None
    flows: OverviewResponseOwnershipFlows | None = None
    flows_note: str | None = None
    top_holders: list[OverviewResponseOwnershipTopHolder] | None = None
    has_more: bool | None = None
    notes: list[str] | None = None
    listed: bool | None = None
    note: str | None = None


class OverviewResponseAuditorCurrentLatestReport(_Documented):
    form_type: str | None
    fiscal_year: int | None
    period_end: str | None
    filed_date: str | None
    accession_number: str | None
    source_url: str | None


class OverviewResponseAuditorCurrent(_Documented):
    name: str | None
    pcaob_firm_id: str | None
    location: str | None
    since: int | None
    since_basis: str | None
    observed_from: str | None
    latest_report: OverviewResponseAuditorCurrentLatestReport


class OverviewResponseAuditorHistory(_Documented):
    name: str | None
    pcaob_firm_id: str | None
    location: str | None
    from_fiscal_year: int | None
    to_fiscal_year: int | None
    reports: int | None


class OverviewResponseAuditorFirmChangeFrom(_Documented):
    name: str | None
    pcaob_firm_id: str | None


class OverviewResponseAuditorFirmChangeFirstReport(_Documented):
    form_type: str | None
    filed_date: str | None
    accession_number: str | None
    source_url: str | None


class OverviewResponseAuditorFirmChangeItem401(_Documented):
    filing_date: str | None
    form_type: str | None
    source_url: str | None


class OverviewResponseAuditorFirmChange(_Documented):
    fiscal_year: int | None
    from_: OverviewResponseAuditorFirmChangeFrom = Field(..., alias="from")
    to: OverviewResponseAuditorFirmChangeFrom
    first_report: OverviewResponseAuditorFirmChangeFirstReport
    item_401: OverviewResponseAuditorFirmChangeItem401 | None


class OverviewResponseAuditorChange(_Documented):
    filing_date: str | None
    form_type: str | None
    item: str | None
    source_url: str | None


class OverviewResponseAuditor(_Documented):
    current: OverviewResponseAuditorCurrent
    history: list[OverviewResponseAuditorHistory]
    firm_changes: list[OverviewResponseAuditorFirmChange]
    changes: list[OverviewResponseAuditorChange]
    notes: list[str]


class OverviewResponseSegmentsFiling(_Documented):
    form_type: str | None
    accession_number: str | None
    fiscal_year: int | None
    filed_date: str | None
    source_url: str | None


class OverviewResponseSegmentsKindMetricsOperatingIncome(_Documented):
    tag: str | None
    unit: str | None
    status: dict[str, str]
    consolidated: dict[str, float]


class OverviewResponseSegmentsKindMetrics(_Documented):
    operating_income: OverviewResponseSegmentsKindMetricsOperatingIncome | None = None
    revenue: OverviewResponseSegmentsKindMetricsOperatingIncome | None = None
    pretax_income: OverviewResponseSegmentsKindMetricsOperatingIncome | None = None


class OverviewResponseSegmentsKindSegmentValues(_Documented):
    operating_income: dict[str, float] | None = None
    revenue: dict[str, float] | None = None
    pretax_income: dict[str, float] | None = None


class OverviewResponseSegmentsKindSegment(_Documented):
    key: str | None
    label: str | None
    label_source: str | None
    values: OverviewResponseSegmentsKindSegmentValues
    share_of_revenue_pct: float | None


class OverviewResponseSegmentsKindReconcilingValues(_Documented):
    operating_income: dict[str, float] | None = None
    pretax_income: dict[str, float] | None = None
    revenue: dict[str, float] | None = None


class OverviewResponseSegmentsKindReconciling(_Documented):
    key: str | None
    label: str | None
    label_source: str | None
    values: OverviewResponseSegmentsKindReconcilingValues


class OverviewResponseSegmentsKind(_Documented):
    kind: str | None
    periods: list[str]
    metrics: OverviewResponseSegmentsKindMetrics
    segments: list[OverviewResponseSegmentsKindSegment]
    reconciling: list[OverviewResponseSegmentsKindReconciling]


class OverviewResponseSegmentsHidden(_Documented):
    kind: str | None
    reason: str | None
    member: str | None


class OverviewResponseSegments(_Documented):
    filing: OverviewResponseSegmentsFiling
    kinds: list[OverviewResponseSegmentsKind]
    hidden: list[OverviewResponseSegmentsHidden]
    hidden_reason: str | None
    notes: list[str]


class OverviewResponseRiskFactors(_Documented):
    headings: list[str]
    form_type: str | None
    filing_date: str | None
    source_url: str | None


class OverviewPeerReportedBy(_Documented):
    cik: str | None
    name: str | None
    note: str | None


class OverviewResponsePeersCompany(_Documented):
    cik: str | None
    name: str | None
    ticker: str | None
    latest_revenue: float | None
    currency: str | None
    ranked: bool | None
    accounting: str | None
    period_end: str | None
    fiscal_label: str | None
    accession_number: str | None
    form_type: str | None
    filed_date: str | None
    source_url: str | None
    filings_url: str | None
    is_public_page: bool | None
    note: str | None = None
    revenue_reported_by: OverviewPeerReportedBy | None = None


class OverviewResponsePeers(_Documented):
    basis: str | None
    basis_width: int | None
    sic: str | None
    accounting: str | None
    currency: str | None
    revenue_band: list[float] | None
    sized_by_predecessor: str | None
    companies: list[OverviewResponsePeersCompany]


class OverviewResponseIdentityListing(_Documented):
    isin: str | None
    mic: str | None
    venue: str | None
    symbol: str | None
    country: str | None
    status: str | None
    first_trade_date: str | None
    currency: str | None


class OverviewResponseIdentity(_Documented):
    lei: str | None
    lei_name: str | None
    lei_jurisdiction: str | None
    match_method: str | None
    confidence: str | None
    evidence: str | None
    listings: list[OverviewResponseIdentityListing]
    isins: list[str]


class OverviewResponse(_Documented):
    company: OverviewResponseCompany
    as_of: str | None
    as_of_scope: OverviewResponseAsOfScope
    summary: OverviewResponseSummary
    history: OverviewResponseHistory
    key_figures: list[OverviewResponseKeyFigure]
    years: list[OverviewResponseYear]
    statements: OverviewResponseStatements
    cover: OverviewResponseCover
    filings: list[OverviewResponseFiling]
    filing_activity: list[OverviewResponseFilingActivity]
    leadership: OverviewResponseLeadership
    events: list[OverviewResponseEvent]
    ipo_terms: OverviewResponseIpoTerms | None
    insider_activity: list[OverviewResponseInsiderActivity]
    ownership: OverviewResponseOwnership | None
    auditor: OverviewResponseAuditor | None
    segments: OverviewResponseSegments | None
    risk_factors: OverviewResponseRiskFactors | None
    peers: OverviewResponsePeers | None
    listings: list[OverviewListing]
    identity: OverviewResponseIdentity | None
    notes: list[str]
    resolved: Resolved | None = None


class DividendsResponseDataFiling(_Documented):
    accession_number: str | None
    form: str | None
    filed_date: str | None
    source_url: str | None


class DividendsResponseDataSplitAdjusted(_Documented):
    value: float | None
    factor: float | None
    derived: bool | None


class DividendsResponseDataPayoutRatioInput(_Documented):
    metric: str | None
    value: float | None
    accession_number: str | None
    form: str | None
    filed_date: str | None
    source_url: str | None


class DividendsResponseDataPayoutRatio(_Documented):
    value: float | None
    derived: bool | None
    basis: str | None
    inputs: list[DividendsResponseDataPayoutRatioInput]


class DividendsResponseDataDividendsPaid(_Documented):
    value: float | None
    unit: str | None
    accession_number: str | None
    form: str | None
    filed_date: str | None
    source_url: str | None


class DividendsResponseDataInput(_Documented):
    period_label: str | None
    value: float | None
    accession_number: str | None
    source_url: str | None


class DividendsResponseData(_Documented):
    period_label: str | None
    period_start: str | None
    period_end: str | None
    period_fiscal_year: int | None
    fiscal_year_end: str | None
    label_basis: str | None
    calendar_period: str | None
    declared_per_share: float | None
    unit: str | None
    currency: str | None
    basis: str | None
    basis_tag: str | None
    quality_status: str | None
    derived: bool | None
    filing: DividendsResponseDataFiling
    split_adjusted: DividendsResponseDataSplitAdjusted
    special: dict[str, Any] | None = Field(description="Not computed yet: always null")
    payout_ratio: DividendsResponseDataPayoutRatio | None
    dividends_paid: DividendsResponseDataDividendsPaid | None
    inputs: list[DividendsResponseDataInput] | None = None


class DividendsResponseSplitSource(_Documented):
    form: str | None
    filed_date: str | None
    evidence: str | None


class DividendsResponseSplit(_Documented):
    ratio: str | None
    date: str | None
    source: DividendsResponseSplitSource


class DividendsResponseLabels(_Documented):
    basis_note: str | None


class DividendsResponse(_Documented):
    cik: str | None
    period: str | None
    as_of: str | None
    currency: str | None
    data: list[DividendsResponseData]
    splits: list[DividendsResponseSplit]
    notes: list[str]
    notes_detail: list[NoteDetail]
    labels: DividendsResponseLabels
    resolved: Resolved | None = None


class SegmentsResponse(_Documented):
    cik: str | None
    as_of: str | None
    filing: OverviewResponseSegmentsFiling
    kinds: list[OverviewResponseSegmentsKind]
    hidden: list[OverviewResponseSegmentsHidden]
    hidden_reason: str | None
    notes: list[str]
    resolved: Resolved | None = None


class ValuationInputsResponseInputItemPeriod(_Documented):
    start: str | None
    end: str | None
    label: str | None


class ValuationInputsResponseInputItemInputDerivedFrom(_Documented):
    period_start: str | None
    period_end: str | None
    value: float | None
    concept: str | None
    accession_number: str | None
    source_url: str | None


class ValuationInputsResponseInputItemInput(_Documented):
    period_start: str | None = None
    period_end: str | None
    value: float | None
    concept: str | None
    derived: bool | None = None
    accession_number: str | None
    source_url: str | None
    formula: str | None = None
    derived_from: list[ValuationInputsResponseInputItemInputDerivedFrom] | None = None
    key: str | None = None


class ValuationInputsResponseInputItemFiling(_Documented):
    form: str | None
    filed_date: str | None
    accession_number: str | None
    source_url: str | None


class ValuationInputsResponseInputItem(_Documented):
    value: float | None
    unit: str | None
    currency: str | None
    period: ValuationInputsResponseInputItemPeriod
    concept: str | None
    derived: bool | None
    formula: str | None
    inputs: list[ValuationInputsResponseInputItemInput]
    filing: ValuationInputsResponseInputItemFiling | None
    reason: str | None


class ValuationInputsResponseInputs(_Documented):
    shares_outstanding: ValuationInputsResponseInputItem
    revenue_ttm: ValuationInputsResponseInputItem
    net_income_ttm: ValuationInputsResponseInputItem
    eps_diluted: ValuationInputsResponseInputItem
    operating_cash_flow_ttm: ValuationInputsResponseInputItem
    capex_ttm: ValuationInputsResponseInputItem
    depreciation_amortization_ttm: ValuationInputsResponseInputItem
    operating_income_ttm: ValuationInputsResponseInputItem
    ebitda_ttm: ValuationInputsResponseInputItem
    total_equity: ValuationInputsResponseInputItem
    total_debt: ValuationInputsResponseInputItem
    cash: ValuationInputsResponseInputItem
    dividends_per_share: ValuationInputsResponseInputItem


class ValuationInputsResponse(_Documented):
    cik: str | None
    currency: str | None
    share_basis: str | None
    share_basis_reason: str | None
    sector_basis: str | None
    inputs: ValuationInputsResponseInputs
    notes: list[str]
    as_of: str | None
    notes_detail: list[NoteDetail]
    resolved: Resolved | None = None


class ExecutivePayResponseYearPeo(_Documented):
    name: str | None
    total_comp: int | None
    comp_actually_paid: int | None


class ExecutivePayResponseYearNeoAverage(_Documented):
    total_comp: int | None
    comp_actually_paid: int | None
    names: list[str]


class ExecutivePayResponseYearCompanySelectedMeasure(_Documented):
    name: str | None
    value: float | None


class ExecutivePayResponseYear(_Documented):
    fiscal_year_end: str | None
    fiscal_year_end_rounded: bool | None
    peo: list[ExecutivePayResponseYearPeo]
    neo_average: ExecutivePayResponseYearNeoAverage
    tsr: float | None
    peer_tsr: float | None
    net_income: float | None
    company_selected_measure: ExecutivePayResponseYearCompanySelectedMeasure | None
    source: DividendsResponseDataFiling


class ExecutivePayResponseLabels(_Documented):
    disclaimer: str | None
    basis: str | None


class ExecutivePayResponse(_Documented):
    cik: str | None
    as_of: str | None
    currency: str | None
    proxy: DividendsResponseDataFiling | None
    years: list[ExecutivePayResponseYear]
    measures: list[str]
    labels: ExecutivePayResponseLabels
    notes: list[str]
    resolved: Resolved | None = None


class CorporateTreeResponseEntity(_Documented):
    lei: str | None
    name: str | None
    jurisdiction: str | None
    lei_match: str | None


class CorporateTreeResponseParentsDirect(_Documented):
    lei: str | None
    name: str | None
    jurisdiction: str | None
    status: str | None
    cik: str | None
    relationship_status: str | None
    period_start: str | None


class CorporateTreeResponseParentsUltimate(_Documented):
    lei: str | None
    name: str | None
    jurisdiction: str | None
    status: str | None
    cik: str | None
    relationship_status: str | None
    period_start: str | None


class CorporateTreeResponseParentsException(_Documented):
    kind: str | None
    reason: str | None
    text: str | None


class CorporateTreeResponseParents(_Documented):
    direct: CorporateTreeResponseParentsDirect | None
    ultimate: CorporateTreeResponseParentsUltimate | None
    exceptions: list[CorporateTreeResponseParentsException]


class CorporateTreeResponseChildrenData(_Documented):
    lei: str | None
    name: str | None
    jurisdiction: str | None
    status: str | None
    cik: str | None
    relationship: str | None


class CorporateTreeResponseChildren(_Documented):
    total: int | None
    data: list[CorporateTreeResponseChildrenData]


class CorporateTreeResponseSubsidiariesData(_Documented):
    name: str | None
    jurisdiction: str | None
    lei: str | None
    lei_match: str | None


class CorporateTreeResponseSubsidiaries(_Documented):
    total: int | None
    filing: DividendsResponseDataFiling | None
    data: list[CorporateTreeResponseSubsidiariesData]


class CorporateTreeResponse(_Documented):
    cik: str | None
    entity: CorporateTreeResponseEntity
    parents: CorporateTreeResponseParents
    children: CorporateTreeResponseChildren
    subsidiaries: CorporateTreeResponseSubsidiaries
    notes: list[str]
    resolved: Resolved | None = None


class CompanyCalendarResponseDataSource(_Documented):
    accession_number: str | None
    form: str | None
    filed_date: str | None
    source_url: str | None
    why: str | None = None


class CompanyCalendarResponseDataCompany(_Documented):
    cik: str | None
    name: str | None


class CompanyCalendarResponseData(_Documented):
    date: str | None
    kind: str | None
    title: str | None
    derived: bool | None
    basis: str | None = None
    period_end: str | None = None
    upcoming: bool | None = None
    source: CompanyCalendarResponseDataSource
    met_by: DividendsResponseDataFiling | None = None
    filed_late: bool | None = None
    company: CompanyCalendarResponseDataCompany


class CompanyCalendarResponse(_Documented):
    cik: str | None
    from_: str | None = Field(..., alias="from")
    to: str | None
    data: list[CompanyCalendarResponseData]
    notes: list[str]
    resolved: Resolved | None = None


class CalendarResponseMeta(_Documented):
    truncated: bool | None
    cap: int | None
    has_more: bool | None = None


class CalendarResponseData(_Documented):
    date: str | None
    kind: str | None
    title: str | None
    derived: bool | None
    basis: str | None = None
    source: CompanyCalendarResponseDataSource
    company: CompanyCalendarResponseDataCompany
    period_end: str | None = None
    upcoming: bool | None = None
    met_by: DividendsResponseDataFiling | None = None
    filed_late: bool | None = None


class CalendarResponse(_Documented):
    ciks: list[str]
    meta: CalendarResponseMeta
    from_: str | None = Field(..., alias="from")
    to: str | None
    data: list[CalendarResponseData]
    notes: list[str]


class WatchlistCalendarResponseMeta(_Documented):
    truncated: bool | None
    cap: int | None


class WatchlistCalendarResponse(_Documented):
    id: str | None
    meta: WatchlistCalendarResponseMeta
    from_: str | None = Field(..., alias="from")
    to: str | None
    data: list[CompanyCalendarResponseData]
    notes: list[str]


class ChangesResponseFiling(_Documented):
    accession_number: str | None
    form: str | None
    period: str | None
    filed_date: str | None
    source_url: str | None


class ChangesResponseRiskFactorsCounts(_Documented):
    now: int | None
    before: int | None = None
    added: int | None = None
    removed: int | None = None
    reworded: int | None = None
    unchanged: int | None = None


class ChangesResponseRiskFactorsAdded(_Documented):
    heading: str | None
    group: str | None
    text: str | None
    text_length: int | None


class ChangesResponseRiskFactorsReworded(_Documented):
    heading: str | None
    group: str | None
    text: str | None
    text_length: int | None
    heading_before: str | None
    similarity: float | None
    text_before: str | None


class ChangesResponseRiskFactorsHeading(_Documented):
    heading: str | None
    group: str | None
    text: str | None
    text_length: int | None


class ChangesResponseRiskFactors(_Documented):
    counts: ChangesResponseRiskFactorsCounts
    added: list[ChangesResponseRiskFactorsAdded] | None = None
    removed: list[ChangesResponseRiskFactorsAdded] | None = None
    reworded: list[ChangesResponseRiskFactorsReworded] | None = None
    headings: list[ChangesResponseRiskFactorsHeading] | None = None


class ChangesResponseMdnaReworded(_Documented):
    heading: str | None
    group: str | None
    text: str | None
    text_length: int | None
    heading_before: str | None
    similarity: float | None
    text_before: str | None


class ChangesResponseMdna(_Documented):
    counts: ChangesResponseRiskFactorsCounts
    added: list[ChangesResponseRiskFactorsHeading] | None = None
    removed: list[ChangesResponseRiskFactorsHeading] | None = None
    reworded: list[ChangesResponseMdnaReworded] | None = None
    headings: list[ChangesResponseRiskFactorsHeading] | None = None


class ChangesResponseMethod(_Documented):
    headings: str | None
    matching: str | None
    threshold: float | None


class ChangesResponse(_Documented):
    filing: ChangesResponseFiling
    prior: ChangesResponseFiling | None
    risk_factors: ChangesResponseRiskFactors
    mdna: ChangesResponseMdna
    method: ChangesResponseMethod
    resolved: Resolved | None = None


class CompanyActivistsResponseDataFiler(_Documented):
    name: str | None
    cik: str | None


class CompanyActivistsResponseDataGroup(_Documented):
    name: str | None
    cik: str | None
    type: str | None
    type_label: str | None


class CompanyActivistsResponseDataCurrent(_Documented):
    form: str | None
    filed_date: str | None
    event_date: str | None
    amendment_number: int | None
    percent: float | None
    shares: float | None
    class_label: str | None
    accession_number: str | None
    source_url: str | None


class CompanyActivistsResponseDataFirstFiled(_Documented):
    form: str | None
    filed_date: str | None
    percent: float | None
    accession_number: str | None
    source_url: str | None


class CompanyActivistsResponseDataSwitchedFrom13g(_Documented):
    filed_date: str | None
    form: str | None
    percent: float | None
    accession_number: str | None
    source_url: str | None


class CompanyActivistsResponseDataPurpose(_Documented):
    excerpt: str | None
    truncated: bool | None
    form: str | None
    filed_date: str | None
    accession_number: str | None
    source_url: str | None
    carried_forward: bool | None


class CompanyActivistsResponseDataChain(_Documented):
    form: str | None
    filed_date: str | None
    event_date: str | None
    amendment_number: int | None
    percent: float | None
    shares: float | None
    class_label: str | None
    change_pct_points: float | None
    change_shares: float | None
    accession_number: str | None
    source_url: str | None


class CompanyActivistsResponseData(_Documented):
    filer: CompanyActivistsResponseDataFiler
    group: list[CompanyActivistsResponseDataGroup]
    current: CompanyActivistsResponseDataCurrent
    first_filed: CompanyActivistsResponseDataFirstFiled
    switched_from_13g: CompanyActivistsResponseDataSwitchedFrom13g | None
    purpose: CompanyActivistsResponseDataPurpose
    chain: list[CompanyActivistsResponseDataChain]
    status: str | None
    percent_basis: str | None


class CompanyActivistsResponseCoverage(_Documented):
    from_: str | None = Field(..., alias="from")
    note: str | None


class CompanyActivistsResponseLabels(_Documented):
    disclaimer: str | None


class CompanyActivistsResponse(_Documented):
    cik: str | None
    data: list[CompanyActivistsResponseData]
    coverage: CompanyActivistsResponseCoverage
    labels: CompanyActivistsResponseLabels
    notes: list[str]
    status: str | None
    as_of: str | None
    resolved: Resolved | None = None


class ActivistsResponseDataCompany(_Documented):
    cik: str | None
    name: str | None
    ticker: str | None


class ActivistsResponseData(_Documented):
    company: ActivistsResponseDataCompany
    filer: CompanyActivistsResponseDataFiler
    group_size: int | None
    kind: str | None
    form: str | None
    filed_date: str | None
    event_date: str | None
    amendment_number: int | None
    percent: float | None
    shares: float | None
    class_label: str | None
    change_pct_points: float | None
    switched_from_13g: CompanyActivistsResponseDataSwitchedFrom13g | None
    purpose: CompanyActivistsResponseDataPurpose
    accession_number: str | None
    source_url: str | None


class ActivistsResponseMeta(_Documented):
    limit: int | None
    offset: int | None
    has_more: bool | None
    next_offset: int | None


class ActivistsResponse(_Documented):
    since: str | None
    until: str | None
    kind: str | None
    data: list[ActivistsResponseData]
    meta: ActivistsResponseMeta
    coverage: CompanyActivistsResponseCoverage
    labels: CompanyActivistsResponseLabels
    notes: list[str]


class CommentLettersResponseThreadLetter(_Documented):
    date: str | None
    from_: str | None = Field(..., alias="from")
    form: str | None
    accession_number: str | None
    topics: list[str]
    readable: bool | None
    source_url: str | None


class CommentLettersResponseThread(_Documented):
    id: str | None
    file_number: str | None
    subject: str | None
    opened: str | None
    closed: str | None
    status: str | None
    topics: list[str]
    letters: list[CommentLettersResponseThreadLetter]


class CommentLettersResponseTopicKeys(_Documented):
    revenue_recognition: str | None
    non_gaap: str | None
    segments: str | None
    impairment: str | None
    mdna: str | None
    income_taxes: str | None
    disclosure_controls: str | None
    governance: str | None
    leases: str | None
    climate: str | None
    cybersecurity: str | None
    crypto: str | None
    going_concern: str | None
    related_parties: str | None
    executive_compensation: str | None
    other: str | None


class CommentLettersResponseLetter(_Documented):
    date: str | None
    from_: str | None = Field(..., alias="from")
    form: str | None
    accession_number: str | None
    source_url: str | None


class CommentLettersResponse(_Documented):
    cik: str | None
    threads: list[CommentLettersResponseThread]
    topic_keys: CommentLettersResponseTopicKeys
    notes: list[str]
    coverage: str | None
    letters: list[CommentLettersResponseLetter] | None = None
    resolved: Resolved | None = None


class CompanyPrivateRaisesResponseDataIssuer(_Documented):
    cik: str | None
    name: str | None
    state: str | None
    jurisdiction: str | None
    entity_type: str | None
    year_of_incorporation: str | None
    is_registrant: bool | None


class CompanyPrivateRaisesResponseDataInvestors(_Documented):
    total: int | None
    non_accredited: int | None


class CompanyPrivateRaisesResponseDataRelatedPerson(_Documented):
    name: str | None
    relationships: list[str]
    city: str | None
    state: str | None
    insider_cik: str | None


class CompanyPrivateRaisesResponseData(_Documented):
    issuer: CompanyPrivateRaisesResponseDataIssuer
    industry_group: str | None
    total_offering_amount: int | None
    total_amount_sold: int | None
    total_remaining: int | None
    indefinite: bool | None
    investors: CompanyPrivateRaisesResponseDataInvestors
    first_sale_date: str | None
    first_sale_yet_to_occur: bool | None
    exemptions: list[str]
    minimum_investment: int | None
    sales_commissions: int | None
    finders_fees: int | None
    related_persons: list[CompanyPrivateRaisesResponseDataRelatedPerson]
    related_persons_count: int | None
    quality_status: str | None
    latest_filing: DividendsResponseDataFiling
    filings: list[DividendsResponseDataFiling]


class CompanyPrivateRaisesResponseMeta(_Documented):
    limit: int | None
    has_more: bool | None
    next_cursor: str | None


class CompanyPrivateRaisesResponseLabels(_Documented):
    basis: str | None


class CompanyPrivateRaisesResponse(_Documented):
    cik: str | None
    data: list[CompanyPrivateRaisesResponseData]
    meta: CompanyPrivateRaisesResponseMeta
    labels: CompanyPrivateRaisesResponseLabels
    notes: list[str]
    resolved: Resolved | None = None


class PrivateRaisesResponseData(_Documented):
    issuer: CompanyPrivateRaisesResponseDataIssuer
    industry_group: str | None
    total_offering_amount: int | None
    total_amount_sold: int | None
    total_remaining: int | None
    indefinite: bool | None
    investors: CompanyPrivateRaisesResponseDataInvestors
    first_sale_date: str | None
    first_sale_yet_to_occur: bool | None
    exemptions: list[str]
    minimum_investment: int | None
    sales_commissions: int | None
    finders_fees: int | None
    related_persons: list[CompanyPrivateRaisesResponseDataRelatedPerson]
    related_persons_count: int | None
    quality_status: str | None
    latest_filing: DividendsResponseDataFiling
    filings: list[DividendsResponseDataFiling]


class PrivateRaisesResponseMeta(_Documented):
    limit: int | None
    has_more: bool | None
    next_cursor: str | None


class PrivateRaisesResponse(_Documented):
    data: list[PrivateRaisesResponseData]
    meta: PrivateRaisesResponseMeta
    labels: CompanyPrivateRaisesResponseLabels
    notes: list[str]


class InsiderPlansResponsePlan(_Documented):
    person_name: str | None
    title: str | None
    action: str | None
    plan_type: str | None
    date: str | None
    date_as_written: str | None
    original_adoption_date: str | None
    duration_days: int | None
    expiration_date: str | None
    shares: int | None
    filing: ChangesResponseFiling


class InsiderPlansResponseProposedSaleAcquired(_Documented):
    date: str | None
    nature: str | None
    shares: float | None


class InsiderPlansResponseProposedSaleFollowedByMatch(_Documented):
    rule: str | None
    days_after_notice: int | None


class InsiderPlansResponseProposedSaleFollowedBy(_Documented):
    accession_number: str | None
    form: str | None
    filed_date: str | None
    transaction_date: str | None
    shares: float | None
    average_price: float | None
    match: InsiderPlansResponseProposedSaleFollowedByMatch
    source_url: str | None


class InsiderPlansResponseProposedSale(_Documented):
    person_name: str | None
    person_cik: str | None
    relationships: list[str]
    security_class: str | None
    shares: int | None
    aggregate_market_value: float | None
    shares_outstanding: int | None
    approx_sale_date: str | None
    exchange: str | None
    broker: str | None
    acquired: list[InsiderPlansResponseProposedSaleAcquired]
    acquired_count: int | None
    plan_adoption_date: str | None
    notice_date: str | None
    filing: DividendsResponseDataFiling
    followed_by: InsiderPlansResponseProposedSaleFollowedBy | None
    followed_by_status: str | None


class InsiderPlansResponse(_Documented):
    cik: str | None
    as_of: str | None
    since: str | None
    plans: list[InsiderPlansResponsePlan]
    proposed_sales: list[InsiderPlansResponseProposedSale]
    labels: CompanyActivistsResponseLabels
    notes: list[str]
    resolved: Resolved | None = None


class FailsToDeliverResponseDataRowValue(_Documented):
    value: float | None
    derived: bool | None
    basis: str | None


class FailsToDeliverResponseDataRowSource(_Documented):
    file: str | None
    published: str | None


class FailsToDeliverResponseDataRow(_Documented):
    settlement_date: str | None
    quantity: int | None
    price: float | None
    value: FailsToDeliverResponseDataRowValue | None
    source: FailsToDeliverResponseDataRowSource


class FailsToDeliverResponseData(_Documented):
    symbol: str | None
    class_label: str | None
    description: str | None
    rows: list[FailsToDeliverResponseDataRow]


class FailsToDeliverResponseCoverage(_Documented):
    from_: str | None = Field(..., alias="from")
    through: str | None
    latest_file: str | None


class FailsToDeliverResponse(_Documented):
    cik: str | None
    since: str | None
    until: str | None
    data: list[FailsToDeliverResponseData]
    coverage: FailsToDeliverResponseCoverage
    notes: list[str]
    as_of: str | None
    notes_detail: list[NoteDetail]
    resolved: Resolved | None = None


class FundHoldersResponseDataFund(_Documented):
    series_id: str | None
    series_name: str | None
    registrant_cik: str | None
    registrant_name: str | None


class FundHoldersResponseDataFiling(_Documented):
    accession_number: str | None
    form: str | None
    filed_date: str | None
    source_url: str | None
    amends: str | None


class FundHoldersResponseDataSource(_Documented):
    file: str | None
    dataset: str | None


class FundHoldersResponseData(_Documented):
    fund: FundHoldersResponseDataFund
    report_date: str | None
    fund_net_assets_usd: float | None
    class_label: str | None
    asset_category: str | None
    identified_by: str | None
    shares: float | None
    unit: str | None
    value_usd: float | None
    pct_of_fund: float | None
    payoff: str | None
    filing: FundHoldersResponseDataFiling
    source: FundHoldersResponseDataSource


class FundHoldersResponseMeta(_Documented):
    limit: int | None
    offset: int | None
    has_more: bool | None
    next_offset: int | None


class FundHoldersResponseCoverage(_Documented):
    from_: str | None = Field(..., alias="from")
    through: str | None
    files: list[str]
    latest_file: str | None
    latest_dataset: str | None


class FundHoldersResponse(_Documented):
    cik: str | None
    since: str | None
    until: str | None
    total: int | None
    data: list[FundHoldersResponseData]
    meta: FundHoldersResponseMeta
    coverage: FundHoldersResponseCoverage
    notes: list[str]
    as_of: str | None
    sort: str | None
    notes_detail: list[NoteDetail]
    resolved: Resolved | None = None


class FilingSectionsResponseItem(_Documented):
    item: str | None
    title: str | None
    characters: int | None


class FilingSectionsResponse(_Documented):
    accession_number: str | None
    cik: str | None
    form: str | None
    filed_date: str | None
    report_date: str | None
    items: list[FilingSectionsResponseItem]
    coverage: str | None


class FilingSectionResponseSubheading(_Documented):
    group: bool | None
    start: int | None
    end: int | None


class FilingSectionResponseDocument(_Documented):
    url: str | None
    name: str | None


class FilingSectionResponseOffsets(_Documented):
    start: int | None
    end: int | None
    basis: str | None


class FilingSectionResponse(_Documented):
    accession_number: str | None
    cik: str | None
    form: str | None
    filed_date: str | None
    report_date: str | None
    company: str | None
    item: str | None
    title: str | None
    heading: str | None
    text: str | None
    subheadings: list[FilingSectionResponseSubheading]
    document: FilingSectionResponseDocument
    filing_url: str | None
    offsets: FilingSectionResponseOffsets
    coverage: str | None
    notes: list[str]
    notes_detail: list[NoteDetail]


class InsiderScreenerResponseDataOwner(_Documented):
    cik: str | None
    name: str | None
    role: str | None
    is_director: bool | None
    is_officer: bool | None
    is_ten_percent_owner: bool | None
    officer_title: str | None


class InsiderScreenerResponseDataClusterEventFiling(_Documented):
    accession_number: str | None
    source_url: str | None


class InsiderScreenerResponseDataCluster(_Documented):
    event_date: str | None
    insiders: int | None
    first_trade: str | None
    event_filing: InsiderScreenerResponseDataClusterEventFiling


class InsiderScreenerResponseDataAmendedBy(_Documented):
    accession_number: str | None
    filed_date: str | None
    source_url: str | None


class InsiderScreenerResponseDataFirstFiled(_Documented):
    lines: int | None
    shares: float | None
    average_price: float | None
    value: float | None
    value_partial: bool | None
    first_date: str | None
    last_date: str | None
    filing: DividendsResponseDataFiling


class InsiderScreenerResponseData(_Documented):
    issuer: ActivistsResponseDataCompany
    owners: list[InsiderScreenerResponseDataOwner]
    type: str | None
    trans_code: str | None
    security_title: str | None
    first_date: str | None
    last_date: str | None
    lines: int | None
    shares: float | None
    average_price: float | None
    value: float | None
    value_partial: bool | None
    price_outlier: bool | None
    shares_after: float | None
    holdings_change_pct: float | None
    direct_indirect: str | None
    plan_10b5_1: bool | None
    plan_purchase: bool | None
    plan_inferred: bool | None
    cluster: InsiderScreenerResponseDataCluster | None
    amended_by: list[InsiderScreenerResponseDataAmendedBy]
    amended: bool | None
    first_filed: InsiderScreenerResponseDataFirstFiled | None
    duplicate_filings: list[InsiderScreenerResponseDataClusterEventFiling]
    filing: DividendsResponseDataFiling


class InsiderScreenerResponseFilters(_Documented):
    type: str | None
    since: str | None
    until: str | None
    as_of: str | None


class InsiderScreenerResponse(_Documented):
    data: list[InsiderScreenerResponseData]
    meta: FundHoldersResponseMeta
    filters: InsiderScreenerResponseFilters
    through: str | None
    datasets_through: str | None
    labels: CompanyActivistsResponseLabels
    notes: list[str]
    notes_detail: list[NoteDetail]


class ManagersResponseData(_Documented):
    cik: str | None
    name: str | None
    company_cik: str | None
    latest_quarter: str | None
    positions: int | None
    value_usd: float | None
    value_scale_suspect: bool | None


class ManagersResponseMeta(_Documented):
    limit: int | None
    has_more: bool | None


class ManagersResponse(_Documented):
    data: list[ManagersResponseData]
    meta: ManagersResponseMeta
    value_basis: str | None
    reporting_lag: str | None
    notes: list[str]
    notes_detail: list[NoteDetail]


class ManagerPortfolioResponseManager(_Documented):
    cik: str | None
    name: str | None
    company_cik: str | None


class ManagerPortfolioResponseFilingAmendment(_Documented):
    accession_number: str | None
    form: str | None
    amendment_type: str | None
    filed_date: str | None
    source_url: str | None


class ManagerPortfolioResponseFiling(_Documented):
    accession_number: str | None
    form: str | None
    filed_date: str | None
    source_url: str | None
    amendment_type: str | None = None
    replaces: DividendsResponseDataFiling | None = None
    amendments: list[ManagerPortfolioResponseFilingAmendment] | None = None
    confidential_omitted: bool | None = None
    value_scale_suspect: bool | None = None


class ManagerPortfolioResponseTotals(_Documented):
    value_usd: float | None
    positions: int | None
    matched_value_usd: float | None
    matched_positions: int | None
    previous_value_usd: float | None
    previous_positions: int | None


class ManagerPortfolioResponseExitedIssuer(_Documented):
    cik: str | None
    name: str | None
    ticker: str | None


class ManagerPortfolioResponseExited(_Documented):
    issuer: ManagerPortfolioResponseExitedIssuer
    class_label: str | None
    shares_previous: float | None
    value_previous_usd: float | None


class ManagerPortfolioResponseReportedBy(_Documented):
    cik: str | None
    name: str | None
    files_holdings_here: bool | None


class ManagerPortfolioResponsePositionChange(_Documented):
    status: str | None
    shares_previous: float | None
    shares_change: float | None
    shares_change_pct: float | None
    split_adjusted: bool | None
    split: str | None


class ManagerPortfolioResponsePosition(_Documented):
    issuer: ManagerPortfolioResponseExitedIssuer
    class_label: str | None
    title_of_class: str | None
    shares: float | None
    value_usd: float | None
    pct_of_portfolio: float | None
    change: ManagerPortfolioResponsePositionChange | None
    filing: DividendsResponseDataFiling


class ManagerPortfolioResponseHistory(_Documented):
    quarter: str | None
    value_usd: float | None
    positions: int | None
    value_scale_suspect: bool | None
    filing: InsiderScreenerResponseDataAmendedBy


class ManagerPortfolioResponseCoverage(_Documented):
    first_complete_quarter: str | None
    last_complete_quarter: str | None


class ManagerPortfolioResponse(_Documented):
    manager: ManagerPortfolioResponseManager
    quarter: str | None
    previous_quarter: str | None
    filing: ManagerPortfolioResponseFiling
    totals: ManagerPortfolioResponseTotals | None = None
    exited: list[ManagerPortfolioResponseExited]
    notice_only: bool | None
    reported_by: list[ManagerPortfolioResponseReportedBy]
    value_basis: str | None
    reporting_lag: str | None
    positions: list[ManagerPortfolioResponsePosition]
    history: list[ManagerPortfolioResponseHistory]
    coverage: ManagerPortfolioResponseCoverage
    meta: FundHoldersResponseMeta
    labels: CompanyActivistsResponseLabels
    notes: list[str]
    notes_detail: list[NoteDetail]


class ManagerActivityResponseData(_Documented):
    issuer: ActivistsResponseDataCompany
    class_label: str | None
    managers_new: int | None
    managers_added: int | None
    managers_reduced: int | None
    managers_exited: int | None
    net_managers: int | None
    holders: int | None
    holders_previous: int | None
    shares: float | None
    shares_previous: float | None
    shares_change_pct: float | None
    split_adjusted: bool | None
    split: str | None


class ManagerActivityResponse(_Documented):
    quarter: str | None
    previous_quarter: str | None
    direction: str | None
    value_basis: str | None
    reporting_lag: str | None
    data: list[ManagerActivityResponseData]
    labels: CompanyActivistsResponseLabels
    notes: list[str]
    notes_detail: list[NoteDetail]


# the overview's 200: the full overview, or the compact one with view=compact (AV-8)
OVERVIEW_200 = Union[OverviewResponse, CompactOverviewResponse]  # noqa: UP007
