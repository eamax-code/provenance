"""DX-4 phases 2 and 3: the documented 200 responses of the overview, dividends, segments,
valuation inputs and the Q-series routes (calendar, changes, activists, comment letters, private
raises, insider plans, fails-to-deliver, fund holders, filing sections, the insider screener and
13F managers), then /v1/public, watchlists, stats, event types and chat sessions. Where a shape
follows the data (a watchlist row's cells, a saved chat answer) the field is a free-form object
with its description.

Drafted from real responses (the local data and every response the test suite makes), then
reviewed: a field seen only as null is typed from the code. Declared as responses={200:
{"model": ...}} like phase 1 (app/schemas/fundamentals.py), so nothing is dropped at run time;
the models forbid undeclared keys, every response a test gets from a documented route is
validated against its model (tests/integration/_documented_check.py), and a route never validated
fails test_zz_documented_coverage.py. Contracts: docs/contracts/.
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
from app.schemas.markets import ListingEventOut
from app.schemas.timeline import TimelineItem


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
    # an individual filer's contact fields are never stored or served: the keys are absent for
    # a person (PM, 11 Dec; app/services/personal.py)
    phone: str | None = Field(None, description="Absent for an individual filer (a person)")
    website: str | None = Field(None, description="Absent for an individual filer (a person)")
    investor_website: str | None = Field(
        None, description="Absent for an individual filer (a person)"
    )
    business_address: OverviewResponseCompanyBusinessAddress | None = Field(
        None, description="Absent for an individual filer: a person's address is never served"
    )
    mailing_address: OverviewResponseCompanyBusinessAddress | None = Field(
        None, description="Absent for an individual filer: a person's address is never served"
    )
    tickers: list[str]
    exchanges: list[str]
    insider_filings_as_issuer: bool | None
    insider_filings_as_owner: bool | None
    last_processed_at: str | None
    filings_url: str | None
    reporting_currency: str | None
    periodic_active: bool | None
    last_periodic_report: OverviewResponseCompanyLastPeriodicReport | None = Field(
        None, description="Null when no periodic report is held (an individual filer has none)"
    )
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
    accession_number: str | None = None
    change: str | None
    change_label: str | None
    role: str | None
    effective: str | None
    sentence: str | None
    verified: bool | None
    source_url: str | None


class OverviewResponseLeadershipRoleEnded(_Documented):
    to: str | None = Field(description="the day the filings first showed the end (as /graph/)")
    ended_on: str | None = Field(description="the end date a filing states, when earlier than to")
    to_basis: str | None = Field(description="filing, no_longer_subject or "
                                 "two_years_without_filing, as the graph history")  # fmt: skip
    citation: KnowledgeGraphCitation | None


class OverviewResponseLeadershipRole(_Documented):
    role: str = Field(description="officer_of, director_of or ten_pct_owner_of")
    in_force: bool | None = Field(
        description="in force by the graph's rule (Forms 3/4/5, the Section 16 box, the 8-K ends "
        "R1-R3, the two-year rule); null when the role is withheld (the person's withheld)",
    )  # fmt: skip
    title: str | None = Field(description="the officer title on the latest Form 3/4/5 showing it")
    since: str | None = Field(description="the first Form 3/4/5 showing the role")
    last_seen: str | None = Field(description="the latest Form 3/4/5 showing the role")
    ended: OverviewResponseLeadershipRoleEnded | None = Field(
        description="null while in force; otherwise how and when the graph history ended it"
    )


class OverviewResponseLeadershipWithheld(_Documented):
    """A CEO, CFO or chair slot left empty (launch fix, 22 Dec): an 8-K item 5.02 filed after the
    person's last Form 3/4/5 naming the role reports a change in it, or (CEO and CFO) the person's
    latest Form 3/4/5 no longer marks them an officer. Nothing says who holds the role now."""

    reason: str = Field(
        description="departure_filed, appointment_filed, officer_title_dropped, filing_unread "
        "(a later 8-K item 5.02 that could not be read; F-078) or newer_holder_filed (a "
        "hand-confirmed line: a later Form 3/4/5 names another holder; F-090). A client treats "
        "any other value "
        "as not confirmed, never dropping the role")  # fmt: skip
    filing_date: str = Field(description="the 8-K's filing date, or the latest Form 4's")
    source_url: str = Field(description="that filing on sec.gov/Archives")


class OverviewResponseLeadershipPeopleWithheld(_Documented):
    reason: str = Field(description="change_filed (F-086: an 8-K event in which the person leaves "
                        "a role, effective by today, later than that role's last Form 3/4/5), or "
                        "the slot's own reason for its holder (F-085)")  # fmt: skip
    filing_date: str
    source_url: str = Field(description="the 8-K on sec.gov/Archives")
    roles: list[str] = Field(
        description="the roles[] entries not confirmed (officer_of, director_of); a not-standing "
        "event marks director_of only")  # fmt: skip
    effective_date: str | None = Field(None, description="change_filed: the date used")
    role: str | None = Field(None, description="F-085: the slot (ceo, cfo or chair)")


class OverviewResponseLeadershipPeople(_Documented):
    name: str | None
    aliases: list[str]
    match: OverviewResponseLeadershipPeopleMatch | None
    current: bool | None = Field(
        description="any role in force (roles); null when the person matches no reporting owner, "
        "or when every role in force is withheld (F-085/F-086: not confirmed, never ended)",
    )  # fmt: skip
    role: str | None
    roles: list[OverviewResponseLeadershipRole] = Field(
        description="K-02b: the matched reporting owner's roles at the issuer; 8-K news (events) "
        "never ends a role here, so an announcement may be more recent than these"
    )
    reporting_since: str | None
    events: list[OverviewResponseLeadershipPeopleEvent]
    withheld: OverviewResponseLeadershipPeopleWithheld | dict = Field(
        default_factory=dict,
        description="F-085/F-086: {} or {reason, filing_date, source_url, roles, effective_date?, "
        "role?}: the roles[] entries (roles) this person's entry must not show in office",
    )  # fmt: skip


class OverviewResponseLeadership(_Documented):
    since: str | None
    item_502_filings: int | None
    changes: list[OverviewResponseLeadershipChange]
    current_leadership: OverviewResponseLeadershipCurrentLeadership
    withheld: dict[str, OverviewResponseLeadershipWithheld] = Field(
        default_factory=dict, description="ceo, cfo or chair -> why that slot is empty"
    )
    people: list[OverviewResponseLeadershipPeople]


class DelistingSecurity(_Documented):
    """P2-16: the class of securities a Form 25 removes from listing (docs/contracts/form25.md)."""

    description: str | None = Field(description="The filing's description of the class, as filed")
    classes: list[str] = Field(
        description="Every class the description names, in order: common, preferred, depositary, "
        "debt, warrants, rights, units, fund"
    )
    security_class: str | None = Field(description="The class when the filing names exactly one")
    reason: str | None = Field(
        description="Why there is no single class: several_classes, not_named, no_description, "
        "paper, missing, not_read"
    )
    exchange: str | None = Field(description="The exchange named in a Form 25-NSE")
    rule_provision: str | None = Field(description="The 25-NSE's Rule 12d2-2 provision, as filed")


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
    security: DelistingSecurity | None = Field(
        description="sec.delisting only: the class its Form 25 removes; null for other types"
    )


class OverviewResponseIpoTermItem(_Documented):
    value: list[str] | float | str
    evidence: str | None
    derived: bool | None
    form_type: str | None
    filing_date: str | None
    source_url: str | None


class OverviewResponseIpoTerms(_Documented):
    """Every term the prospectus rules read (app/services/ipo_terms.py), each with its evidence."""

    gross_proceeds: OverviewResponseIpoTermItem | None = None
    price_final: OverviewResponseIpoTermItem | None = None
    price_low: OverviewResponseIpoTermItem | None = None
    price_high: OverviewResponseIpoTermItem | None = None
    currency: OverviewResponseIpoTermItem | None = None
    shares_offered: OverviewResponseIpoTermItem | None = None
    shares_primary: OverviewResponseIpoTermItem | None = None
    shares_secondary: OverviewResponseIpoTermItem | None = None
    underwriting_discount_per_share: OverviewResponseIpoTermItem | None = None
    underwriting_discount_total: OverviewResponseIpoTermItem | None = None
    underwriters: OverviewResponseIpoTermItem | None = None
    lead_underwriters: OverviewResponseIpoTermItem | None = None
    exchange: OverviewResponseIpoTermItem | None = None
    ticker: OverviewResponseIpoTermItem | None = None
    closing_date: OverviewResponseIpoTermItem | None = None
    quiet_period_end: OverviewResponseIpoTermItem | None = None
    lockup_days: OverviewResponseIpoTermItem | None = None
    lockup_days_max: OverviewResponseIpoTermItem | None = None
    lockup_expiry: OverviewResponseIpoTermItem | None = None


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


class OverviewResponseLatestAnnualNotInFeed(_Documented):
    form: str = Field(description="20-F or 40-F")
    period_end: str = Field(description="The fiscal year end the report covers (ISO date)")
    filed_at: str | None = Field(description="The day it was filed (ISO date)")
    archives_url: str = Field(description="The filing on sec.gov (Archives)")


class OverviewResponse(_Documented):
    company: OverviewResponseCompany
    as_of: str | None
    as_of_scope: OverviewResponseAsOfScope
    summary: OverviewResponseSummary
    history: OverviewResponseHistory | None = Field(
        None, description="Null when no filing history is held (an individual filer, for one)"
    )
    key_figures: list[OverviewResponseKeyFigure]
    years: list[OverviewResponseYear]
    latest_annual_not_in_feed: OverviewResponseLatestAnnualNotInFeed | None = Field(
        None,
        description="F-051: the latest annual report, filed but whose figures are not yet "
        "in SEC's data feed (SEC's companyfacts has only its cover facts); null otherwise",
    )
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
    read_corrected: str | None = Field(
        None,
        description='"column_order" when the exhibit\'s columns were read swapped and the '
        "row is shown the right way round; else null",
    )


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
    dataset: str | None = Field(
        description='The period the file covers, e.g. "May 2026, first half"'
    )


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
    drill_down: str | None = Field(
        None, description="AV-12: the API path listing the managers and 13F-HRs behind the row"
    )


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


class ActivityFilingRef(_Documented):
    accession_number: str
    form_type: str | None
    filed_date: str | None
    source_url: str


class ActivityManagerRef(_Documented):
    cik: str
    name: str | None


class ActivityManager(_Documented):
    manager: ActivityManagerRef
    change: str = Field(description="new | added | reduced | exited | same | not_compared")
    shares: float
    shares_previous: float = Field(description="Split-adjusted when the row is")
    filings: list[ActivityFilingRef]
    filings_previous: list[ActivityFilingRef]


class ActivityManagersMeta(_Documented):
    limit: int
    offset: int
    has_more: bool
    total: int


class ManagerActivityManagersResponse(_Documented):
    quarter: str
    previous_quarter: str
    issuer: ActivistsResponseDataCompany
    class_label: str
    change: str | None
    split: str | None
    possible_split: bool
    counts: dict[str, int]
    data: list[ActivityManager]
    meta: ActivityManagersMeta
    notes: list[str]
    notes_detail: list[NoteDetail]


# ---- phase 3: /v1/public, watchlists, stats, event types, chat sessions -------------------


WATCHLIST_CELLS = (
    "Keyed by the list's columns: a metric column holds the latest annual statement cell "
    "(value, unit, period_end, form_type, filed_date, accession_number, source_url, source_tag) "
    "or null; last_event a timeline item; latest_filing, holders_change and reporting_currency "
    "their own values"
)
CHAT_REPLY = "The answer as POST /v1/chat returned it (its widgets follow the question)"


class WatchlistEventItem(TimelineItem):
    """A timeline item (as /v1/companies/{cik}/timeline) with the company it belongs to."""

    cik: str
    display_name: str | None


class PublicCompanySearchResponseData(_Documented):
    cik: str | None
    display_name: str | None
    ticker: str | None
    exchange: str | None
    matched_former_name: str | None
    is_public_page: bool | None
    match_type: str | None


class PublicCompanySearchResponse(_Documented):
    data: list[PublicCompanySearchResponseData]
    notes: list[str]


class PublicCoverageResponseUniverse(_Documented):
    filers: int | None
    with_facts: int | None
    ifrs_filers: int | None


class PublicCoverageResponseMetric(_Documented):
    metric: str | None
    label: str | None
    statement: str | None
    unit_kind: str | None
    periods_ok_pct: float | None
    ok_pct: float | None
    ambiguous_pct: float | None
    companies: int | None
    earliest_year: int | None
    note: str | None


class PublicCoverageResponseRatio(_Documented):
    metric: str | None
    label: str | None
    formula: str | None
    unit: str | None


class PublicCoverageResponseForm(_Documented):
    label: str | None
    forms: list[str]
    filings: int | None
    basis: str | None = None


class PublicCoverageResponseHistory(_Documented):
    earliest_filing: str | None
    earliest_fact_year: int | None


class PublicCoverageResponseFreshness(_Documented):
    acceptance_to_here_median_seconds: float | None
    filings_last_24h: int | None
    latest_filing_date: str | None


class PublicCoverageResponseListings(_Documented):
    venues: int | None
    instruments: int | None


class PublicCoverageResponseSearchSection(_Documented):
    section: str | None
    items: list[str]
    forms: list[str]
    sections: int | None
    companies: int | None
    first_filed: str | None
    last_filed: str | None


class PublicCoverageResponse(_Documented):
    universe: PublicCoverageResponseUniverse
    facts_total: int | None
    suspicious_periods: int | None
    metrics: list[PublicCoverageResponseMetric]
    metrics_note: str | None
    ratios: list[PublicCoverageResponseRatio]
    forms: list[PublicCoverageResponseForm]
    history: PublicCoverageResponseHistory
    freshness: PublicCoverageResponseFreshness
    listings: PublicCoverageResponseListings
    mapping_version: str | None
    generated_at: str | None
    notes: list[str]
    search_sections: list[PublicCoverageResponseSearchSection]
    notes_detail: list[NoteDetail]


class PublicEventsResponseData(_Documented):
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
    security: DelistingSecurity | None = Field(
        description="sec.delisting only: the class its Form 25 removes; null for other types"
    )


class PublicEventsResponse(_Documented):
    data: list[PublicEventsResponseData]
    as_of: str | None
    notes: list[str]


class PublicInsiderActivityResponseDataOwner(_Documented):
    owner_cik: str | None
    name: str | None
    role: str | None


class PublicInsiderActivityResponseDataDetail(_Documented):
    insiders: int | None = None
    days: int | None = None
    value_usd: float | None
    first_trade: str | None = None
    previous_purchase: str | None = None
    shares: float | None = None
    plan_10b5_1: bool | None = None


class PublicInsiderActivityResponseDataPreviousValuesDetail(_Documented):
    value_usd: float | None
    shares: float | None
    plan_10b5_1: bool | None


class PublicInsiderActivityResponseDataPreviousValues(_Documented):
    activity_date: str | None
    owners: list[PublicInsiderActivityResponseDataOwner]
    detail: PublicInsiderActivityResponseDataPreviousValuesDetail


class PublicInsiderActivityResponseData(_Documented):
    type: str | None
    label: str | None
    short_label: str | None
    cik: str | None
    activity_date: str | None
    filing_date: str | None
    accession_number: str | None
    owners: list[PublicInsiderActivityResponseDataOwner]
    detail: PublicInsiderActivityResponseDataDetail
    filing_url: str | None
    status: str | None
    company_name: str | None
    ticker: str | None
    corrected_at: str | None = None
    previous_values: PublicInsiderActivityResponseDataPreviousValues | None = None


class PublicInsiderActivityResponse(_Documented):
    data: list[PublicInsiderActivityResponseData]
    as_of: str | None
    notes: list[str]


class PublicIposResponseData(_Documented):
    cik: str | None
    company_name: str | None
    ticker: str | None
    stage: str | None
    stage_label: str | None
    label: str | None
    date: str | None
    form_type: str | None
    blank_check: bool | None
    filing_url: str | None
    price_low: float | None
    price_high: float | None
    price_final: float | None
    currency: str | None
    gross_proceeds: float | None


class PublicIposResponse(_Documented):
    data: list[PublicIposResponseData]
    as_of: str | None
    notes: list[str]


class PublicIpoPipelineResponseDataMilestoneItem(_Documented):
    form_type: str | None
    accession_number: str | None
    filing_date: str | None
    source_url: str | None


class PublicIpoPipelineResponseDataMilestones(_Documented):
    confidential: PublicIpoPipelineResponseDataMilestoneItem | None = None
    filed: PublicIpoPipelineResponseDataMilestoneItem | None = None
    amended: PublicIpoPipelineResponseDataMilestoneItem | None = None
    listing: PublicIpoPipelineResponseDataMilestoneItem | None = None
    effective: PublicIpoPipelineResponseDataMilestoneItem | None = None
    priced: PublicIpoPipelineResponseDataMilestoneItem | None = None
    withdrawn: PublicIpoPipelineResponseDataMilestoneItem | None = None


class PublicIpoPipelineResponseDataTerms(_Documented):
    gross_proceeds: float | None = None
    price_final: float | None = None
    underwriting_discount_per_share: float | None = None
    underwriting_discount_total: float | None = None
    quiet_period_end: str | None = None
    currency: str | None = None
    exchange: str | None = None
    ticker: str | None = None
    underwriters: list[str] | None = None
    shares_offered: float | None = None
    price_low: float | None = None
    price_high: float | None = None
    shares_secondary: float | None = None
    lead_underwriters: list[str] | None = None
    lockup_days: int | None = None
    shares_primary: float | None = None
    closing_date: str | None = None
    lockup_days_max: int | None = None
    lockup_expiry: str | None = None


class PublicIpoPipelineResponseData(_Documented):
    cik: str | None
    name: str | None
    ticker: str | None
    exchange: str | None
    kind: str | None
    stage: str | None
    blank_check: bool | None
    last_activity: str | None
    milestones: PublicIpoPipelineResponseDataMilestones
    terms: PublicIpoPipelineResponseDataTerms | None
    derived_terms: list[str]


class PublicIpoPipelineResponseCounts(_Documented):
    confidential: int | None
    filed: int | None
    amended: int | None
    effective: int | None
    listing: int | None
    priced: int | None
    withdrawn: int | None


class PublicIpoPipelineResponseWindow(_Documented):
    activity_days: int | None = None
    from_: str | None = Field(None, alias="from")
    lockups_ending_within_days: int | None = None


class PublicIpoPipelineResponseMeta(_Documented):
    limit: int
    offset: int
    has_more: bool


class PublicIpoPipelineResponse(_Documented):
    data: list[PublicIpoPipelineResponseData]
    counts: PublicIpoPipelineResponseCounts
    total: int | None
    meta: PublicIpoPipelineResponseMeta
    featured: PublicIpoResponse | None = Field(
        None, description="First page only: the opening deal with its evidence"
    )
    window: PublicIpoPipelineResponseWindow
    as_of: str | None
    notes: list[str]


class PublicIpoResponseMilestones(_Documented):
    confidential: PublicIpoPipelineResponseDataMilestoneItem | None = None
    filed: PublicIpoPipelineResponseDataMilestoneItem | None = None
    amended: PublicIpoPipelineResponseDataMilestoneItem | None = None
    listing: PublicIpoPipelineResponseDataMilestoneItem | None = None
    effective: PublicIpoPipelineResponseDataMilestoneItem | None = None
    priced: PublicIpoPipelineResponseDataMilestoneItem | None = None
    withdrawn: PublicIpoPipelineResponseDataMilestoneItem | None = None


class PublicIpoResponseTermItem(_Documented):
    value: list[str] | float | str
    evidence: str | None
    derived: bool | None
    form_type: str | None
    filing_date: str | None
    source_url: str | None


class PublicIpoResponseTerms(_Documented):
    """Every term the prospectus rules read (app/services/ipo_terms.py), each with its evidence."""

    gross_proceeds: PublicIpoResponseTermItem | None = None
    price_final: PublicIpoResponseTermItem | None = None
    price_low: PublicIpoResponseTermItem | None = None
    price_high: PublicIpoResponseTermItem | None = None
    currency: PublicIpoResponseTermItem | None = None
    shares_offered: PublicIpoResponseTermItem | None = None
    shares_primary: PublicIpoResponseTermItem | None = None
    shares_secondary: PublicIpoResponseTermItem | None = None
    underwriting_discount_per_share: PublicIpoResponseTermItem | None = None
    underwriting_discount_total: PublicIpoResponseTermItem | None = None
    underwriters: PublicIpoResponseTermItem | None = None
    lead_underwriters: PublicIpoResponseTermItem | None = None
    exchange: PublicIpoResponseTermItem | None = None
    ticker: PublicIpoResponseTermItem | None = None
    closing_date: PublicIpoResponseTermItem | None = None
    quiet_period_end: PublicIpoResponseTermItem | None = None
    lockup_days: PublicIpoResponseTermItem | None = None
    lockup_days_max: PublicIpoResponseTermItem | None = None
    lockup_expiry: PublicIpoResponseTermItem | None = None


class PublicIpoResponse(_Documented):
    cik: str | None
    name: str | None
    ticker: str | None
    exchange: str | None
    kind: str | None
    stage: str | None
    blank_check: bool | None
    last_activity: str | None
    milestones: PublicIpoResponseMilestones
    terms: PublicIpoResponseTerms
    notes: list[str]
    resolved: Resolved | None = None


class PublicListingEventsResponseVenueItem(_Documented):
    name: str | None
    country: str | None
    region: str | None


class PublicListingEventsResponse(_Documented):
    data: list[ListingEventOut]
    venues: dict[str, PublicListingEventsResponseVenueItem] = Field(description="Keyed by MIC")
    generated_at: str | None
    disclaimer: str | None


class StatsResponseService(_Documented):
    name: str | None
    version: str | None
    health: str | None


class StatsResponseCompanies(_Documented):
    known: int | None
    ingested: int | None
    with_fetch_errors: int | None
    filed_last_12_months: int | None


class StatsResponseFilings(_Documented):
    total: int | None
    with_acceptance_timestamp: int | None
    last_12_months: int | None
    latest_filing_date: str | None


class StatsResponseFactsByQuality(_Documented):
    ambiguous_mapping: int | None = None
    ok: int | None = None
    partial: int | None = None
    suspicious_period: int | None = None
    unit_doubtful: int | None = None
    invalid_source_value: int | None = None


class StatsResponseFactsByMetric(_Documented):
    capex: int | None = None
    cash_and_equivalents: int | None = None
    cost_of_revenue: int | None = None
    current_assets: int | None = None
    current_liabilities: int | None = None
    d_and_a: int | None = None
    dividends_paid: int | None = None
    eps_basic: int | None = None
    eps_diluted: int | None = None
    gross_profit: int | None = None
    income_tax: int | None = None
    interest_expense: int | None = None
    long_term_debt: int | None = None
    long_term_debt_current: int | None = None
    net_income: int | None = None
    net_interest_income: int | None = None
    operating_cash_flow: int | None = None
    operating_income: int | None = None
    pretax_income: int | None = None
    profit_loss: int | None = None
    public_float: int | None = None
    r_and_d: int | None = None
    retained_earnings: int | None = None
    revenue: int | None = None
    sbc: int | None = None
    sga: int | None = None
    share_repurchases: int | None = None
    shares_basic_weighted: int | None = None
    shares_diluted_weighted: int | None = None
    shares_outstanding: int | None = None
    stockholders_equity: int | None = None
    total_assets: int | None = None
    total_liabilities: int | None = None


class StatsResponseFacts(_Documented):
    total: int | None
    by_quality: StatsResponseFactsByQuality
    by_metric: StatsResponseFactsByMetric


class StatsResponseFreshness(_Documented):
    last_successful_fetch_at: str | None
    last_successful_fetch_age_seconds: int | None
    stale_after_seconds: int | None
    poll_interval_seconds: int | None


class StatsResponseIngestion(_Documented):
    last_run_status: str | None
    last_run_started_at: str | None
    last_run_finished_at: str | None
    last_run_error_count: int | None


class StatsResponseNotifications(_Documented):
    active_watches: int | None
    pending_deliveries: int | None
    delivered_total: int | None
    failed_total: int | None


class StatsResponseListingsEventsByType(_Documented):
    modified: int | None = None
    new_listing: int | None = None
    delisting: int | None = None
    reinstated: int | None = None


class StatsResponseListings(_Documented):
    venues: int | None
    instruments: int | None
    events_by_type: StatsResponseListingsEventsByType
    latest_event_date: str | None


class StatsResponseQualitySnapshotCompanies(_Documented):
    known: int | None
    ingested: int | None
    stale: int | None


class StatsResponseQualitySnapshotFilings(_Documented):
    total: int | None
    with_acceptance_timestamp: int | None
    duplicates: int | None


class StatsResponseQualitySnapshotFactsByQuality(_Documented):
    ok: int | None
    partial: int | None
    ambiguous_mapping: int | None
    invalid_source_value: int | None


class StatsResponseQualitySnapshotFacts(_Documented):
    total: int | None
    by_quality: StatsResponseQualitySnapshotFactsByQuality
    with_provenance_pct: float | None


class StatsResponseQualitySnapshotNotifications(_Documented):
    pending: int | None
    delivered_24h: int | None
    failed_24h: int | None
    oldest_pending_age_seconds: float | None
    active_watches: int | None


class StatsResponseQualitySnapshotLatency(_Documented):
    filings_processed_24h: int | None
    detect_to_process_p50_seconds: int | None
    detect_to_process_p95_seconds: int | None
    accept_to_detect_p50_seconds: float | None
    accept_to_detect_p95_seconds: float | None


class StatsResponseQualitySnapshotUniverse(_Documented):
    active: int | None
    due: int | None
    disabled: int | None


class StatsResponseQualitySnapshotListings(_Documented):
    total: int | None
    listed: int | None
    events_24h: int | None


class StatsResponseQualitySnapshot(_Documented):
    taken_at: str | None
    run_id: str | None
    companies: StatsResponseQualitySnapshotCompanies
    filings: StatsResponseQualitySnapshotFilings
    facts: StatsResponseQualitySnapshotFacts
    notifications: StatsResponseQualitySnapshotNotifications
    latency: StatsResponseQualitySnapshotLatency
    universe: StatsResponseQualitySnapshotUniverse
    listings: StatsResponseQualitySnapshotListings


class StatsResponseFeatures(_Documented):
    chat: bool = Field(description="Chat (/v1/chat and the /chat/ page) is offered; off at "
                       "launch, when its routes answer 404")  # fmt: skip
    billing: bool = Field(
        description="Paid plans can be bought: BILLING_PROVIDER is stripe or polar and "
        "configured; off at launch (billing answers 503)")  # fmt: skip
    oauth: bool = Field(description="OAuth sign-in for MCP clients is on (the resolved "
                        "OAUTH_ENABLED; off in production unless set)")  # fmt: skip
    mcp_anonymous_demo: bool = Field(description="/mcp answers without a key on the demo key "
                                     "and its limits (MCP_ANONYMOUS_DEMO)")  # fmt: skip
    dated_screen_blocked: list[str] = Field(
        description="Metrics /v1/facts/screen refuses with as_of at launch (400 "
        "as_of_unavailable), as the metric or a column (DATED_SCREEN_BLOCKED)")  # fmt: skip


class StatsResponse(_Documented):
    service: StatsResponseService
    companies: StatsResponseCompanies
    filings: StatsResponseFilings
    facts: StatsResponseFacts
    freshness: StatsResponseFreshness
    ingestion: StatsResponseIngestion
    notifications: StatsResponseNotifications
    listings: StatsResponseListings
    quality_snapshot: StatsResponseQualitySnapshot | None
    mapping_version: str | None
    generated_at: str | None
    cache_ttl_seconds: int | None
    source: str | None
    disclaimer: str | None
    features: StatsResponseFeatures


class EventTypesResponseData(_Documented):
    type: str | None
    label: str | None
    short_label: str | None
    source: str | None
    delivery: str | None
    type_watch: bool | None
    min_plan: str | None


class EventTypesResponse(_Documented):
    data: list[EventTypesResponseData]


class WatchlistsResponseData(_Documented):
    id: str | None
    name: str | None
    ciks: list[str]
    columns: list[str]
    created_at: str | None
    updated_at: str | None


class WatchlistsResponseMeta(_Documented):
    limit: int | None
    offset: int | None
    has_more: bool | None


class WatchlistsResponse(_Documented):
    data: list[WatchlistsResponseData]
    meta: WatchlistsResponseMeta


class WatchlistResponse(_Documented):
    id: str | None
    name: str | None
    ciks: list[str]
    columns: list[str]
    created_at: str | None
    updated_at: str | None


class WatchlistRowsResponseData(_Documented):
    cik: str | None
    display_name: str | None
    ticker: str | None
    cells: dict[str, Any] = Field(description=WATCHLIST_CELLS)


class WatchlistRowsResponse(_Documented):
    id: str | None
    as_of: str | None
    columns: list[str]
    data: list[WatchlistRowsResponseData]
    notes: list[str]


class WatchlistEventsResponseMeta(_Documented):
    limit: int | None
    has_more: bool | None
    next_cursor: str | None


class WatchlistEventsResponse(_Documented):
    id: str | None
    as_of: str | None
    data: list[WatchlistEventItem]
    meta: WatchlistEventsResponseMeta
    notes: list[str]


class ChatSessionsResponseData(_Documented):
    id: str | None
    title: str | None
    company_cik: str | None
    created_at: str | None
    updated_at: str | None


class ChatSessionsResponse(_Documented):
    data: list[ChatSessionsResponseData]


class ChatSessionResponseMessage(_Documented):
    role: str | None
    content: str | None
    created_at: str | None
    reply: dict[str, Any] | None = Field(
        None,
        description=CHAT_REPLY,
    )


class ChatSessionResponse(_Documented):
    id: str | None
    title: str | None
    company_cik: str | None
    created_at: str | None
    updated_at: str | None
    messages: list[ChatSessionResponseMessage]


# the overview's 200: the full overview, or the compact one with view=compact (AV-8)
OVERVIEW_200 = Union[OverviewResponse, CompactOverviewResponse]  # noqa: UP007


class Form25NoticeItem(_Documented):
    accession_number: str
    form_type: str
    filing_date: str
    source_url: str = Field(description="The filing index, an SEC Archives link")
    security: DelistingSecurity


class Form25Meta(_Documented):
    limit: int
    offset: int
    has_more: bool


class Form25Response(_Documented):
    cik: str
    data: list[Form25NoticeItem]
    meta: Form25Meta
    notes: list[str]
    resolved: Resolved | None = None


class AnnouncementDocument(_Documented):
    type: str = Field(description="EX-99.1 (or another EX-99 exhibit) or 8-K")
    url: str = Field(description="The document read, an SEC Archives link")


class AnnouncementItem(_Documented):
    """AV-14 (docs/contracts/announcements.md): no sentiment, score or summary, ever."""

    id: str
    cik: str
    company_name: str | None
    ticker: str | None
    filed_date: str
    items: list[str] = Field(description="Every item the 8-K reports, as filed")
    item_labels: list[str | None]
    title: str | None = Field(
        description="The press release's heading as written, else the item's label"
    )
    title_basis: str = Field(description="exhibit_heading or item_label")
    excerpt: str | None = Field(
        description="The release's first words from its dateline, at most 300 characters"
    )
    document: AnnouncementDocument
    form: str
    accession_number: str
    source_url: str


class AnnouncementsMeta(_Documented):
    limit: int
    offset: int
    has_more: bool


class AnnouncementsResponse(_Documented):
    data: list[AnnouncementItem]
    meta: AnnouncementsMeta
    notes: list[str]
    resolved: Resolved | None = None


# ---- G-1 knowledge graph (docs/contracts/graph.md) ------------------------------------------


class KnowledgeGraphCitation(_Documented):
    form: str | None
    filed_date: str | None
    accession_number: str | None
    url: str | None = Field(description="The filing's sec.gov/Archives index page")
    other: str | None = None


class KnowledgeGraphSpan(_Documented):
    from_: str | None = Field(..., alias="from")
    to: str | None
    citation_from: KnowledgeGraphCitation | None
    citation_to: KnowledgeGraphCitation | None
    to_basis: str | None = Field(
        description="filing, no_longer_subject, two_years_without_filing, not_reported, "
        "not_on_two_covers (a 12(b) class two consecutive covers omit) or "
        "fifteen_months_without_report (a 12(b) class whose issuer filed no 10-K or 10-Q for 15 "
        "months); null while in force"
    )
    from_basis: str | None = Field(
        description="filing (a filing shows the start) or first_loaded (in the first filing held, "
        "so the true start may be earlier); null when from is null"
    )
    ended_on: str | None = Field(
        None,
        description="the end date a filing states (an effective or meeting date) when it is "
        "earlier than `to`, the day the filings first showed the end; null otherwise",
    )
    last_listed: str | None = Field(
        None,
        description="issues from 12(b) covers only: the filed date of the last cover that listed "
        "the class",
    )
    exchange: str | None = Field(
        None,
        description="listed_on from 12(b) covers only: the exchange as the covers tagged it during "
        "this run (one edge per MIC, so a renamed venue shows its names over time)",
    )
    symbol: str | None = Field(
        None,
        description="listed_on from 12(b) covers only: the class's symbol on that run's covers",
    )


class KnowledgeGraphNode(_Documented):
    id: str = Field(description="kind:key, e.g. company:0000320193 or person:0001214156")
    kind: str
    label: str
    attrs: dict[str, Any]
    edge_count: int | None = Field(None, description="Edges of this node in this response")


class KnowledgeGraphEdge(_Documented):
    id: str
    kind: str
    source: str
    target: str
    since: str | None
    until: str | None
    last_seen: str | None
    attrs: dict[str, Any]
    citation: KnowledgeGraphCitation
    derived: bool
    point_in_time: bool | None = None
    spans: list[KnowledgeGraphSpan] | None = None


class KnowledgeGraphCounts(_Documented):
    nodes_by_kind: dict[str, int]
    edges_by_kind: dict[str, int]
    omitted_nodes_by_kind: dict[str, int]


class KnowledgeGraphNeighborhoodResponse(_Documented):
    center: str
    depth: int
    as_of: str | None
    history: bool = False
    coverage: dict[str, dict[str, str | None]] | None = Field(
        None,
        description="History mode: where each edge kind's history starts (from: a period for 13F "
        "and N-PORT, with from_filed, the first filed date loaded; for issues, the first 10-K or "
        "10-Q cover, or Form 25, held)",
    )
    nodes: list[KnowledgeGraphNode]
    edges: list[KnowledgeGraphEdge]
    truncated: bool
    counts: KnowledgeGraphCounts
    kept_by: dict[str, str]
    complete_from: dict[str, str | None] | None = Field(
        None,
        description="History mode: for each capped kind (kept_by), the date from which history "
        "holds every edge of that kind in force; null when it may miss edges at any date, today "
        "included. Where it may miss edges, use the as_of response",
    )
    ordering: str
    notes: list[str]


class KnowledgeGraphPath(_Documented):
    nodes: list[KnowledgeGraphNode]
    edges: list[KnowledgeGraphEdge]


class KnowledgeGraphPathResponse(_Documented):
    from_: str = Field(..., alias="from")
    to: str
    as_of: str
    max_hops: int
    found: bool
    complete: bool
    searched_hops: int = Field(description="Hops ruled in or out before the search ended")
    paths: list[KnowledgeGraphPath]
    notes: list[str]


class KnowledgeGraphNodesMeta(_Documented):
    limit: int


class KnowledgeGraphNodesResponse(_Documented):
    data: list[KnowledgeGraphNode]
    meta: KnowledgeGraphNodesMeta
