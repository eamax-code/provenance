"""Billing, provider-agnostic (payments stage 1, 22 Dec 2026). Not live at launch, ready to be.

`get_provider` gives the configured provider (Stripe, the primary; Polar, a merchant of record, the
fallback) or None when billing is off: nothing configured means every billing endpoint answers
503 billing_not_enabled. The service module turns signed provider events into the plan on the
account's API keys. See docs/contracts/billing.md.
"""

from __future__ import annotations

import httpx

from app.core.config import Settings

from .base import (
    BillingError,
    CheckoutRequest,
    Provider,
    ProviderError,
    SubscriptionState,
    WebhookEvent,
    WebhookInvalid,
)


def get_provider(settings: Settings, http: httpx.Client | None = None) -> Provider | None:
    if not settings.billing_enabled:
        return None
    if settings.billing_provider == "stripe":
        from .stripe import StripeProvider

        return StripeProvider(settings, http)
    from .polar import PolarProvider

    return PolarProvider(settings, http)


__all__ = [
    "BillingError",
    "CheckoutRequest",
    "Provider",
    "ProviderError",
    "SubscriptionState",
    "WebhookEvent",
    "WebhookInvalid",
    "get_provider",
]
