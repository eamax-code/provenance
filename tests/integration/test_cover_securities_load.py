"""G-1g: the 12(b) classes of 10-K and 10-Q covers read from a Financial Statement and Notes data
set: each class's context (a class-of-stock dimension on a multi-class filer), never a
co-registrant's classes, a "None" title or another form; loading again replaces."""

from __future__ import annotations

import zipfile
from datetime import date

from sqlalchemy import func, select

from app.db.models import CoverSecurity
from app.services import cover_securities as cs

SUB = "adsh\tcik\tname\tform\tperiod\tfy\tfp\tfiled"
TXT = ("adsh\ttag\tversion\tddate\tqtrs\tiprx\tlang\tdcml\tdurp\tdatp\tdimh\tdimn\tcoreg\t"
       "escaped\tsrclen\ttxtlen\tfootnote\tfootlen\tcontext\tvalue")  # fmt: skip
K, Q, EIGHT = "0000016875-24-000009", "0000016875-24-000016", "0000016875-24-000020"


def _txt(adsh, tag, context, value, dimh="0x0", dimn="0", coreg=""):
    return "\t".join((adsh, tag, "dei/2024", "20231231", "0", "0", "en-US", "32767", "0", "0",
                      dimh, dimn, coreg, "0", "1", "1", "", "0", context, value))  # fmt: skip


def make_zip(tmp_path, name="2024_02_notes.zip", extra=()):
    sub = [SUB,
           "\t".join((K, "16875", "CANADIAN PACIFIC", "10-K", "20231231", "2023", "FY",
                      "20240227")),
           "\t".join((Q, "16875", "CANADIAN PACIFIC", "10-Q", "20240331", "2024", "Q1",
                      "20240424")),
           "\t".join((EIGHT, "16875", "CANADIAN PACIFIC", "8-K", "", "", "",
                      "20240501"))]  # fmt: skip
    dim = ["dimhash\tsegments\tsegt",
           "0xaa\tClassOfStock=CommonStockMember;\t",
           "0xbb\tClassOfStock=PerpetualPreferredMember;\t"]  # fmt: skip
    txt = [TXT,
           _txt(K, "Security12bTitle", "c-1", "Common Shares", "0xaa", "1"),
           _txt(K, "TradingSymbol", "c-1", "CP", "0xaa", "1"),
           _txt(K, "SecurityExchangeName", "c-1", "NYSE", "0xaa", "1"),
           _txt(K, "Security12bTitle", "c-2", "Perpetual  4% Consolidated\tDebenture", "0xbb", "1"),
           _txt(K, "TradingSymbol", "c-2", "CP/40", "0xbb", "1"),
           _txt(K, "Security12bTitle", "c-3", "Subsidiary Notes", coreg="SubCo"),  # coregistrant
           _txt(K, "Security12bTitle", "c-4", "None"),  # no 12(b) class
           _txt(Q, "Security12bTitle", "q-1", "Common Shares"),  # one class, no dimension
           _txt(Q, "TradingSymbol", "q-1", "CP"),
           _txt(EIGHT, "Security12bTitle", "e-1", "Common Shares"),  # an 8-K cover: not read
           *extra]  # fmt: skip
    path = tmp_path / name
    with zipfile.ZipFile(path, "w") as z:
        z.writestr("sub.tsv", "\n".join(sub) + "\n")
        z.writestr("dim.tsv", "\n".join(dim) + "\n")
        z.writestr("txt.tsv", "\n".join(txt) + "\n")
    return path


def test_each_class_of_a_cover_is_read_with_its_dimension(tmp_path):
    rows = sorted(cs.parse_zip(make_zip(tmp_path)), key=lambda r: (r["accession_number"],
                                                                    r["context"]))  # fmt: skip
    got = [(r["accession_number"], r["context"], r["class_member"], r["title"], r["symbol"],
            r["exchange"]) for r in rows]  # fmt: skip
    assert got == [
        (K, "c-1", "ClassOfStock=CommonStockMember;", "Common Shares", "CP", "NYSE"),
        # the title's tab became a space when the row was split; whitespace is collapsed
        (K, "c-2", "ClassOfStock=PerpetualPreferredMember;", "Perpetual 4% Consolidated", "CP/40",
         None),
        (Q, "q-1", None, "Common Shares", "CP", None),
    ]  # fmt: skip
    assert {r["cik"] for r in rows} == {"0000016875"}
    assert rows[0]["filed_date"] == date(2024, 2, 27) and rows[0]["form_type"] == "10-K"
    assert rows[0]["source"] == "sec:fsn:2024_02_notes"


def test_loading_again_replaces_a_filings_rows(tmp_path, db):
    assert cs.load(db, make_zip(tmp_path)) == {"cover_rows": 3, "covers": 2}
    assert cs.load(db, make_zip(tmp_path)) == {"cover_rows": 3, "covers": 2}
    assert db.scalar(select(func.count()).select_from(CoverSecurity)) == 3
    # a later data set holding the same filing with another class: its rows replace the old
    later = make_zip(tmp_path, "2024q1_notes.zip",
                     extra=[_txt(Q, "Security12bTitle", "q-2", "Warrants")])  # fmt: skip
    cs.load(db, later)
    q = sorted(db.scalars(select(CoverSecurity.context).where(
        CoverSecurity.accession_number == Q)))  # fmt: skip
    assert q == ["q-1", "q-2"]
    assert db.scalar(select(func.count()).select_from(CoverSecurity)) == 4
