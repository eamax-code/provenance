#!/usr/bin/env python
"""AV-7 follow-ups: a second source for each reviewed split (app/data/splits_reviewed.csv).

1. XBRL: the company's own StockholdersEquityNoteStockSplitConversionRatio1 fact dated within
   60 days of the split's effective date (SEC company facts via SecClient, cached). It agrees
   when its value is the split's factor (new per old), or that factor inverted, as some
   reverse splits are tagged (1-for-10 as 10); which one is recorded.
2. The announcement 8-K: the earliest 8-K of the company filed from 120 days before the
   effective date to 5 days after it whose main document names the split (its ratio in words
   or figures and "split") in a sentence that does not call it previously announced, quoted.

  python scripts/split_second_sources.py --dry-run --out sample.jsonl --record report.json
  python scripts/split_second_sources.py --write --record report.json   # update the csv

Every SEC request goes through SecClient (SEC_MAX_REQUESTS_PER_SECOND); a 403 or 429 stops it.
"""

from __future__ import annotations

import argparse
import csv
import html
import json
import random
import re
import sys
from datetime import date, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
CSV = ROOT / "app" / "data" / "splits_reviewed.csv"
TAG = "StockholdersEquityNoteStockSplitConversionRatio1"
PREVIOUSLY = re.compile(r"\b(previously|as announced|earlier announced)\b", re.I)
WORDS = {1: "one", 2: "two", 3: "three", 4: "four", 5: "five", 6: "six", 7: "seven",
         8: "eight", 9: "nine", 10: "ten", 12: "twelve", 15: "fifteen", 20: "twenty",
         25: "twenty-five", 30: "thirty", 40: "forty", 50: "fifty", 100: "one hundred"}  # fmt: skip


def span(eff: str) -> tuple[date, date]:
    from app.services.statements import date_span

    return date_span(eff)


def xbrl_match(facts: dict, factor: float, eff: str) -> dict | None:
    lo, hi = span(eff)
    best = None
    for tax in facts.get("facts", {}).values():
        for unit in tax.get(TAG, {}).get("units", {}).values():
            for v in unit:
                end = date.fromisoformat(v["end"]) if v.get("end") else None
                if end is None or not (lo - timedelta(days=60) <= end <= hi + timedelta(days=60)):
                    continue
                val = float(v["val"])
                # within 0.5%: companies round a reverse ratio (1-for-7 tagged 0.14286, 1-for-3
                # 0.333)
                way = ("direct" if abs(val - factor) <= 0.005 * factor else
                       "inverted" if abs(val - 1 / factor) <= 0.005 / factor
                       else "differs")  # fmt: skip
                cand = {"value": val, "end": v["end"], "form": v.get("form"),
                        "filed": v.get("filed"), "accession": v.get("accn"),
                        "agrees": way}  # fmt: skip
                rank = (way == "differs", v.get("filed") or "9999")
                if best is None or rank < best[0]:
                    best = (rank, cand)
    return best[1] if best else None


def ratio_patterns(ratio: str) -> list[re.Pattern]:
    a, b = (int(x) for x in ratio.split(":"))
    new, old = a, b
    pats = [rf"\b{new}[- ]?for[- ]?{old}\b", rf"\b{old}[- ]?for[- ]?{new}\b",
            rf"\b{new}:{old}\b", rf"\b{old}:{new}\b"]  # fmt: skip
    for n, o in ((new, old), (old, new)):
        if n in WORDS and o in WORDS:
            pats.append(rf"\b{WORDS[n]}[- ]for[- ]{WORDS[o]}\b")
    return [re.compile(p, re.I) for p in pats]


def text_of(raw: str) -> str:
    raw = re.sub(r"(?is)<(script|style).*?</\1>", " ", raw)
    return " ".join(html.unescape(re.sub(r"(?s)<[^>]+>", " ", raw)).split())


