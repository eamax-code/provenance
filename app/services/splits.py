"""AV-7: a company's stock splits (docs/contracts/splits.md): each forward or reverse split with
its ratio, the effective date as precisely as the filing states it, and the filing that disclosed
it, quoted.

The source is the reviewed split list (app/data/splits_reviewed.csv): every split there was read
in the company's own filing (the sentence is kept) and is the same list the statements, the
dividends and the 13F activity use for their split basis. A split no filing has stated yet is
not shown; neither is a reverse split proposed as a range (between 1-for-5 and 1-for-20) until a
filing gives the ratio. as_of shows only splits disclosed by that date.
"""

from __future__ import annotations

import csv
import re
from datetime import date

from app.services.sec_client import filing_index_url
from app.services.statements import REVIEWED_SPLITS

NOTES = [
    "Each split is as the company's own filing states it, quoted, with that filing. Splits a "
    "filing has not yet stated, and reverse splits proposed as a range, are not shown.",
    "effective_date is as precise as the filing gives it: a day (YYYY-MM-DD) or a month (YYYY-MM).",
    "announced is the 8-K that first announced the split, where one was found; xbrl is the "
    "company's own tagged split ratio, a second source, where it tags one.",
]


def _quote(disclosure: str) -> str:
    """The quoted words without the company name in front of them: one quotation bare, several
    with their quotation marks ("...", "...")."""
    m = re.match(r'^[^"]*?:\s*(".*")\s*$', disclosure, re.S)
    if not m:
        return disclosure
    quoted = m.group(1)
    return quoted[1:-1] if quoted.count('"') == 2 else quoted


def _rows(cik: str) -> list[dict]:
    with REVIEWED_SPLITS.open(newline="") as f:
        return [r for r in csv.DictReader(f) if r["cik"] == cik]


def _announced(cik: str, r: dict, as_of: date | None) -> dict | None:
    """AV-7 follow-up: the 8-K that first announced the split (scripts/split_second_sources.py),
    quoted; None when none was found or it was filed after as_of."""
    acc = r.get("announced_accession")
    if not acc or (as_of and date.fromisoformat(r["announced_filed"]) > as_of):
        return None
    return {"form": "8-K", "filed_date": r["announced_filed"], "accession_number": acc,
            "evidence": r["announced_evidence"],
            "source_url": filing_index_url(cik, acc)}  # fmt: skip


def _xbrl(cik: str, r: dict, as_of: date | None) -> dict | None:
    """AV-7 follow-up, a second source: the company's own XBRL split ratio
    (StockholdersEquityNoteStockSplitConversionRatio1) in the filing that tags it; agrees is
    direct (the factor, new per old) or inverted (old per new, as some reverse splits are
    tagged)."""
    acc = r.get("xbrl_accession")
    if not acc or (as_of and r.get("xbrl_filed") and date.fromisoformat(r["xbrl_filed"]) > as_of):
        return None
    return {"ratio_value": float(r["xbrl_value"]), "agrees": r["xbrl_agrees"],
            "accession_number": acc, "filed_date": r.get("xbrl_filed") or None,
            "source_url": filing_index_url(cik, acc)}  # fmt: skip


def build(cik: str, as_of: date | None = None) -> dict:
    data = []
    for r in _rows(cik):
        filed = date.fromisoformat(r["filed"])
        if as_of and filed > as_of:
            continue
        new, old = (int(x) for x in r["ratio"].split(":"))
        eff = r["effective"] or None
        data.append({
            "ratio": r["ratio"], "numerator": new, "denominator": old,
            "kind": "forward" if new > old else "reverse",
            "effective_date": eff,
            "effective_precision": None if not eff else "day" if eff.count("-") == 2 else "month",
            "disclosed": {"form": r["form"], "filed_date": r["filed"],
                          "accession_number": r["accession"], "evidence": _quote(r["disclosure"]),
                          "source_url": filing_index_url(cik, r["accession"])},
            "announced": _announced(cik, r, as_of),
            "xbrl": _xbrl(cik, r, as_of),
            "derived": False,
        })  # fmt: skip
    data.sort(key=lambda d: d["effective_date"] or d["disclosed"]["filed_date"], reverse=True)
    return {"cik": cik, "as_of": as_of.isoformat() if as_of else None, "data": data,
            "notes": list(NOTES)}  # fmt: skip
