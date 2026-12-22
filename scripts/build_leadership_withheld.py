#!/usr/bin/env python
"""Build app/data/leadership_withheld.csv: the CEO, CFO and chair slots an 8-K item 5.02 filed after
the person's last titled Form 3/4/5 reports a change in (app/services/leadership_withheld.py).

    python scripts/build_leadership_withheld.py --docs DIR [--today YYYY-MM-DD] [--out PATH]

Reads only: the local database (each company's leadership before any withhold, and the item-5.02
8-Ks it filed after each slot's last titled form) and the 8-K documents already read into DIR
(CIK_ACCESSION.html, one SecClient pass; see the runbook), else the stored item 5.02 section. An
8-K with no text in either is counted and skipped, never guessed. Writes the CSV sorted, so a
rebuild on the same inputs is byte-identical.
"""

from __future__ import annotations

import argparse
import csv
import html
import json
import os
import re
import sys
from datetime import date

from _bootstrap import bootstrap
from sqlalchemy import text

from app.services import insiders, leadership
from app.services import leadership_withheld as W
from app.services.announcements import item_text
from app.services.sec_client import filing_index_url


def body(db, docs: str, cik: str, acc: str) -> str | None:
    path = os.path.join(docs, f"{cik}_{acc}.html")
    if os.path.exists(path):
        s = open(path, errors="ignore").read()
        s = re.sub(r"(?is)<(script|style).*?</\1>", " ", s)
        return item_text(html.unescape(re.sub(r"<[^>]+>", " ", s)), "5.02")
    row = db.execute(text("select text from filing_sections where accession_number = :a and "
                          "item = '5.02' and status = 'ok'"), {"a": acc}).fetchone()  # fmt: skip
    return row[0] if row else None


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--docs", required=True)
    ap.add_argument("--today", default=date.today().isoformat())
    ap.add_argument("--out", default=str(W.DATA))
    ap.add_argument("--since", default="2024-12-17", help="issuers with a Form 3/4/5 since")
    args = ap.parse_args()
    today = date.fromisoformat(args.today)
    _, Session = bootstrap()
    db = Session()
    q = text("select distinct issuer_cik from insider_filings where filing_date >= :d order by 1")
    ciks = [r[0] for r in db.execute(q, {"d": args.since})]
    rows, stats = [], {"companies": len(ciks), "slots": 0, "withheld": 0, "8-Ks": 0, "no text": 0}
    for cik in ciks:
        rif = leadership.roles_in_force(db, cik)
        owners = insiders.roles(db, cik)
        display = {o["owner_cik"]: o["name"] for o in owners}
        own = leadership.own_words(db, cik)
        for role in leadership.ROLES:
            slot = leadership._pick(cik, rif, display, role, own)
            if not slot:
                continue
            stats["slots"] += 1
            owner = next((o for o, e in rif.items() for r in e["rows"]
                          if filing_index_url(cik, r.accession_number) == slot["source_url"]),
                         None)  # fmt: skip
            if owner is None:
                continue
            for acc, filed in db.execute(text(
                "select accession_number, filing_date from filings where cik = :c and form_type in "
                "('8-K', '8-K/A') and items ilike '%5.02%' and filing_date > :d and filing_date "
                "<= :t order by filing_date, accession_number"),
                {"c": cik, "d": slot["filing_date"], "t": today},
            ):  # fmt: skip
                stats["8-Ks"] += 1
                t = body(db, args.docs, cik, acc)
                if not t:
                    stats["no text"] += 1
                    continue
                why = W.reason(t, rif[owner]["name_as_filed"], role, today, own)
                if why:
                    rows.append({"cik": cik, "role": role, "owner_cik": owner, "reason": why,
                                 "after": slot["filing_date"], "filing_date": filed.isoformat(),
                                 "accession_number": acc,
                                 "source_url": filing_index_url(cik, acc)})  # fmt: skip
                    stats["withheld"] += 1
                    break
    rows.sort(key=lambda r: (r["cik"], r["role"]))
    with open(args.out, "w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=W.FIELDS, lineterminator="\n")
        w.writeheader()
        w.writerows(rows)
    print(json.dumps(stats))
    return 0


if __name__ == "__main__":
    sys.exit(main())
