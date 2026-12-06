#!/usr/bin/env python
"""NP-1/NP-2: load the IRS exempt-organization files or the CRA List of charities from the
cache (expert_nonprofits_us_ca.md §7.4). --fetch downloads first (official hosts only, one
file at a time, stopping on 403 or 429). A dry run reads the cache only: no database at all.

  python scripts/load_nonprofits.py --source irs_bmf --fetch --dry-run --out sample.jsonl
  python scripts/load_nonprofits.py --source cra --years 2023,2024 --dry-run --limit 1000
  python scripts/load_nonprofits.py --source irs_revocations          # store
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.services import nonprofits_cra, nonprofits_irs  # noqa: E402
from app.services.nonprofits_common import DownloadStopped, make_client  # noqa: E402

SOURCES = (*nonprofits_irs.SOURCES, "cra")


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--source", required=True, choices=SOURCES)
    ap.add_argument("--dry-run", action="store_true", help="read and count; store nothing")
    ap.add_argument("--out", help="write the seeded random sample here (JSONL)")
    ap.add_argument("--report", help="write the counts here (JSON)")
    ap.add_argument("--limit", type=int, help="IRS: rows read in all; CRA: rows read per file")
    ap.add_argument("--years", help="CRA: comma-separated FPE years (default 2013-2025)")
    ap.add_argument("--sample-size", type=int, default=30)
    ap.add_argument("--seed", type=int, default=20261206)
    ap.add_argument("--fetch", action="store_true", help="download (conditional GET) first")
    ap.add_argument(
        "--cache-dir",
        default=os.environ.get("NONPROFIT_CACHE_DIR", ".sec_bulk/nonprofits"),
        help="where the bulk files are kept (outside git; env NONPROFIT_CACHE_DIR)",
    )
    args = ap.parse_args()
    cache = Path(args.cache_dir)
    years = [int(y) for y in args.years.split(",")] if args.years else None

    if args.fetch:
        client = make_client()
        try:
            if args.source == "cra":
                nonprofits_cra.fetch(client, cache, years)
            else:
                nonprofits_irs.fetch(client, cache, args.source)
        except DownloadStopped as e:
            print(f"download stopped: {e}", file=sys.stderr)  # 403/429: rerun later
            return 1
        finally:
            client.close()

    db = None
    if not args.dry_run:
        sys.path.insert(0, str(ROOT / "scripts"))
        from _bootstrap import bootstrap

        _settings, Session = bootstrap()
        db = Session()
    kw = {
        "dry_run": args.dry_run,
        "limit": args.limit,
        "sample_size": args.sample_size,
        "seed": args.seed,
    }
    try:
        if args.source == "cra":
            got = nonprofits_cra.load(db, cache, years, **kw)
        else:
            got = nonprofits_irs.load(db, cache, args.source, **kw)
        if db is not None:
            db.commit()
    except Exception:
        if db is not None:
            db.rollback()
        raise
    finally:
        if db is not None:
            db.close()

    sample = got.pop("sample")
    if args.out:
        with open(args.out, "w") as fh:
            for rec in sample:
                fh.write(json.dumps(rec, ensure_ascii=False, sort_keys=True) + "\n")
    if args.report:
        Path(args.report).write_text(json.dumps(got, indent=1, default=str))
    print(json.dumps({"source": got["source"], "write": got["write"], **got["stats"]}, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())
