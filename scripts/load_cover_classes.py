#!/usr/bin/env python
"""P-01b: read the share classes on the cover of each company's latest 10-K or 10-Q (15 months)
into cover_share_classes, from the filing's own cover report, through SecClient (cached, fair
access; set SEC_MAX_REQUESTS_PER_SECOND=2 for the full run). Stops on the first 403 or 429.

  python scripts/load_cover_classes.py --dry-run --out covers.jsonl   # read, store nothing
  python scripts/load_cover_classes.py                                # store (from the cache)
"""

from __future__ import annotations

import argparse
import json
import sys
from collections import Counter

from _bootstrap import bootstrap

from app.services import cover_classes
from app.services.sec_client import SecClient, SecClientError


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--out", help="every cover read (JSON lines)")
    ap.add_argument("--limit", type=int, default=None)
    ap.add_argument("--cik", action="append", help="only these companies (repeatable)")
    args = ap.parse_args()
    settings, Session = bootstrap()
    db = Session()
    sec = SecClient(settings)
    todo = cover_classes.latest_periodic(db, ciks=args.cik)[: args.limit]
    stats: Counter = Counter(companies=len(todo))
    out = open(args.out, "w") if args.out else None
    try:
        for n, (cik, acc, form, filed) in enumerate(todo, 1):
            got = cover_classes.read(sec, cik, acc)
            if got is None:
                stats["unreadable"] += 1
                continue
            k = cover_classes.classes_of(got)
            stats[f"classes_{min(k, 4)}{'+' if k >= 4 else ''}"] += 1
            if got["undimensioned"] is not None and k >= 2:
                stats["total_beside_classes"] += 1
            if out:
                out.write(
                    json.dumps(
                        {
                            "cik": cik,
                            "accession": acc,
                            "form": form,
                            "classes": k,
                            "members": {m: str(v) for m, v in got["members"].items()},
                            "undimensioned": str(got["undimensioned"]),
                        }
                    )
                    + "\n"
                )
            if not args.dry_run:
                cover_classes.store(db, cik, acc, form, filed, got)
                if n % 200 == 0:
                    db.commit()
    except SecClientError as e:
        stats["stopped"] = 1
        print(f"stopped: {e}", file=sys.stderr)  # 403/429: stop and report, rerun later (cached)
    if not args.dry_run:
        db.commit()
    if out:
        out.close()
    sec.close()
    print(json.dumps({**stats, "write": not args.dry_run}, indent=1))
    db.close()
    return 1 if stats["stopped"] else 0


if __name__ == "__main__":
    sys.exit(main())
