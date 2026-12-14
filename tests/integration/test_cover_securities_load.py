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


def test_a_single_class_takes_the_exchanges_its_cover_tags_on_the_listings_axis(tmp_path):
    # PM, 14 Dec (ui's shots): Abbott's 2021 10-K tags its one title in the default context and
    # each exchange, with the symbol, on dei:EntityListingsExchangeAxis; read by context alone the
    # class had no exchange and its NYSE listing started in 2022. One class: it takes them all.
    # Two classes and one exchange named: a 12(b) class is listed, so both are on it.
    one, two, three = "0000001800-21-000010", "0000001800-21-000011", "0000001800-21-000012"
    nyse = ("0xn1", "EntityListingsExchange=XNYS;")  # as dim.tsv names it
    chx = ("0xc1", "EntityListingsExchange=XCHI;")
    extra = [
        _txt(one, "Security12bTitle", "d-0", "Common Shares, Without Par Value"),
        _txt(one, "SecurityExchangeName", "x-nyse", "NYSE", nyse[0], "1"),
        _txt(one, "TradingSymbol", "x-nyse", "ABT", nyse[0], "1"),
        _txt(one, "SecurityExchangeName", "x-chx", "CHX", chx[0], "1"),
        _txt(two, "Security12bTitle", "c-a", "Class A Common Stock", "0xaa", "1"),
        _txt(two, "Security12bTitle", "c-b", "Class B Common Stock", "0xbb", "1"),
        _txt(two, "SecurityExchangeName", "x-nyse", "NYSE", nyse[0], "1"),
        # an exchange on another axis (a class member) names no listing of the one title
        _txt(three, "Security12bTitle", "d-0", "Common Stock"),
        _txt(three, "SecurityExchangeName", "x-cls", "NASDAQ", "0xaa", "1"),
    ]
    path = make_zip(tmp_path, extra=extra)
    with zipfile.ZipFile(path, "a") as z:  # the two filings and the listings axis
        sub = z.read("sub.tsv").decode() + "".join(
            "\t".join((a, "1800", "ABBOTT", "10-K", "20201231", "2020", "FY", "20210219")) + "\n"
            for a in (one, two, three))  # fmt: skip
        dim = z.read("dim.tsv").decode() + "".join(f"{h}\t{s}\t\n" for h, s in (nyse, chx))
    rebuilt = tmp_path / "rebuilt_notes.zip"
    with zipfile.ZipFile(path) as src, zipfile.ZipFile(rebuilt, "w") as z:
        z.writestr("sub.tsv", sub)
        z.writestr("dim.tsv", dim)
        z.writestr("txt.tsv", src.read("txt.tsv"))
    rows = cs.parse_zip(rebuilt)
    got = sorted((r["title"], r["symbol"], r["exchange"]) for r in rows
                 if r["accession_number"] == one)  # fmt: skip
    assert got == [("Common Shares, Without Par Value", "ABT", "CHX"),
                   ("Common Shares, Without Par Value", "ABT", "NYSE")]  # fmt: skip
    got = sorted((r["title"], r["exchange"]) for r in rows if r["accession_number"] == two)
    assert got == [("Class A Common Stock", "NYSE"), ("Class B Common Stock", "NYSE")]
    got = [(r["title"], r["exchange"]) for r in rows if r["accession_number"] == three]
    assert got == [("Common Stock", None)]


def test_several_classes_take_the_exchanges_their_cover_ties_to_them(tmp_path):
    # P&G's 2021 10-K (PM, 14 Dec): each class on ClassOfStock; the common stock's exchange on
    # ClassOfStock=CommonStock plus the listings axis (its own); the notes' on the listings axis
    # alone, NYSE every time. A 12(b) class is listed on an exchange: one exchange named for the
    # rest is theirs. Two exchanges named for the rest say nothing of which: none moves.
    pg, two_ex, tied = "0000080424-21-000026", "0000080424-21-000027", "0000080424-21-000028"
    dims = [("0xcs", "ClassOfStock=CommonStock;"), ("0xn21", "ClassOfStock=A2.000due2021;"),
            ("0xcsx", "ClassOfStock=CommonStock;EntityListingsExchange=XNYS;"),
            ("0xx", "EntityListingsExchange=XNYS;"),
            ("0xy", "EntityListingsExchange=XCHI;"),
            ("0xcsy", "ClassOfStock=CommonStock;EntityListingsExchange=XCHI;")]  # fmt: skip
    extra = [
        _txt(pg, "Security12bTitle", "t-cs", "Common Stock, without Par Value", "0xcs", "1"),
        _txt(pg, "TradingSymbol", "t-cs", "PG", "0xcs", "1"),
        _txt(pg, "SecurityExchangeName", "x-cs", "NYSE", "0xcsx", "2"),
        _txt(pg, "Security12bTitle", "t-21", "2.000% Notes due 2021", "0xn21", "1"),
        _txt(pg, "TradingSymbol", "t-21", "PG21", "0xn21", "1"),
        _txt(pg, "SecurityExchangeName", "x-ny", "NYSE", "0xx", "1"),
        _txt(two_ex, "Security12bTitle", "t-cs", "Common Stock", "0xcs", "1"),
        _txt(two_ex, "Security12bTitle", "t-21", "2.000% Notes due 2021", "0xn21", "1"),
        _txt(two_ex, "SecurityExchangeName", "x-ny", "NYSE", "0xx", "1"),
        _txt(two_ex, "SecurityExchangeName", "x-ch", "CHX", "0xy", "1"),
        # the common stock's own exchange differs from the one the rest name: each keeps its own
        _txt(tied, "Security12bTitle", "t-cs", "Common Stock", "0xcs", "1"),
        _txt(tied, "SecurityExchangeName", "x-cs", "CHX", "0xcsy", "2"),
        _txt(tied, "Security12bTitle", "t-21", "2.000% Notes due 2021", "0xn21", "1"),
        _txt(tied, "SecurityExchangeName", "x-ny", "NYSE", "0xx", "1"),
    ]
    path = make_zip(tmp_path, extra=extra)
    with zipfile.ZipFile(path) as src:
        sub = src.read("sub.tsv").decode() + "".join(
            "\t".join((a, "80424", "PROCTER", "10-Q", "20201231", "2021", "Q2", "20210120")) + "\n"
            for a in (pg, two_ex, tied))  # fmt: skip
        dim = src.read("dim.tsv").decode() + "".join(f"{h}\t{s}\t\n" for h, s in dims)
        txt = src.read("txt.tsv")
    rebuilt = tmp_path / "pg_notes.zip"
    with zipfile.ZipFile(rebuilt, "w") as z:
        z.writestr("sub.tsv", sub)
        z.writestr("dim.tsv", dim)
        z.writestr("txt.tsv", txt)
    rows = cs.parse_zip(rebuilt)
    got = sorted((r["title"], r["symbol"], r["exchange"]) for r in rows
                 if r["accession_number"] == pg)  # fmt: skip
    assert got == [("2.000% Notes due 2021", "PG21", "NYSE"),
                   ("Common Stock, without Par Value", "PG", "NYSE")]  # fmt: skip
    got = sorted((r["title"], r["exchange"]) for r in rows if r["accession_number"] == two_ex)
    assert got == [("2.000% Notes due 2021", None), ("Common Stock", None)]
    got = sorted((r["title"], r["exchange"]) for r in rows if r["accession_number"] == tied)
    assert got == [("2.000% Notes due 2021", "NYSE"), ("Common Stock", "CHX")]
