from __future__ import annotations

import json
from datetime import date, datetime

from pydantic import BaseModel, Field, field_validator

from app.schemas.common import ORMModel, PageMeta


class MarketOut(ORMModel):
    mic: str
    operating_mic: str | None
    name: str
    country: str
    region: str
    source: str
    is_active: bool
    instruments_listed: int = 0
    instruments_delisted: int = 0
    last_seen_at: datetime | None = None


class MarketList(BaseModel):
    data: list[MarketOut]
    notes: list[str]


class IssuerOut(ORMModel):
    lei: str | None
    legal_name: str
    country: str | None
    jurisdiction: str | None
    registration_status: str | None
    source: str
    updated_at: datetime


class InstrumentOut(ORMModel):
    isin: str | None
    listing_key: str
    mic: str
    issuer_name: str
    issuer_lei: str | None
    symbol: str | None
    short_name: str | None
    cfi_code: str | None
    instrument_type: str
    currency: str | None
    admission_requested_date: date | None
    admission_approved_date: date | None
    issuer_requested: bool | None = Field(
        default=None,
        description="FIRDS IssrReq: admission requested by the issuer (a likely primary "
        "listing) rather than by the venue or a member; null where the source does not say",
    )
    first_trade_date: date | None
    termination_date: date | None
    status: str
    source: str
    source_published_at: datetime | None
    last_seen_at: datetime
    processed_at: datetime
    quality_status: str


class InstrumentList(BaseModel):
    data: list[InstrumentOut]
    meta: PageMeta
    notes: list[str] | None = Field(None, exclude_if=lambda v: v is None)  # e.g. not covered


class InstrumentDetail(BaseModel):
    isin: str
    listings: list[InstrumentOut]
    issuer: IssuerOut | None
    notes: list[str]


class ListingChangeSide(BaseModel):
    isin: str | None
    mic: str
    event_date: date | None


class ListingChange(BaseModel):
    """UX P1-12: this event and its partner are one change (docs/contracts/listing-changes.md)."""

    kind: str = Field(description="isin_changed | moved_venue")
    match: str = Field(description="isin | lei | name: what ties the two events to one issuer")
    derived: bool = True
    from_: ListingChangeSide = Field(alias="from", description="The delisted line")
    to: ListingChangeSide = Field(description="The new line")

    model_config = {"populate_by_name": True, "serialize_by_alias": True}


class ListingEventOut(ORMModel):
    isin: str | None
    listing_key: str
    symbol: str | None
    mic: str
    issuer_name: str
    event_type: str = Field(
        description="new_listing | ipo | delisting | modified | suspended | reinstated"
    )
    event_date: date | None
    source: str
    details: dict | None = None
    quality_status: str
    change: ListingChange | None = Field(
        None, description="A delisting and a new listing of one issuer a few days apart (P1-12)"
    )

    @field_validator("details", mode="before")
    @classmethod
    def _parse_details(cls, value):
        if isinstance(value, str):
            try:
                return json.loads(value)
            except ValueError:
                return None
        return value


class ListingEventList(BaseModel):
    data: list[ListingEventOut]
    meta: PageMeta
    notes: list[str]


class IssuerDetail(BaseModel):
    issuer: IssuerOut
    listings: list[InstrumentOut]
    sec_cik: str | None = Field(
        default=None, description="The SEC filer this LEI is linked to (K-01), when matched"
    )
