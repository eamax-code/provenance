#!/usr/bin/env python
"""Build the reviewed seed app/data/leadership_withheld.csv: the CEO, CFO and chair slots an 8-K
item 5.02 filed after the person's last titled Form 3/4/5 reports a change in
(app/services/leadership_withheld.build_rows, the same rule the nightly refresh runs).

    python scripts/build_leadership_withheld.py [--docs DIR] [--today YYYY-MM-DD] [--out PATH]

Reads only: the local database (leadership before any withhold; the item-5.02 8-Ks after each
slot's last titled form; their texts in filing_sections or leadership_8k_text) and, optionally, a
folder of fetched 8-Ks (CIK_ACCESSION.html). An 8-K with no text anywhere is counted and skipped,
never guessed. Writes the CSV sorted, so a rebuild on the same inputs is byte-identical.
"""

from __future__ import annotations

import argparse
import csv
import json
import sys
from datetime import date

from _bootstrap import bootstrap

from app.services import leadership_withheld as W


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--docs", default=None)
    ap.add_argument("--today", default=date.today().isoformat())
    ap.add_argument("--out", default=str(W.DATA))
    ap.add_argument("--since", default="2024-12-17", help="issuers with a Form 3/4/5 since")
    args = ap.parse_args()
    today = date.fromisoformat(args.today)
    _, Session = bootstrap()
    db = Session()
    rows, stats = W.build_rows(db, today, docs=args.docs, since=args.since)
    with open(args.out, "w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=W.FIELDS, lineterminator="\n")
        w.writeheader()
        w.writerows(rows)
    print(json.dumps(stats))
    return 0


if __name__ == "__main__":
    sys.exit(main())
