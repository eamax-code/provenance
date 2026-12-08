#!/usr/bin/env python
"""P2-16: the class of securities each Form 25 or 25-NSE removes from listing, read through the
SEC client (docs/contracts/form25.md).

  python scripts/load_form25.py --dry-run --out rows.jsonl   # read and classify, store nothing
  python scripts/load_form25.py --record report.json         # store every notice not stored yet

Each notice's document is read once (cached documents cost no request); the description is kept
as filed and the classes read from it by rules. It stops cleanly below 10 GB of free disk and
resumes where it stopped. Rollback: DELETE FROM form25_notices (or the accessions in --record).
"""

from __future__ import annotations

import argparse
import collections
import json

from _bootstrap import bootstrap

from app.services import form25
from app.services.sec_client import SecClient


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--limit", type=int, default=None)
    ap.add_argument("--out", default=None, help="with --dry-run: write the rows here (JSONL)")
    ap.add_argument("--record", default=None, help="counts and the accessions written (JSON)")
    args = ap.parse_args()
    settings, Session = bootstrap()
    db = Session()
    sec = SecClient(settings)
    stats = form25.load(db, sec, write=not args.dry_run, limit=args.limit,
                        disk_path=settings.sec_cache_dir)  # fmt: skip
    rows = stats.pop("rows") or []
    if args.dry_run:
        kinds = collections.Counter("+".join(r["classes"]) or f"none:{r['reason']}" for r in rows)
        stats["classes"] = dict(kinds.most_common())
        if args.out:
            with open(args.out, "w") as f:
                for r in rows:
                    f.write(json.dumps(r, default=str) + "\n")
    if args.record:
        with open(args.record, "w") as f:
            json.dump(stats, f, indent=1, default=str)
    print(json.dumps(stats, default=str), flush=True)
    sec.close()
    db.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
