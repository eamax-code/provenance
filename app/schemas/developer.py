from __future__ import annotations

from datetime import date, datetime
from uuid import UUID

from pydantic import BaseModel, EmailStr, Field

from app.core.config import PLAN_NAMES
from app.schemas.common import ORMModel


class ApiKeyCreate(BaseModel):
    owner_email: EmailStr
    plan: str = Field(default="free", pattern="^(" + "|".join(PLAN_NAMES) + ")$")
    label: str | None = Field(default=None, max_length=100)


class ApiKeyOut(ORMModel):
    id: UUID
    owner_email: str
    plan: str
    label: str | None
    is_active: bool
    created_at: datetime
    last_used_at: datetime | None
    revoked_at: datetime | None


UI_THEMES = ("dark", "light", "ledger", "terminal")


class ProfileOut(BaseModel):
    key_id: UUID = Field(description="The key's public id (never any part of the secret).")
    label: str | None
    plan: str
    ui_theme: str = Field(description="The reader's theme in chat and the Explorer.")


class ProfileUpdate(BaseModel):
    ui_theme: str = Field(pattern="^(" + "|".join(UI_THEMES) + ")$")


class ApiKeyCreated(ApiKeyOut):
    api_key: str = Field(description="Shown exactly once. Store it securely.")


class ApiKeyList(BaseModel):
    data: list[ApiKeyOut]


class PlanInfo(BaseModel):
    plan: str
    rate_limit_per_minute: int
    monthly_request_quota: int
    monthly_requests_used: int
    max_export_rows: int
    max_watches: int
    watched_companies_used: int
    max_active_watches: int
    active_watches_used: int


class UsageDay(BaseModel):
    day: date
    requests: int
    errors: int


class UsageOut(BaseModel):
    from_: datetime = Field(alias="from")
    to: datetime
    total_requests: int
    successful_requests: int
    error_requests: int
    requests_by_route: dict[str, int]
    export_rows: int
    export_bytes: int
    response_bytes: int
    daily: list[UsageDay] = Field(
        default_factory=list, description="Requests and errors per UTC day in the window"
    )
    plan: PlanInfo

    model_config = {"populate_by_name": True}
