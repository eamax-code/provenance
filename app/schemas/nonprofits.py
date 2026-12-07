"""NP-4 response models (DX-4): the documented 200 of each nonprofit route, drafted from real
responses and checked on a held-out sample (provenance-review/2026-12-07/np/models_check.txt).
_Documented forbids keys not declared here, so a new field fails the conformance test."""

from __future__ import annotations

from pydantic import Field

from app.schemas.fundamentals import NoteDetail, _Documented


class NpCitation(_Documented):
    text: str | None = Field(description="The source and release, as text")
    url: str | None = Field(description="A per-organization link, only once hand-checked")
    hand_checked: bool


class NpStatus(_Documented):
    value: str | None = Field(description="US: active | revoked | unknown; Canada: null")
    text: str
    as_of: str | None
    citation: NpCitation | None = None


class NpLocation(_Documented):
    city: str | None
    region: str | None
    postal_code: str | None
    country: str


class NpPageMeta(_Documented):
    limit: int
    offset: int
    has_more: bool
    next_offset: int | None


class NpSearchHit(_Documented):
    np_key: str = Field(description='"us:<EIN>" or "ca:<BN>"')
    country: str
    ein: str | None
    bn: str | None
    name: str
    city: str | None
    region: str | None
    status: NpStatus
    designation: str | None
    latest_year_with_financials: int | None


class NonprofitSearchResponse(_Documented):
    data: list[NpSearchHit]
    match: str = Field(
        "strict",
        description="strict | cut_name (the query runs past a name the IRS master file cuts "
        "short) | looser (short and stop words ignored); never mixed (NP-5c)",
    )
    meta: NpPageMeta
    notes: list[str]
    notes_detail: list[NoteDetail]


class NpClassification(_Documented):
    subsection: str | None
    classification: str | None
    foundation_code: str | None
    ntee_code: str | None
    deductibility_code: str | None
    ruling_year: int | None


class NpPub78(_Documented):
    listed: bool
    deductibility: str | None
    text: str | None
    citation: NpCitation | None


class NpEvent(_Documented):
    type: str
    effective_date: str | None
    posted_date: str | None
    citation: NpCitation


class NpBmfSummary(_Documented):
    label: str | None
    tax_period: str
    assets: float | None
    income: float | None
    revenue: float | None
    currency: str
    citation: NpCitation


class NpSecCompany(_Documented):
    cik: str
    name: str


class NpOtherName(_Documented):
    name: str = Field(description="As the source names it")
    source: str


class NonprofitUsProfile(_Documented):
    np_key: str
    country: str
    ein: str
    name: str
    location: NpLocation
    classification: NpClassification
    pub78: NpPub78
    status: NpStatus
    other_names: list[NpOtherName] = Field(
        default=[], description="NP-5c: fuller names other IRS files give a cut master-file name"
    )
    status_history: list[NpEvent]
    epostcard_years: list[int]
    bmf_summary: NpBmfSummary | None
    sec_company: NpSecCompany | None
    citation: NpCitation
    notes: list[str]
    notes_detail: list[NoteDetail]


class NpCode(_Documented):
    code: str | None
    label: str | None


class NpProgramArea(_Documented):
    code: str = Field(description="CRA program area code, as filed")
    pct: float | None = Field(description="Share of activity, percent, as filed")


class NpReturnYear(_Documented):
    period_end: str | None
    form_id: str | None
    directors_count: int | None
    program_areas: list[NpProgramArea]
    citation: NpCitation


class CharityProfile(_Documented):
    np_key: str
    country: str
    bn: str
    name: str
    operating_name: str | None
    location: NpLocation
    designation: NpCode
    category: NpCode
    sub_category: str | None
    status: NpStatus
    returns: list[NpReturnYear]
    sec_company: None = None
    citation: NpCitation
    attribution: str
    notes: list[str]
    notes_detail: list[NoteDetail]


class NpLineCheck(_Documented):
    lines_sum: float
    differs: bool


class NpLine(_Documented):
    line: str | None
    label: str | None
    concept: str | None
    value: float | None
    value_as_filed: str | None
    unit: str
    quality_status: str
    citation: NpCitation
    check: NpLineCheck | None = None


class NpInput(_Documented):
    line: str
    value: float


class NpDerived(_Documented):
    concept: str | None
    value: float | None
    value_as_filed: str | None
    unit: str
    quality_status: str
    citation: NpCitation
    derivation: str | None
    basis: str | None = None
    formula: str | None = None
    inputs: list[NpInput] | None = None


class NpBand(_Documented):
    range: str
    count: int | None


class NpBands(_Documented):
    full_time_positions: int | None
    bands: list[NpBand]
    part_time_count: int | None
    part_time_compensation: float | None
    total_compensation: float | None
    total_compensation_label: str


class NpGift(_Documented):
    recipient: str | None
    recipient_bn: str | None
    recipient_np_key: str | None
    associated: bool | None
    city: str | None
    region: str | None
    currency: str | None
    cash: float | None
    cash_as_filed: str | None
    non_cash: float | None
    non_cash_as_filed: str | None
    citation: NpCitation


class NpFinancialYear(_Documented):
    period_end: str
    lines: list[NpLine]
    derived: list[NpDerived]
    bands: NpBands | None
    gifts_to_qualified_donees: list[NpGift]


class CharityFinancials(_Documented):
    np_key: str
    bn: str
    name: str
    currency: str
    years: list[NpFinancialYear]
    attribution: str
    notes: list[str]
    notes_detail: list[NoteDetail]


class CharityStatus(_Documented):
    np_key: str
    bn: str
    status: NpStatus
    notes: list[str]
    notes_detail: list[NoteDetail]


class NpRevocation(_Documented):
    np_key: str
    ein: str | None
    name: str
    city: str | None
    region: str | None
    status: NpStatus
    type: str
    effective_date: str | None
    posted_date: str | None
    citation: NpCitation


class NonprofitRevocationsResponse(_Documented):
    data: list[NpRevocation]
    meta: NpPageMeta
    notes: list[str]
    notes_detail: list[NoteDetail]
