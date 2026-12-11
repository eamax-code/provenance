#!/usr/bin/env python
"""G-1d: fill insider_filings.not_subject_sec16 (the "no longer subject to Section 16" box) on the
Form 3, 4 and 5 rows loaded before the column existed, from the SEC's quarterly insider data sets.
New quarters carry the box already: the daily connections job loads them with it.

  python scripts/backfill_sec16_box.py                 # the data sets already on disk
  python scripts/backfill_sec16_box.py --download      # fetch each data set first (the server)
  python scripts/backfill_sec16_box.py --xml-cache     # also rows read from XML, from the cache
  python scripts/backfill_sec16_box.py --from-file deploy/data/sec16_box_xml.csv   # the server

With --download each quarter already loaded (insider_datasets) is downloaded in turn, one at a time
through SecClient (its fair-access pacing and halt file), into SEC_BULK_DIR/insiders, then
applied. Prints one JSON line per data set and a total.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from _bootstrap import bootstrap
from sqlalchemy import func, select

from app.db.models import InsiderDataset, InsiderFiling
from app.services import insiders


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--download", action="store_true", help="fetch each data set first")
    parser.add_argument("--xml-cache", action="store_true",
                        help="also fill rows read from a filing's XML, from the SEC cache on "
                        "disk only (never a request)")  # fmt: skip
    parser.add_argument("--from-file", default=None,
                        help="apply a file of XML-read values (deploy/data/sec16_box_xml.csv) "
                        "instead of reading data sets")  # fmt: skip
    parser.add_argument("--dir", default=None, help="the data sets' folder (default "
                        "SEC_BULK_DIR/insiders)")  # fmt: skip
    args = parser.parse_args()
    settings, Session = bootstrap()
    folder = Path(args.dir or Path(settings.sec_bulk_dir) / "insiders")
    folder.mkdir(parents=True, exist_ok=True)
    db = Session()
    try:
        if args.from_file:
            try:
                print(json.dumps(insiders.apply_sec16_box_file(db, Path(args.from_file))))
            except insiders.BoxFileError as exc:
                print(f"refused: {exc}", file=sys.stderr)
                return 1
            return 0
        loaded = set(db.scalars(select(InsiderDataset.quarter)))  # only these hold rows
        if args.download:
            from app.services.sec_client import SecClient

            sec = SecClient(settings)
            for q, url in insiders.discover_datasets(sec).items():
                if q in loaded:
                    sec.download_file(url, folder / f"{q}_form345.zip")
        if args.xml_cache:
            from app.services.sec_client import SecClient

            print(json.dumps(insiders.apply_sec16_box_from_cache(db, SecClient(settings))),
                  flush=True)  # fmt: skip
        for path in sorted(folder.glob("*_form345.zip")):
            if path.name.split("_")[0] not in loaded:
                continue  # a quarter never loaded holds no rows to fill
            print(json.dumps(insiders.apply_sec16_box(db, path)), flush=True)
        known = db.scalar(select(func.count()).where(InsiderFiling.not_subject_sec16.is_not(None)))
        ticked = db.scalar(select(func.count()).where(InsiderFiling.not_subject_sec16.is_(True)))
        total = db.scalar(select(func.count()).select_from(InsiderFiling))
        print(json.dumps({"owner_rows": total, "box_read": known, "box_ticked": ticked}))
        return 0
    finally:
        db.close()


if __name__ == "__main__":
    sys.exit(main())
