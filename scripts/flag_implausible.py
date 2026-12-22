#!/usr/bin/env python
"""F-001 (QA, 22 Dec): flag weighted share counts 1,000 or 1,000,000 times below the same filing's
cover count, which its EPS and net income corroborate (app/services/implausible.py, rule S).

    python scripts/flag_implausible.py --dry-run --record found.jsonl   # count, store nothing
    python scripts/flag_implausible.py --record found.jsonl             # set unit_doubtful
    python scripts/flag_implausible.py --rollback found.jsonl           # put back each prior status

Values are never changed. The record holds each flagged fact's id and prior status (and its CIK,
metric and period), so the rollback is exact. The company ingest applies the same check.
"""

from __future__ import annotations

import argparse
import json
import sys
import uuid
from collections import Counter

from _bootstrap import bootstrap
from sqlalchemy import update

from app.db.models import FinancialFact
from app.services import implausible


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--record", help="every flagged fact, for the rollback (JSON lines)")
    ap.add_argument("--rollback", help="a record written by an earlier run")
    args = ap.parse_args()
    _, Session = bootstrap()
    db = Session()
    if args.rollback:
        rows = [json.loads(line) for line in open(args.rollback)]
        for r in rows:
            db.execute(update(FinancialFact).where(FinancialFact.id == uuid.UUID(r["id"]))
                       .values(quality_status=r["was"]))  # fmt: skip
        db.commit()
        print(json.dumps({"rolled_back": len(rows)}))
        return 0
    found = [f for f in implausible.find(db) if f["was"] in ("ok", "partial")]
    if args.record:
        with open(args.record, "w") as fh:
            for f in found:
                fh.write(json.dumps({k: f[k] for k in ("id", "cik", "metric", "period_end",
                                                        "rule", "was")}) + "\n")  # fmt: skip
    stats = Counter(f"{f['rule']}: {f['metric']}" for f in found)
    stats["companies"] = len({f["cik"] for f in found})
    if not args.dry_run:
        stats["changed"] = implausible.apply(db, found=found)
        db.commit()
    print(json.dumps(dict(stats)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
