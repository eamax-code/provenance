"""K-02c (PM, 18 Dec): the texts of a Form 3/4/5 whose officer title is "See Remarks" are stored, by
live ingestion (store_texts) and by the data-set loader, as the texts of filings with an entity
owner already were (F-03d/F-03e): the title is in the remarks. And the loader replaces the table
only when asked (--replace-all)."""

from __future__ import annotations

import argparse
import importlib
import sys
import zipfile

from app.db.models import InsiderFilingText
from app.services import insiders


def _parsed(owner_name, title, acc="0000000001-26-000001"):
    p = insiders.Parsed()
    p.owners.append({"accession_number": acc, "owner_cik": "0000009901", "owner_name": owner_name,
                     "is_director": False, "is_officer": True, "is_ten_percent_owner": False,
                     "is_other": False, "officer_title": title, "other_text": None})  # fmt: skip
    p.texts[acc] = {"signatures": ["/s/ Pat Smith"], "footnotes": [],
                    "remarks": "President and Chief Executive Officer"}  # fmt: skip
    return p


def test_live_ingestion_keeps_the_texts_of_a_see_remarks_filing(db):
    assert insiders.store_texts(db, _parsed("Abel Gregory E.", "See Remarks"), "filing") == 1
    db.commit()
    t = db.get(InsiderFilingText, "0000000001-26-000001")
    assert t is not None and t.remarks == "President and Chief Executive Officer"


def test_live_ingestion_still_skips_an_individual_with_a_title(db):
    assert insiders.store_texts(db, _parsed("Smith Pat", "Chief Financial Officer"), "filing") == 0


def _dataset(path, title):
    with zipfile.ZipFile(path, "w") as zf:
        zf.writestr("REPORTINGOWNER.TSV", "ACCESSION_NUMBER\tRPTOWNERNAME\tRPTOWNER_TITLE\n"
                    f"0000000002-26-000002\tAbel Gregory E.\t{title}\n")  # fmt: skip
        zf.writestr("OWNER_SIGNATURE.TSV", "ACCESSION_NUMBER\tOWNERSIGNATURENAME\n"
                    "0000000002-26-000002\t/s/ Gregory Abel\n")  # fmt: skip
        zf.writestr("FOOTNOTES.TSV", "ACCESSION_NUMBER\tFOOTNOTE_TXT\n")
        zf.writestr("SUBMISSION.TSV", "ACCESSION_NUMBER\tREMARKS\n"
                    "0000000002-26-000002\tPresident and Chief Executive Officer\n")  # fmt: skip


def _loader():
    sys.path.insert(0, "scripts")
    return importlib.import_module("load_insider_filing_text")


def test_the_loader_keeps_the_texts_of_a_see_remarks_filing(tmp_path):
    path = tmp_path / "2026q3_form345.zip"
    _dataset(path, "See Remarks")
    rows = _loader().read(path)  # reads the zip only: no database
    assert [(r["accession_number"], r["remarks"]) for r in rows] == [
        ("0000000002-26-000002", "President and Chief Executive Officer")]  # fmt: skip
    path2 = tmp_path / "2026q2_form345.zip"
    _dataset(path2, "Chief Executive Officer")
    assert _loader().read(path2) == []


def test_the_loader_refuses_to_replace_the_table_without_the_flag():
    # the check runs before any database work; the script itself is never run here
    def ns(**kw):
        return argparse.Namespace(**{"dry_run": False, "replace_all": False, "out": None, **kw})

    loader = _loader()
    assert "--replace-all" in loader.refusal(ns())
    assert loader.refusal(ns(dry_run=True)) is None
    assert loader.refusal(ns(replace_all=True)) is None
