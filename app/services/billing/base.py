"""The billing provider interface: what the service needs from Stripe or Polar, and the provider-
neutral shapes their answers are turned into. Nothing here holds or logs a secret."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Literal, Protocol

INTERVALS = ("monthly", "yearly")
# subscription statuses, normalised across providers
ENTITLED_STATUSES = frozenset({"active", "trialing"})
GRACE_STATUSES = frozenset({"past_due", "unpaid"})

EventKind = Literal[
    "checkout_completed", "subscription", "payment_succeeded", "payment_failed", "ignored"
]


class BillingError(Exception):
    """Base class; the message is safe to log (never a secret, never a raw provider body)."""


class ProviderError(BillingError):
    """The provider did not answer, or answered with an error."""


class WebhookInvalid(BillingError):
    """A webhook whose signature, timestamp or body does not verify."""


@dataclass(frozen=True)
class CheckoutRequest:
    account_id: str
    email: str
    customer_id: str | None  # the provider's, when the account already has one
    price_id: str
    coupon_id: str | None  # the launch offer, only when the account is eligible
    launch_offer: bool
    success_url: str
    cancel_url: str


@dataclass(frozen=True)
class CheckoutSession:
    session_id: str
    url: str  # the provider's own host only (safe_https_url)
    expires_at: datetime


@dataclass(frozen=True)
class SubscriptionState:
    subscription_id: str
    customer_id: str | None
    account_id: str | None  # from the metadata our server set at checkout
    price_id: str | None
    status: str
    current_period_end: datetime | None
    cancel_at_period_end: bool
    launch_offer: bool  # a launch coupon or discount is on it
    launch_offer_ends_at: datetime | None
    started_at: datetime | None = None


@dataclass(frozen=True)
class WebhookEvent:
    event_id: str
    event_type: str  # the provider's own name
    created: datetime
    kind: EventKind
    account_id: str | None = None
    customer_id: str | None = None
    subscription_id: str | None = None
    subscription: SubscriptionState | None = None
    checkout_id: str | None = None  # checkout_completed: the session it completes


class Provider(Protocol):
    name: str

    def create_customer(self, account_id: str, email: str) -> str | None:
        """The provider's customer for a new account, made before its first checkout so every
        checkout and subscription of the account share one customer; None where the provider
        keys customers by our account id itself (Polar's external id)."""

    def create_checkout(self, req: CheckoutRequest) -> CheckoutSession:
        """A hosted checkout on the provider's own domain."""

    def expire_checkout(self, session_id: str) -> None:
        """Close an open checkout so it can no longer be paid (ProviderError if it cannot)."""

    def checkout_status(self, session_id: str) -> str:
        """ "open", "complete" or "expired", as the provider has it now (QA F-030)."""

    def create_portal(self, customer_id: str, return_url: str) -> str:
        """A hosted billing-portal URL for the customer."""

    def verify_webhook(self, body: bytes, headers: Mapping[str, str]) -> tuple[dict, str]:
        """The event payload and its delivery id, or WebhookInvalid."""

    def parse_event(self, payload: dict, delivery_id: str) -> WebhookEvent: ...

    def fetch_subscription(self, subscription_id: str) -> SubscriptionState:
        """The subscription as the provider has it now: every subscription or invoice event is
        only a trigger to read this (QA F-017: events of one second arrive in any order)."""


def from_unix(value) -> datetime | None:
    if value in (None, ""):
        return None
    try:
        return datetime.fromtimestamp(int(value), UTC)
    except (TypeError, ValueError, OverflowError):
        return None


def from_iso(value) -> datetime | None:
    if not isinstance(value, str) or not value:
        return None
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=UTC)


def safe_https_url(url: object, hosts: tuple[str, ...]) -> str:
    """The provider's URL, only if it is https on one of its own hosts: a checkout or portal link
    is never sent to a browser pointing anywhere else."""
    from urllib.parse import urlsplit

    if not isinstance(url, str):
        raise ProviderError("the provider returned no URL")
    parts = urlsplit(url)
    host = (parts.hostname or "").lower()
    if parts.scheme != "https" or parts.username or parts.password or host not in hosts:
        raise ProviderError("the provider returned a URL off its own hosts")
    return url
