#!/usr/bin/env python
"""Add companies' older filings since a date from the submissions pages their `recent` block
leaves out (app/services/filings_history.py; PM, 14 Dec): every form but the issuance bulk
(filings_history.EXCLUDED_FORMS), stored as history (no notification, no event-feed item).

  python scripts/backfill_filing_history.py --ciks-file ciks.txt              # since 2021-01-01
  python scripts/backfill_filing_history.py --ciks-file ciks.txt --since 2022-01-01

One process, one SecClient (its fair-access pacing and halt file): run nothing else that reads
SEC alongside it. Prints one JSON line per company and a total; commits after each company, so a
stopped run keeps what it added and a rerun adds only the rest.
"""

from __future__ import annotations

import argparse
import json
import sys
from datetime import date
from pathlib import Path

from _bootstrap import bootstrap

from app.services import filings_history
from app.services.ingestion import finish_run, start_run
from app.services.sec_client import SecClient, SecClientError, normalize_cik


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--ciks-file", required=True, help="one CIK per line")
    parser.add_argument("--since", default="2021-01-01", help="the earliest filing date added")
    args = parser.parse_args()
    ciks = [normalize_cik(x) for x in Path(args.ciks_file).read_text().split() if x.strip()]
    since = date.fromisoformat(args.since)
    settings, Session = bootstrap()
    client = SecClient(settings)
    db = Session()
    run = start_run(db, source="sec:history_backfill")
    db.commit()
    total = {"companies": 0, "pages": 0, "inserted": 0, "updated": 0, "excluded": 0, "errors": 0}
    try:
        for cik in ciks:
            try:
                got = filings_history.backfill(db, client, cik, since, run_id=run.id)
                db.commit()
            except SecClientError as exc:
                db.rollback()
                total["errors"] += 1
                print(json.dumps({"cik": cik, "error": str(exc)[:200]}), flush=True)
                continue
            total["companies"] += 1
            for k in ("pages", "inserted", "updated", "excluded"):
                total[k] += got[k]
            print(json.dumps({"cik": cik, **got}), flush=True)
        run.inserted_count, run.updated_count = total["inserted"], total["updated"]
        finish_run(db, run, "succeeded" if not total["errors"] else "partial")
        db.commit()
    finally:
        client.close()
        db.close()
    print(json.dumps({"total": total}), flush=True)
    return 0 if not total["errors"] else 1


if __name__ == "__main__":
    sys.exit(main())
