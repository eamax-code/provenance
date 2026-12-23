"""The shipped leadership slot overrides (app/data/leadership_slot_overrides.csv, PM 23 Dec): every
line is well-formed and no slot has two lines. What each line does on the served data is QA's
serving-path check before each refresh (F-109: 109 of 109 lines as intended)."""

from __future__ import annotations

import csv
import re
from collections import Counter
from datetime import date

from app.services.leadership import OVERRIDES

REASONS = {"departure_filed", "appointment_filed", "newer_holder_filed"}
ACC = re.compile(r"\d{10}-\d{2}-\d{6}")


def _rows():
    with open(OVERRIDES, newline="", encoding="utf-8") as fh:
        return list(csv.DictReader(line for line in fh if not line.startswith("#")))


def test_every_line_is_well_formed():
    bad = []
    for n, r in enumerate(_rows(), 2):
        ok = (re.fullmatch(r"\d{10}", r["cik"]) and r["confirmed_by"].strip()
              and r["action"] in ("withhold", "empty", "keep", "read_no_change"))  # fmt: skip
        if r["action"] == "withhold":
            ok = ok and r["role"] in ("ceo", "cfo", "chair") and ACC.fullmatch(r["accession"])
            ok = ok and r["withheld_reason"] in REASONS and re.fullmatch(r"\d{10}", r["owner_cik"])
            ok = ok and (not r["from"] or date.fromisoformat(r["from"]))
        elif r["action"] == "read_no_change":  # F-109: a role, or * for the whole company
            ok = ok and r["role"] in ("*", "ceo", "cfo", "chair") and ACC.fullmatch(r["accession"])
            ok = ok and not r["withheld_reason"] and not r["from"]
            ok = ok and (not r["owner_cik"] or re.fullmatch(r"\d{10}", r["owner_cik"]))
        else:
            ok = ok and r["role"] in ("ceo", "cfo", "chair")
        if not ok:
            bad.append((n, r["cik"], r["role"], r["action"]))
    assert not bad, bad


def test_no_slot_has_two_lines():
    slots = Counter((r["cik"], r["role"]) for r in _rows() if r["action"] != "read_no_change")
    assert [s for s, c in slots.items() if c > 1] == []
    reads = Counter((r["accession"], r["role"], r["owner_cik"]) for r in _rows()
                    if r["action"] == "read_no_change")  # fmt: skip
    assert [s for s, c in reads.items() if c > 1] == []