def announcement(sec, db, cik: str, ratio: str, eff: str) -> dict | None:
    from sqlalchemy import select

    from app.db.models import Filing

    lo, hi = span(eff)
    rows = db.execute(select(Filing.accession_number, Filing.filing_date, Filing.form_type,
                             Filing.items, Filing.primary_document, Filing.source_url)
                      .where(Filing.cik == cik, Filing.form_type.in_(("8-K", "8-K/A")),
                             Filing.filing_date >= lo - timedelta(days=120),
                             Filing.filing_date <= hi + timedelta(days=5))
                      .order_by(Filing.filing_date, Filing.accession_number)).all()  # fmt: skip
    pats = ratio_patterns(ratio)
    for acc, filed, form, items, primary, url in rows:
        if not primary:
            continue
        doc = f"https://www.sec.gov/Archives/edgar/data/{int(cik)}/{acc.replace('-', '')}/{primary}"
        t = text_of(sec.get_text(doc).data or "")
        for sentence in re.split(r"(?<=[.;])\s+", t):
            if PREVIOUSLY.search(sentence):  # a split announced before: not the announcement
                continue
            if re.search(r"\bsplit", sentence, re.I) and any(p.search(sentence) for p in pats):
                return {"accession": acc, "form": form, "filed": filed.isoformat(),
                        "items": items, "evidence": sentence[:400], "source_url": url}  # fmt: skip
    return None


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--write", action="store_true")
    ap.add_argument("--out")
    ap.add_argument("--record")
    args = ap.parse_args()
    sys.path.insert(0, str(ROOT / "scripts"))
    from _bootstrap import bootstrap

    from app.services.sec_client import SecClient

    settings, Session = bootstrap()
    db = Session()
    sec = SecClient(settings)
    rows = list(csv.DictReader(CSV.open(newline="")))
    facts_cache: dict[str, dict] = {}
    results = []
    for r in rows:
        a, b = (int(x) for x in r["ratio"].split(":"))
        if r["cik"] not in facts_cache:
            try:
                facts_cache[r["cik"]] = sec.fetch_company_facts(r["cik"]).data
            except Exception as e:  # a company without XBRL facts (404): no second source
                if "403" in str(e) or "429" in str(e):
                    raise
                facts_cache[r["cik"]] = {}
        x = xbrl_match(facts_cache[r["cik"]], a / b, r["effective"]) if r["effective"] else None
        ann = (announcement(sec, db, r["cik"], r["ratio"], r["effective"])
               if r["effective"] else None)  # fmt: skip
        results.append({"cik": r["cik"], "ratio": r["ratio"], "effective": r["effective"],
                        "xbrl": x, "announced": ann})  # fmt: skip
    report = {
        "splits": len(rows),
        "xbrl_found": sum(1 for x in results if x["xbrl"]),
        "xbrl_direct": sum(1 for x in results if x["xbrl"] and x["xbrl"]["agrees"] == "direct"),
        "xbrl_inverted": sum(1 for x in results if x["xbrl"] and x["xbrl"]["agrees"] == "inverted"),
        "xbrl_differs": sum(1 for x in results if x["xbrl"] and x["xbrl"]["agrees"] == "differs"),
        "announced_found": sum(1 for x in results if x["announced"]),
        "write": bool(args.write),
    }
    if args.out:
        rnd = random.Random(20261207)
        sample = rnd.sample([x for x in results if x["announced"]],
                            min(15, report["announced_found"]))  # fmt: skip
        sample += rnd.sample([x for x in results if x["xbrl"]], min(15, report["xbrl_found"]))
        Path(args.out).write_text("".join(json.dumps(x) + "\n" for x in sample))
    if args.record:
        Path(args.record).write_text(json.dumps({**report, "results": results}, indent=1))
    if args.write:
        by = {(x["cik"], x["ratio"], x["effective"]): x for x in results}
        cols = list(rows[0].keys())
        extra = ["xbrl_value", "xbrl_agrees", "xbrl_accession", "xbrl_filed",
                 "announced_accession", "announced_filed", "announced_evidence"]  # fmt: skip
        with CSV.open("w", newline="") as f:
            w = csv.DictWriter(f, fieldnames=[c for c in cols if c not in extra] + extra)
            w.writeheader()
            for r in rows:
                x = by[(r["cik"], r["ratio"], r["effective"])]
                r.update({
                    "xbrl_value": x["xbrl"]["value"] if x["xbrl"] else "",
                    "xbrl_agrees": x["xbrl"]["agrees"] if x["xbrl"] else "",
                    "xbrl_accession": x["xbrl"]["accession"] if x["xbrl"] else "",
                    "xbrl_filed": x["xbrl"]["filed"] if x["xbrl"] else "",
                    "announced_accession": x["announced"]["accession"] if x["announced"] else "",
                    "announced_filed": x["announced"]["filed"] if x["announced"] else "",
                    "announced_evidence": x["announced"]["evidence"] if x["announced"] else "",
                })  # fmt: skip
                w.writerow(r)
    print(json.dumps(report))
    return 0


if __name__ == "__main__":
    sys.exit(main())
