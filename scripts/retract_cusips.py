#!/usr/bin/env python
"""Move placeholder CUSIP links (000000000 and the like, cusips.is_placeholder) from
issuer_cusips to issuer_cusip_rejects with the reason, then rebuild the managers' 13F statistics
so no output keeps them. A soft correction: the rows are kept, never hard-deleted.

  python scripts/retract_cusips.py --dry-run     # list what would move
  python scripts/retract_cusips.py               # move them and rebuild the statistics
"""

from __future__ import annotations

import argparse
import json
import sys

from _bootstrap import bootstrap

from app.services import cusips, fund_managers

REASON = "placeholder CUSIP (a box filled to say none), never a security's own"


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()
    _, Session = bootstrap()
    db = Session()
    rows = cusips.placeholders(db)
    found = [{"cik": r.cik, "method": r.method, "accession_number": r.accession_number,
              "placeholder": True} for r in rows]  # fmt: skip
    print(json.dumps({"links": found, "write": not args.dry_run}, default=str))
    if args.dry_run or not rows:
        db.close()
        return 0
    for r in rows:
        cusips.retract(db, r.cusip, REASON)
    db.commit()
    rc = fund_managers.after_load(db)
    db.close()
    return rc


if __name__ == "__main__":
    sys.exit(main())
