#!/usr/bin/env python
"""Q-05: load the SEC's quarterly Form N-PORT data sets (the last four by default): fund metadata
and the equity holdings that map to a company here (docs/plan-nport.md). ZIPs come through
SecClient (8 requests a second or fewer, cached in SEC_BULK_DIR/nport, stopping on 403 or 429)
and are read in place (nothing is unzipped). Each quarter is committed on its own; the run stops
before a quarter when the disk has less than --min-free-gb free.

  python scripts/load_nport.py --dry-run --out nport_dry.json   # count, store nothing
  python scripts/load_nport.py                                  # store
"""

from __future__ import annotations

import argparse
import json
import sys
from datetime import date
from pathlib import Path

from _bootstrap import bootstrap

from app.services import nport
from app.services.sec_client import SecClient, SecClientError


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--quarters", help="comma-separated, e.g. 2025q4,2026q1 (default: last four)")
    ap.add_argument("--min-free-gb", type=float, default=8.0)
    ap.add_argument("--out", help="write the per-quarter counts and unmatched samples (JSON)")
    args = ap.parse_args()
    settings, Session = bootstrap()
    db = Session()
    sec = SecClient(settings)
    folder = Path(settings.sec_bulk_dir) / "nport"
    folder.mkdir(parents=True, exist_ok=True)
    quarters = args.quarters.split(",") if args.quarters else nport.last_quarters(date.today())
    matcher = nport.Matcher(db)
    report = {"quarters": quarters, "write": not args.dry_run, "files": []}
    try:
        for q in quarters:
            free = nport.free_gb(folder)
            if free < args.min_free_gb:
                report["stopped"] = f"{free:.1f} GiB free before {q} (minimum {args.min_free_gb})"
                break
            path, published = nport.fetch(sec, q, folder)
            unmatched: list = []
            got = nport.load_quarter(db, path, published, matcher, write=not args.dry_run,
                                     unmatched=unmatched)  # fmt: skip
            if not args.dry_run:
                db.commit()
            got["free_gb_before"] = round(free, 1)
            got["unmatched_sample"] = unmatched[:5]
            report["files"].append(got)
            print(json.dumps({k: v for k, v in got.items() if k != "unmatched_sample"}),
                  file=sys.stderr)  # fmt: skip
    except SecClientError as e:
        report["stopped"] = f"SEC: {e}"  # 403/429: stop, rerun later (cached)
        db.rollback()
    sec.close()
    keys = ("filings", "holdings", "equities", "matched", "estimated_bytes")
    total = {k: sum(f.get(k, 0) for f in report["files"]) for k in keys}
    report["total"] = total
    if args.out:
        Path(args.out).write_text(json.dumps(report, indent=1, default=str))
    print(json.dumps({**total, "stopped": report.get("stopped"), "write": not args.dry_run},
                     indent=1))  # fmt: skip
    db.close()
    return 1 if report.get("stopped") else 0


if __name__ == "__main__":
    sys.exit(main())
