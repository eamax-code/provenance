from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field

from app.services.billing.catalog import SELLABLE

RETURN_PATH = r"^/(account|plans|oauth)(/[A-Za-z0-9_\-]+)*/?$"


class CheckoutIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    plan: str = Field(
        pattern="^(" + "|".join(SELLABLE) + ")$",
        description="A paid plan sold by checkout; Enterprise is by contract",
    )
    interval: str = Field(default="monthly", pattern="^(monthly|yearly)$")
    return_path: str | None = Field(
        default=None,
        max_length=100,
        pattern=RETURN_PATH,
        description="Where the provider sends the browser back: a path on this site under "
        "/account/, /plans/ or /oauth/ (default /account/). Never another site.",
    )


class PortalIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    return_path: str | None = Field(default=None, max_length=100, pattern=RETURN_PATH)


class BillingUrl(BaseModel):
    model_config = ConfigDict(extra="forbid")

    url: str = Field(description="The provider's hosted page (checkout or billing portal)")


class BillingOut(BaseModel):
    model_config = ConfigDict(extra="forbid")

    provider: str = Field(description="stripe or polar")
    plan: str = Field(description="The plan the account's keys are on through billing")
    interval: str | None = Field(description="monthly or yearly; null on Free")
    status: str = Field(description="The subscription's status, or none")
    renews_at: datetime | None = Field(description="The next renewal; null when it will not renew")
    current_period_end: datetime | None
    cancel_at_period_end: bool
    grace_until: datetime | None = Field(
        description="After a failed payment, the plan is kept until then, then Free"
    )
    launch_offer: bool = Field(description="The subscription has the launch price")
    launch_offer_ends_at: datetime | None = Field(description="When the launch price ends")
    launch_offer_available: bool = Field(description="A new monthly subscription would get it")
    launch_offer_plans: list[str] = Field(
        description="The plans a new monthly subscription would get the launch price on"
    )
    can_manage: bool = Field(description="The billing portal can be opened")


class WebhookAck(BaseModel):
    model_config = ConfigDict(extra="forbid")

    received: bool = True
    duplicate: bool = False
