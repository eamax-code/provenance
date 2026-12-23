#!/usr/bin/env python
"""F-038 (PM, 23 Dec): load the leadership builder's tables.

    python scripts/leadership_withheld_tables.py texts DIR    # item 5.02 texts from fetched 8-Ks
    python scripts/leadership_withheld_tables.py seed         # the reviewed CSV into the table
    python scripts/leadership_withheld_tables.py refresh      # the nightly refresh, by hand
    python scripts/leadership_withheld_tables.py threshold --share 0.10 --min 3   # alone
    python scripts/leadership_withheld_tables.py fetch [--cap 300]   # missing 5.02 texts, SEC

texts: every CIK_ACCESSION.html in DIR whose filing is an 8-K with item 5.02 gets its item 5.02 text
in leadership_8k_text (source "local-read"); existing rows stay. No SEC request is made.
seed: app/data/leadership_withheld.csv replaces the table's rows; the refresh counts new 8-Ks from
its data date (7 Dec 2026). threshold: the refresh's no-text refusal threshold, changed alone (the
rows untouched): a share of new 8-Ks without text, and the minimum count before it applies.
fetch (F-061): reads from SEC the item 5.02 text of each 8-K the builder would examine that no
source holds (one serial reader, --cap reads at most, stops on a 403); run once after go-live for
the days between the dump and go-live (runbook), and nightly inside the refresh.
"""

from __future__ import annotations

import argparse
import html
import json
import os
import re
import sys
from datetime import UTC, datetime

from _bootstrap import bootstrap
from sqlalchemy import select

from app.db.models import Filing, Leadership8kText
from app.services import leadership_withheld as W
from app.services.announcements import item_text


def load_texts(db, folder: str) -> dict:
    now, stats = datetime.now(UTC), {"files": 0, "added": 0, "not_502": 0, "no_item_text": 0}
    have = set(db.scalars(select(Leadership8kText.accession_number)))
    for name in sorted(os.listdir(folder)):
        m = re.fullmatch(r"(\d{10})_(\d{10}-\d{2}-\d{6})\.html", name)
        if not m:
            continue
        stats["files"] += 1
        cik, acc = m.groups()
        if acc in have:
            continue
        f = db.scalar(select(Filing).where(Filing.accession_number == acc))
        if f is None or f.form_type not in ("8-K", "8-K/A") or "5.02" not in (f.items or ""):
            stats["not_502"] += 1
            continue
        raw = open(os.path.join(folder, name), errors="ignore").read()
        raw = re.sub(r"(?is)<(script|style).*?</\1>", " ", raw)
        t = item_text(html.unescape(re.sub(r"<[^>]+>", " ", raw)), "5.02")
        if not t:
            stats["no_item_text"] += 1
            continue
        db.add(Leadership8kText(accession_number=acc, item="5.02", cik=cik, text=t,
                                source="local-read", fetched_at=now))  # fmt: skip
        have.add(acc)
        stats["added"] += 1
    db.commit()
    return stats


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("action", choices=("texts", "seed", "refresh", "threshold", "fetch"))
    ap.add_argument("--cap", type=int, default=W.FETCH_CAP)
    ap.add_argument("folder", nargs="?")
    ap.add_argument("--share", type=float)
    ap.add_argument("--min", type=int)
    args = ap.parse_args()
    settings, Session = bootstrap()
    db = Session()
    if args.action == "texts":
        print(json.dumps(load_texts(db, args.folder)))
    elif args.action == "seed":
        n = W.seed(db, datetime.now(UTC))
        db.commit()
        print(json.dumps({"seeded": n, "data_through": W.SEED_DATA_DATE}))
    elif args.action == "fetch":
        from app.services.sec_client import SecClient

        sec = SecClient(settings)
        try:
            print(json.dumps(W.fetch_missing_texts(db, sec, datetime.now(UTC).date(), args.cap)))
        finally:
            sec.close()
    elif args.action == "threshold":
        th = W.set_threshold(db, datetime.now(UTC), args.share, args.min)
        db.commit()
        print(json.dumps({"threshold": th}))
    else:
        out = W.refresh(db, datetime.now(UTC))
        db.commit() if out["applied"] else db.rollback()
        print(json.dumps(out))
    return 0


if __name__ == "__main__":
    sys.exit(main())
