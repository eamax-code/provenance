#!/usr/bin/env python
"""Check the payment provider's catalog against app/core/plans.py before go-live (payments
stage 1): each BILLING_PRICE_* is the plan's price, billed monthly or yearly, in USD, and each
BILLING_LAUNCH_COUPON_* takes list minus launch price off for LAUNCH_MONTHS months.

Reads (never writes) the provider's prices and coupons with the configured key; prints ids and
plans only, never a key. Exit 0 when everything matches, 1 on a mismatch, 2 when billing is off
or the provider is Polar (not checked here yet: compare the products by hand).

Usage: python scripts/billing_catalog.py
"""

from __future__ import annotations

import sys

from _bootstrap import bootstrap

from app.services.billing import ProviderError
from app.services.billing.catalog import check_stripe_catalog


def main() -> int:
    settings, _ = bootstrap(check_schema=False)
    if not settings.billing_enabled:
        print("billing is off: " + (settings.billing_problem() or "BILLING_PROVIDER is none"))
        return 2
    if settings.billing_provider != "stripe":
        print("the catalog check covers Stripe only; check the Polar products by hand")
        return 2
    from app.services.billing.stripe import StripeProvider

    provider = StripeProvider(settings)
    try:
        problems = check_stripe_catalog(settings, provider.retrieve)
    except ProviderError as exc:
        print(f"could not read the catalog: {exc}")
        return 1
    for p in problems:
        print("MISMATCH " + p)
    print("catalog matches plans.py" if not problems else f"{len(problems)} mismatches")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
