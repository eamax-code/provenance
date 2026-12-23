#!/usr/bin/env python
"""Read every subscription that has not ended back from the payment provider and apply it to the
account's keys (QA F-028): corrects a webhook that was lost, or two that were applied in the
wrong order. The scheduler runs the same once a day (app/jobs/poll_sec.maybe_purge); this script
runs it now, for an operator. Prints counts only; exits 2 while billing is off, 1 if any read
failed.

Usage: python scripts/billing_reconcile.py
"""

from __future__ import annotations

import sys

from _bootstrap import bootstrap

from app.services.billing import get_provider
from app.services.billing.service import reconcile


def main() -> int:
    settings, Session = bootstrap()
    provider = get_provider(settings)
    if provider is None:
        print("billing is off: " + (settings.billing_problem() or "BILLING_PROVIDER is none"))
        return 2
    db = Session()
    try:
        counts = reconcile(db, settings, provider)
    finally:
        db.close()
    print(" ".join(f"{k}={v}" for k, v in counts.items()))
    return 1 if counts["failed"] else 0


if __name__ == "__main__":
    sys.exit(main())
