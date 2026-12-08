#!/usr/bin/env python
"""AV-14 (and AV-17's 2.02 dividends): one serial pass over 8-Ks with items 2.02, 1.01, 2.01 or
5.02, reading each press release (or the 8-K itself) once; nothing of a document is kept but the
row fields (docs/contracts/announcements.md).

  python scripts/read_8k_exhibits.py --days 90 --out pass.jsonl        # read; resumable
  python scripts/read_8k_exhibits.py --write pass.jsonl --record w.json  # load the announcements

Every SEC request goes through SecClient (one reader on the machine, 4 a second at most; a
second 403 in 24 hours halts it). An EX-99.1 already in filing_sections costs no request. The
pass stops cleanly below 10 GB of free disk and resumes where it stopped (accessions already in
--out are skipped). Rollback of a write: DELETE FROM announcements WHERE accession_number IN
(the accessions in --record).
"""

from __future__ import annotations

import argparse
import json
import re
import shutil
import sys
import time
from datetime import date, timedelta
from pathlib import Path

from _bootstrap import bootstrap

ITEMS = ("2.02", "1.01", "2.01", "5.02")
MIN_FREE = 10 * 1024**3


def candidates(db, since: date, until: date, items: tuple[str, ...]):
    from sqlalchemy import select

    from app.db.models import Filing

    pattern = re.compile(r"(?:^|,)\s*(?:" + "|".join(re.escape(i) for i in items) + r")\b")
    q = (select(Filing).where(Filing.form_type.in_(("8-K", "8-K/A")), Filing.filing_date >= since,
                              Filing.filing_date <= until)
         .order_by(Filing.filing_date.desc(), Filing.accession_number))  # fmt: skip
    seen = set()
    for f in db.scalars(q):
        if f.accession_number in seen or not pattern.search(f.items or ""):
            continue
        seen.add(f.accession_number)
        yield f


def read(args, settings, db) -> dict:
    from sqlalchemy import select

    from app.db.models import FilingSection
    from app.services import announcements
    from app.services.sec_client import SecClient, SecClientError, SecHalted

    out = Path(args.out)
    done = set()
    if out.exists():
        done = {json.loads(x)["accession_number"] for x in out.read_text().splitlines() if x}
    until = date.fromisoformat(args.until) if args.until else date.today()
    since = date.fromisoformat(args.since) if args.since else until - timedelta(days=args.days)
    sec = SecClient(settings)
    stats = {"read": 0, "stored_text": 0, "failed": 0, "skipped_done": 0, "stopped": None}
    t0 = time.time()
    with out.open("a") as fh:
        for n, f in enumerate(candidates(db, since, until, ITEMS)):
            if args.limit and stats["read"] >= args.limit:
                break
            if f.accession_number in done:
                stats["skipped_done"] += 1
                continue
            if n % 200 == 0 and shutil.disk_usage(out.parent).free < MIN_FREE:
                stats["stopped"] = "low_disk"
                break
            row = db.scalar(select(FilingSection).where(
                FilingSection.accession_number == f.accession_number,
                FilingSection.item == "ex:99.1", FilingSection.status == "ok"))  # fmt: skip
            stored = (row.text, row.source_url) if row is not None and row.text else None
            try:
                rec = announcements.read_filing(sec, f, stored)
            except SecHalted:
                stats["stopped"] = "sec_halted"
                break
            except SecClientError as exc:  # a missing document or a 5xx after retries
                stats["failed"] += 1
                failure = {"accession_number": f.accession_number, "failed": str(exc)[:200]}
                fh.write(json.dumps(failure) + "\n")
                continue
            stats["read"] += 1
            stats["stored_text"] += stored is not None
            fh.write(json.dumps(rec, default=str) + "\n")
            fh.flush()
            if stats["read"] % 500 == 0:
                print(json.dumps({**stats, "s": round(time.time() - t0)}), flush=True)
    sec.close()
    return stats


def write(args, db) -> dict:
    from sqlalchemy import select

    from app.db.models import Announcement

    have = set(db.scalars(select(Announcement.accession_number)))
    written = []
    for line in Path(args.write).read_text().splitlines():
        rec = json.loads(line)
        if "failed" in rec or rec["accession_number"] in have:
            continue
        row = {k: rec[k] for k in ("accession_number", "cik", "form_type", "items", "title",
                                   "title_basis", "excerpt", "document_type", "document_url",
                                   "source_url", "html_heading")}  # fmt: skip
        db.add(Announcement(**row, filed_date=date.fromisoformat(rec["filed_date"])))
        have.add(rec["accession_number"])
        written.append(rec["accession_number"])
    db.commit()
    return {"written": len(written), "accessions": written}


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--days", type=int, default=90)
    ap.add_argument("--since")
    ap.add_argument("--until")
    ap.add_argument("--limit", type=int)
    ap.add_argument("--out", help="the pass record (JSONL), appended to and resumed")
    ap.add_argument("--write", help="load this pass record into announcements")
    ap.add_argument("--record", help="with --write: the accessions written (JSON)")
    args = ap.parse_args()
    settings, Session = bootstrap()
    db = Session()
    if args.write:
        res = write(args, db)
        if args.record:
            Path(args.record).write_text(json.dumps(res, indent=1))
        print(json.dumps({"written": res["written"]}))
    elif args.out:
        print(json.dumps(read(args, settings, db)))
    else:
        ap.error("--out or --write")
    db.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
