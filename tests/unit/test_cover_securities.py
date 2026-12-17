"""G-1g (PM, 13-14 Dec 2026): 12(b) classes from 10-K and 10-Q covers, as spans: two omitting
covers end a class, a Form 25 ends it on its effective date, an exchange move ends the old
listing, and nothing is read from a filing after the date asked."""

from __future__ import annotations

from datetime import date
from types import SimpleNamespace

import pytest

from app.services import cover_securities as cs

CIK = "0000000042"


def F25(**kw):
    """A Form 25-NSE: by default one whose class ceased (12d2-2(a)(3), a merger)."""
    kw.setdefault("rule_provision", "17 CFR 240.12d2-2(a)(3)")
    kw.setdefault("exchange", None)
    return SimpleNamespace(**kw)


def cite(cik, acc, form, filed):
    return {"accession_number": acc, "form": form, "filed_date": filed.isoformat()}


def cover(n, filed, *classes, form="10-Q"):
    return {"accession_number": f"0000000042-24-{n:06d}", "form_type": form,
            "filed_date": date.fromisoformat(filed), "classes": list(classes)}  # fmt: skip


COMMON = ("Common Stock, $0.01 par value", "ABC", "NYSE")
WARRANTS = ("Warrants, each exercisable for one share", "ABC WS", "NYSE")
NOTES_25 = ("4.500% Notes due 2025", "ABC25", "NYSE")
NOTES_30 = ("5.250% Notes due 2030", "ABC30", "NYSE")


def run(covers, notices=(), reports=(), known_through=None):
    classes, unmatched = cs.class_history(CIK, covers, list(notices), cite, reports=list(reports),
                                          known_through=known_through)  # fmt: skip
    return {c.id.rsplit(":", 1)[1]: c for c in classes}, unmatched


def spans(cls):
    return [(s.frm.isoformat(), s.to and s.to.isoformat(), s.from_basis, s.to_basis)
            for s in cls.spans]  # fmt: skip


def test_two_omitting_covers_end_a_class_and_one_does_not():
    got, _ = run([cover(1, "2024-02-01", COMMON, WARRANTS, form="10-K"),
                  cover(2, "2024-05-01", COMMON),  # one cover without the warrants
                  cover(3, "2024-08-01", COMMON, WARRANTS),
                  cover(4, "2024-11-01", COMMON),
                  cover(5, "2025-02-01", COMMON, form="10-K")])  # fmt: skip
    assert spans(got["ABCWS"]) == [("2024-02-01", "2025-02-01", "first_loaded",
                                    "not_on_two_covers")]  # fmt: skip
    assert got["ABCWS"].spans[0].last_listed == date(2024, 8, 1)
    assert got["ABCWS"].spans[0].cite_to["accession_number"].endswith("000005")
    assert spans(got["ABC"]) == [("2024-02-01", None, "first_loaded", None)]


def test_a_cover_with_no_12b_class_ends_nothing_and_a_new_class_starts_by_filing():
    got, _ = run([cover(1, "2024-02-01", COMMON, form="10-K"),
                  cover(2, "2024-05-01"), cover(3, "2024-08-01"),  # no 12(b) tags at all
                  cover(4, "2024-11-01", COMMON, NOTES_30)])  # fmt: skip
    assert spans(got["ABC"]) == [("2024-02-01", None, "first_loaded", None)]
    assert spans(got["ABC30"]) == [("2024-11-01", None, "filing", None)]


def test_amendments_are_not_read_for_spans():
    got, _ = run([cover(1, "2024-02-01", COMMON, WARRANTS, form="10-K"),
                  cover(2, "2024-03-01", COMMON, form="10-K/A"),
                  cover(3, "2024-04-01", COMMON, form="10-K/A")])  # fmt: skip
    assert spans(got["ABCWS"]) == [("2024-02-01", None, "first_loaded", None)]


def test_a_form_25_ends_its_class_ten_days_after_filing_whichever_end_comes_first():
    f25 = F25(accession_number="0000000042-24-900001", form_type="25-NSE",
                          filing_date=date(2024, 6, 3), description="Warrants",
                          classes="warrants")  # fmt: skip
    covers = [cover(1, "2024-02-01", COMMON, WARRANTS, form="10-K"),
              cover(2, "2024-05-01", COMMON, WARRANTS),
              cover(3, "2024-08-01", COMMON), cover(4, "2024-11-01", COMMON)]  # fmt: skip
    got, unmatched = run(covers, [f25])
    assert spans(got["ABCWS"]) == [("2024-02-01", "2024-06-13", "first_loaded", "filing")]
    assert got["ABCWS"].spans[0].cite_to["accession_number"] == f25.accession_number
    assert unmatched == []
    # known on its filed date: read by 2024-06-05, the class still ends on the 13th
    got, _ = run(covers[:2], [f25])
    assert spans(got["ABCWS"])[0][1] == "2024-06-13"
    # read before the Form 25 was filed: still in force
    got, _ = run(covers[:2])
    assert spans(got["ABCWS"])[0][1] is None


def test_a_form_25_is_matched_by_rate_and_year_among_notes_or_left_unmatched():
    covers = [cover(1, "2024-02-01", COMMON, NOTES_25, NOTES_30, form="10-K")]
    f25 = F25(accession_number="0000000042-25-900002", form_type="25-NSE",
                          filing_date=date(2025, 3, 3),
                          description="4.500% Senior Notes due 2025", classes="debt")  # fmt: skip
    got, unmatched = run(covers, [f25])
    assert spans(got["ABC25"])[0][1] == "2025-03-13" and spans(got["ABC30"])[0][1] is None
    vague = F25(accession_number="0000000042-25-900003", form_type="25-NSE",
                            filing_date=date(2025, 3, 3), description="Notes",
                            classes="debt")  # fmt: skip
    got, unmatched = run(covers, [vague])
    assert unmatched == [vague] and spans(got["ABC25"])[0][1] is None


def test_one_class_whatever_its_symbol_spelling_or_a_title_only_cover():
    got, _ = run([cover(1, "2024-02-01", ("Series A Preferred", "CP/40", "NYSE"), form="10-K"),
                  cover(2, "2024-05-01", ("Series A Preferred", "CP40", "NYSE")),
                  cover(3, "2024-08-01", ("Series A Preferred", "", "NYSE")),
                  cover(4, "2024-11-01", ("Series A Preferred", None, "NYSE"))])  # fmt: skip
    assert list(got) == ["CP40"] and spans(got["CP40"]) == [("2024-02-01", None,
                                                            "first_loaded", None)]  # fmt: skip


def test_a_title_only_class_carries_on_under_the_symbol_a_later_cover_gives_it():
    got, _ = run([cover(1, "2024-02-01", ("Common Stock", None, "NASDAQ"), form="10-K"),
                  cover(2, "2024-05-01", ("Common Stock", "VIDE", "NASDAQ")),
                  cover(3, "2024-08-01", ("Common Stock", "VIDE", "NASDAQ")),
                  cover(4, "2024-11-01", ("Common Stock", "VIDE", "NASDAQ"))])  # fmt: skip
    assert list(got) == ["t-common-stock"]  # one class, named by its first key
    assert spans(got["t-common-stock"]) == [("2024-02-01", None, "first_loaded", None)]


def test_an_exchange_move_ends_the_old_listing_and_a_missing_exchange_takes_two_covers():
    t = "Common Stock, $0.01 par value"
    got, _ = run([cover(1, "2024-02-01", COMMON, form="10-K"),
                  cover(2, "2024-05-01", (t, "ABC", "NASDAQ")),
                  cover(3, "2024-08-01", (t, "ABC", None)),
                  cover(4, "2024-11-01", (t, "ABC", "NASDAQ")),
                  cover(5, "2025-02-01", (t, "ABC", "NONE")),
                  cover(6, "2025-05-01", (t, "ABC", None))])  # fmt: skip
    listed = [(s.exchange, s.frm.isoformat(), s.to and s.to.isoformat(), s.to_basis)
              for s in got["ABC"].listed]  # fmt: skip
    assert listed == [("NYSE", "2024-02-01", "2024-05-01", "filing"),
                      ("NASDAQ", "2024-05-01", "2025-05-01", "not_on_two_covers")]  # fmt: skip
    assert spans(got["ABC"]) == [("2024-02-01", None, "first_loaded", None)]  # issues goes on
    assert cs.mic_of("NYSE") == "XNYS" and cs.mic_of("NYSEArca") == "ARCX"
    assert cs.mic_of("MIAX") is None


def test_a_class_listed_again_after_its_end_starts_a_new_span():
    got, _ = run([cover(1, "2024-02-01", COMMON, WARRANTS, form="10-K"),
                  cover(2, "2024-05-01", COMMON), cover(3, "2024-08-01", COMMON),
                  cover(4, "2024-11-01", COMMON, WARRANTS)])  # fmt: skip
    assert spans(got["ABCWS"]) == [
        ("2024-02-01", "2024-08-01", "first_loaded", "not_on_two_covers"),
        ("2024-11-01", None, "filing", None),
    ]


def test_reading_by_a_date_only_uses_covers_filed_by_it():
    covers = [cover(1, "2024-02-01", COMMON, WARRANTS, form="10-K"),
              cover(2, "2024-05-01", COMMON), cover(3, "2024-08-01", COMMON)]  # fmt: skip
    got, _ = run(covers[:2])  # by 2024-07-01: one omitting cover, still in force
    assert spans(got["ABCWS"])[0][1] is None
    got, _ = run(covers)
    assert spans(got["ABCWS"])[0][1] == "2024-08-01"


def test_a_class_category_is_the_head_noun_of_its_title():
    # G-1g census, 14 Dec: read as their first class word, purchase rights were "common", so a
    # Form 25 for the common stock saw two open common classes and ended neither (Nordstrom)
    cases = {
        "Common Stock Purchase Rights": "rights",
        "Common Stock Purchase Warrants": "warrants",
        "Units, each consisting of one share of Class A common stock and one-half of one "
        "redeemable warrant": "units",
        "Redeemable warrants, each whole warrant exercisable for one share of Class A common "
        "stock at an exercise price of $11.50": "warrants",
        "CommonStock,ParValueof$1.00PerShare": "common",
        "4.75%Mandatory Convertible PreferredStock, Series A": "preferred",
        "Depositary Shares, each representing a 1/1,000th interest in a share of 5.75% Series A "
        "Preferred Stock": "preferred",
        "American Depositary Shares, each representing one ordinary share": "depositary",
        "Alerian MLP Index ETNs due May24, 2024": "debt",
        "Common Stock, par value $0.01, and associated Preferred Stock Purchase Rights": "common",
        "Class A Common - $1.00 Per Share Par Value": "common",
        "Common": "common",
        "Shares of beneficial interest, no par value, of Hashdex Bitcoin ETF, a series": "fund",
        "Common units representing limited partner interests": "common",
        "7.375% Series C Cumulative Redeemable Perpetual Preferred Units": "preferred",
        "Expedia Group, Inc. 2.500% Senior Notes due 2022": "debt",
        "0.50% Exchangeable Senior Bonds due 2023": "debt",
        "Rights exchangeable into one-twentieth of one share of common stock": "rights",
        "Class A ordinary shares included as part of the units": "common",
        "SAILSM securities, each consisting of one Class A Share, of $0.0001 par value per share, "
        "and one-half of one redeemable warrant": None,
        "Warrants to purchase common stock": "warrants",
    }
    assert {t: cs.category(t) for t in cases} == cases


def test_a_form_25_for_the_common_stock_ends_it_beside_its_purchase_rights():
    rights = ("Common stock purchase rights", None, "NYSE")
    common = ("Common stock, without par value", "JWN", "NYSE")
    f25 = F25(accession_number="0000072333-25-900001", form_type="25-NSE",
                          filing_date=date(2025, 5, 21), description="Common Stock, without par "
                          "value", classes="common")  # fmt: skip
    got, _ = run([cover(1, "2025-03-11", common, rights, form="10-K")], [f25])
    assert spans(got["JWN"])[0][1:4:2] == ("2025-05-31", "filing")


def test_a_form_25_never_ends_a_class_whose_rate_year_or_series_it_contradicts():
    # G-1g census, 14 Dec: a shared year alone matched Air Products' 8 3/4% Debentures due 2021
    # (never on its covers) to its 0.375% Euro Notes due 2021
    euro = ("0.375% Euro Notes due 2021", "APD21B", "NYSE")
    later = ("1.000% Euro Notes due 2025", "APD25", "NYSE")
    deb = F25(accession_number="0000876661-21-000552", form_type="25-NSE",
                          filing_date=date(2021, 4, 15), classes="debt",
                          description="8 3/4% Debentures due April 15, 2021")  # fmt: skip
    got, unmatched = run([cover(1, "2021-02-04", euro, later, form="10-K")], [deb])
    assert unmatched == [deb] and spans(got["APD21B"])[0][1] is None
    pref = F25(
        accession_number="0000876661-21-000553",
        form_type="25-NSE",
        filing_date=date(2021, 4, 15),
        classes="preferred",
        description=".875% Series C Cumulative Redeemable Preferred Stock",
    )
    series_c = ("7.875% Series C Cumulative Redeemable Preferred Stock", "XPRC", "NYSE")
    got, unmatched = run([cover(1, "2021-02-04", series_c, form="10-K")], [pref])
    assert unmatched == [] and spans(got["XPRC"])[0][1] == "2021-04-25"  # a cut rate agrees


def test_a_delisting_form_25_ends_only_the_listing_and_a_transfer_keeps_one_issues_span():
    # PM, 14 Dec: (b), (c), an issuer's Form 25 or no provision is a delisting only: it ends the
    # listing on the exchange it names at +10 days; the class leaves issues by the two-cover rule
    t = "Class A Subordinate Voting Shares"
    move = F25(accession_number="0001594805-25-900001", form_type="25", classes="common",
               filing_date=date(2025, 3, 28), description=t, rule_provision=None)  # fmt: skip
    got, unmatched = run([cover(1, "2025-02-11", (t, "SHOP", "NYSE"), form="10-K"),
                          cover(2, "2025-05-08", (t, "SHOP", "NASDAQ")),
                          cover(3, "2025-08-06", (t, "SHOP", "NASDAQ"))], [move])  # fmt: skip
    assert unmatched == []  # it ended a listing: no node of its own
    assert spans(got["SHOP"]) == [("2025-02-11", None, "first_loaded", None)]
    listed = [(s.exchange, s.frm.isoformat(), s.to and s.to.isoformat(), s.to_basis)
              for s in got["SHOP"].listed]  # fmt: skip
    assert listed == [("NYSE", "2025-02-11", "2025-04-07", "filing"),
                      ("NASDAQ", "2025-05-08", None, None)]  # fmt: skip
    # a 25-NSE naming another exchange than the covers show ends nothing
    other = F25(accession_number="0000000042-25-900009", form_type="25-NSE", classes="common",
                filing_date=date(2025, 3, 28), description=t, exchange="Nasdaq Stock Market LLC",
                rule_provision="17 CFR 240.12d2-2(b)")  # fmt: skip
    got, _ = run([cover(1, "2025-02-11", (t, "SHOP", "NYSE"), form="10-K")], [other])
    assert got["SHOP"].listed[0].to is None
    # a delisted class that leaves the 12(b) cover leaves issues two covers later
    gone = F25(
        accession_number="0000000042-25-900010",
        form_type="25-NSE",
        classes="warrants",
        filing_date=date(2024, 6, 3),
        description="Warrants",
        rule_provision="17 CFR 240.12d2-2(b)",
        exchange="New York Stock Exchange LLC",
    )
    got, _ = run(
        [
            cover(1, "2024-02-01", COMMON, WARRANTS, form="10-K"),
            cover(2, "2024-08-01", COMMON),
            cover(3, "2024-11-01", COMMON),
        ],
        [gone],
    )
    assert spans(got["ABCWS"]) == [("2024-02-01", "2024-11-01", "first_loaded",
                                    "not_on_two_covers")]  # fmt: skip
    assert [(s.to.isoformat(), s.to_basis) for s in got["ABCWS"].listed] == [
        ("2024-06-13", "filing")
    ]
    assert cs.f25_mic("NYSE American LLC") == "XASE" and cs.f25_mic("NYSE Arca") == "ARCX"
    assert cs.f25_mic("New York Stock Exchange LLC") == "XNYS"


def test_a_delisting_effective_before_a_ceasing_form_25_ends_the_listing_on_its_own_date():
    # G-1g census, 14 Dec (Bitwise Dogecoin ETF): the issuer's Form 25 ends the listing on the
    # 23rd, the exchange's (a)(3) Form 25 the class on 1 Nov
    t = ("Bitwise Dogecoin ETF Shares", "BWOW", "NYSEArca")
    issuer = F25(
        accession_number="0001193125-26-420408",
        form_type="25",
        classes="fund",
        filing_date=date(2026, 10, 13),
        description="Shares",
        rule_provision=None,
    )
    ceasing = F25(
        accession_number="0001143362-26-000407",
        form_type="25-NSE",
        classes="fund",
        filing_date=date(2026, 10, 22),
        description="Shares",
        exchange="NYSE ARCA, INC.",
    )
    got, _ = run([cover(1, "2026-03-20", t, form="10-K")], [issuer, ceasing])
    assert [(s.to.isoformat(), s.to_basis) for s in got["BWOW"].listed] == [
        ("2026-10-23", "filing")
    ]
    assert spans(got["BWOW"])[0][1:4:2] == ("2026-11-01", "filing")


def test_a_ticker_change_on_one_cover_is_the_same_class_under_its_new_symbol():
    # PM, 14 Dec: one-for-one on the same cover, same title and category (Ball: BLL to BALL)
    t = "Common Stock, without par value"
    got, _ = run([cover(1, "2022-02-24", (t, "BLL", "NYSE"), form="10-K"),
                  cover(2, "2022-05-05", (t, "BLL", "NYSE")),
                  cover(3, "2022-08-04", (t, "BALL", "NYSE")),
                  cover(4, "2022-11-03", (t, "BALL", "NYSE"))])  # fmt: skip
    assert list(got) == ["BLL"] and spans(got["BLL"]) == [("2022-02-24", None, "first_loaded",
                                                          None)]  # fmt: skip
    assert got["BLL"].symbol == "BALL"
    assert [(s, f.isoformat(), to.isoformat()) for s, f, to in got["BLL"].symbols] == [
        ("BLL", "2022-02-24", "2022-05-05"),
        ("BALL", "2022-08-04", "2022-11-03"),
    ]
    assert [(s.exchange, s.to) for s in got["BLL"].listed] == [("NYSE", None)]  # one run
    # a Form 25 that names the old symbol after the rename still reaches the class
    notes = ("4.000% Notes due 2030", "BLL30", "NYSE")
    twin = ("4.000% Notes due 2030", "BLL30B", "NYSE")
    f25 = F25(
        accession_number="0000009389-23-900001",
        form_type="25-NSE",
        classes="common",
        filing_date=date(2023, 3, 1),
        description="Common Stock (symbol BLL)",
    )
    other = ("Common Stock, without par value, Series B", "BLLB", "NYSE")
    got, _ = run(
        [
            cover(1, "2022-02-24", (t, "BLL", "NYSE"), other, notes, twin, form="10-K"),
            cover(2, "2022-08-04", (t, "BALL", "NYSE"), other, notes, twin),
        ],
        [f25],
    )
    assert spans(got["BLL"])[0][1] == "2023-03-11" and spans(got["BLLB"])[0][1] is None


def test_no_merge_when_a_rename_is_not_one_for_one_or_the_title_changes():
    a, b = ("Warrants", "XYZ WS", "NYSE"), ("Warrants", "XYZ WT", "NYSE")
    got, _ = run([cover(1, "2022-02-24", a, b, form="10-K"),  # two missing, two new: ambiguous
                  cover(2, "2022-05-05", ("Warrants", "ABC WS", "NYSE"),
                        ("Warrants", "ABC WT", "NYSE")),
                  cover(3, "2022-08-04", ("Warrants", "ABC WS", "NYSE"),
                        ("Warrants", "ABC WT", "NYSE"))])  # fmt: skip
    assert sorted(got) == ["ABCWS", "ABCWT", "XYZWS", "XYZWT"]
    got, _ = run([cover(1, "2023-02-01", ("Common Stock, par value $1.00", "CR", "NYSE"),
                        form="10-K"),
                  cover(2, "2023-05-01", ("Common Stock, par value $1.00 per share", "CXT",
                                          "NYSE"))])  # fmt: skip
    assert sorted(got) == ["CR", "CXT"]  # the title changed: an end and a new class


def test_one_symbol_on_classes_of_different_titles_keeps_them_apart():
    # G-1g draw, 14 Dec: Microsoft tags its common stock and every note "MSFT"
    rows = [
        ("Common stock, $0.00000625 par value per share", "MSFT", "NASDAQ"),
        ("2.625% Notes due 2033", "MSFT", "NASDAQ"),
        ("3.125% Notes due 2028", "MSFT", "NASDAQ"),
    ]
    got, _ = run([cover(1, "2021-01-26", *rows, form="10-Q"), cover(2, "2021-04-27", *rows)])
    titles = sorted(c.title for c in got.values())
    assert len(got) == 3 and titles == sorted(t for t, _, _ in rows)
    assert {c.category for c in got.values()} == {"common", "debt"}
    assert all(c.symbol is None for c in got.values())  # the shared symbol names none of them


def test_a_form_25_filed_the_day_of_a_cover_ends_the_class_that_cover_lists():
    # G-1g draw, 14 Dec: Acacia's (a)(3) Form 25 came the day of its first cover
    gone = F25(accession_number="0001354457-21-000281", form_type="25-NSE", classes="common",
               filing_date=date(2021, 3, 1), description="Common Stock")  # fmt: skip
    got, unmatched = run([cover(1, "2021-03-01", ("Common Stock", "ACIA", "NASDAQ"), form="10-K")],
                         [gone])  # fmt: skip
    assert unmatched == [] and spans(got["ACIA"])[0][1] == "2021-03-11"


def test_a_two_digit_maturity_year_names_the_class():
    # G-1g draw, 14 Dec: Apple's "senior Notes Due 22"
    rows = [("1.000% Notes due 2022", None, "NASDAQ"), ("1.375% Notes due 2024", None, "NASDAQ")]
    f25 = F25(accession_number="0001354457-22-000638", form_type="25-NSE", classes="debt",
              filing_date=date(2022, 11, 9), description="senior Notes Due 22",
              rule_provision="17 CFR 240.12d2-2(a)(2)")  # fmt: skip
    got, _ = run([cover(1, "2022-10-28", *rows, form="10-K")], [f25])
    assert spans(got["t-1-000-notes-due-2022"])[0][1] == "2022-11-19"
    assert spans(got["t-1-375-notes-due-2024"])[0][1] is None
    assert cs.category("Rights to acquire one-sixteenth of one Class A ordinary share") == "rights"


def test_a_class_listed_on_two_exchanges_keeps_both_listings():
    # G-1g draw, 14 Dec: Abbott lists ABT on NYSE and Chicago on every cover
    t = "Common Shares, Without Par Value"
    both = [(t, "ABT", "CHX"), (t, "ABT", "NYSE")]
    chicago_gone = F25(
        accession_number="0000000042-25-900030",
        form_type="25-NSE",
        classes="common",
        filing_date=date(2025, 7, 1),
        description=t,
        exchange="NYSE Texas, Inc.",
        rule_provision="17 CFR 240.12d2-2(b)",
    )
    got, _ = run([cover(1, "2024-02-16", *both, form="10-K"), cover(2, "2024-05-02", *both[::-1]),
                  cover(3, "2024-07-31", *both)], [chicago_gone])  # fmt: skip
    runs = sorted(
        (s.exchange, s.frm.isoformat(), s.to and s.to.isoformat()) for s in got["ABT"].listed
    )
    assert runs == [("CHX", "2024-02-16", "2025-07-11"), ("NYSE", "2024-02-16", None)]
    # a Form 25 that names no exchange cannot tell the two listings apart: it ends neither
    vague = F25(
        accession_number="0000000042-25-900031",
        form_type="25",
        classes="common",
        filing_date=date(2025, 7, 1),
        description=t,
        rule_provision=None,
    )
    got, _ = run([cover(1, "2024-02-16", *both, form="10-K")], [vague])
    assert all(s.to is None for s in got["ABT"].listed)


def test_n_a_is_no_class_and_glued_series_and_includes_are_read():
    # G-1g draw, 14 Dec: "N/A" became a class; "SeriesFperpetual..." stated no series; "Shares
    # of Class A common stock includes part of the units" read as units
    got, _ = run([cover(1, "2024-05-15", ("N/A", None, None), form="10-K")])
    assert got == {}
    f0 = ("Series F perpetual preferred shares of beneficial interest, $.01 par value", "AMH-F",
          "NYSE")  # fmt: skip
    g0 = ("Series G perpetual preferred shares of beneficial interest, $.01 par value", "AMH-G",
          "NYSE")  # fmt: skip
    f = ("SeriesFperpetualpreferredsharesofbeneficialinterest,$.01parvalue", "AMH-F", "NYSE")
    g = ("SeriesGperpetualpreferredsharesofbeneficialinterest,$.01parvalue", "AMH-G", "NYSE")
    paid = F25(
        accession_number="0000876661-22-000395",
        form_type="25-NSE",
        classes="preferred",
        filing_date=date(2022, 5, 5),
        rule_provision="17 CFR 240.12d2-2(a)(1)",
        description="5.875% Series F Cumulative Redeemable Perpetual Preferred Shares",
    )
    got, _ = run([cover(1, "2021-11-05", f0, g0), cover(2, "2022-02-25", f, g, form="10-K")],
                 [paid])  # fmt: skip
    assert spans(got["AMHF"])[0][1] == "2022-05-15" and spans(got["AMHG"])[0][1] is None
    assert cs.category("Shares of Class A common stock includes part of the units") == "common"


def test_a_maturity_day_tells_two_floating_notes_apart_and_a_one_day_span_is_none():
    # G-1g draw, 14 Dec: Honda's April 29 Form 25 also ended its May 29 note; MTAL's two covers
    # of one day named two exchanges, an empty listing
    apr = ("Floating Rate Medium-Term Notes, Series A Due April 29, 2026", "HMC/26G", "NYSE")
    may = ("Floating Rate Medium-Term Notes, Series A Due May 29, 2026", "HMC/26H", "NYSE")
    f25 = F25(
        accession_number="0000876661-26-000373",
        form_type="25-NSE",
        classes="debt",
        filing_date=date(2026, 4, 29),
        rule_provision="17 CFR 240.12d2-2(a)(2)",
        description="Floating Rate Medium-Term Notes, Series A due April 29, 2026",
    )
    got, _ = run([cover(1, "2026-02-11", apr, may)], [f25])
    assert spans(got["HMC26G"])[0][1] == "2026-05-09" and spans(got["HMC26H"])[0][1] is None
    t = "Class A ordinary shares, included as part of the units"
    got, _ = run([cover(1, "2021-09-10", (t, "MTAL", "NASDAQ"), form="10-Q"),
                  cover(2, "2021-09-10", (t, "MTAL", "NYSE"), form="10-K")])  # fmt: skip
    assert [(s.exchange, s.frm.isoformat(), s.to) for s in got["MTAL"].listed] == [
        ("NYSE", "2021-09-10", None)
    ]


def test_a_trailing_series_closes_its_class_and_a_series_qualifier_stays_with_it():
    # G-1g census, 14 Dec: Fifth Third lists "... Preferred Stock, Series I Depositary Shares
    # ...", each series after its own class; Morgan Stanley's "Global Medium-Term Notes, Series
    # A, Fixed Rate ... Due 2026" is one class
    d = ("Common Stock, without par value Depositary Shares Representing a 1/1000th Interest in a "
         "Share of 6.625% Non-Cumulative Perpetual Preferred Stock, Series I Depositary Shares "
         "Representing a 1/1000th Interest in a Share of 4.95% Non-Cumulative Perpetual Preferred "
         "Stock, Series K")  # fmt: skip
    assert [p[-8:] for p in cs._parts(d)] == ["Series I", "Series K"]
    # before modifiers a series leads the next class (Stratus Properties, G-1g census, 14 Dec)
    assert cs._parts("Common Stock, Series A Cumulative Perpetual Preferred Stock") == [
        "Common Stock", "Series A Cumulative Perpetual Preferred Stock"]  # fmt: skip
    assert cs._parts("Guarantor of Global Medium-Term Notes, Series A, Fixed Rate Step-Up Senior "
                     "Notes Due 2026")[0].endswith("Due 2026")  # fmt: skip
    notes = [("Global Medium-Term Notes, Series A, Floating Rate Notes Due 2029", "MS29", "NYSE"),
             ("Global Medium-Term Notes, Series A, Fixed Rate Step-Up Senior Notes Due 2026",
              "MS26", "NYSE")]  # fmt: skip
    f25 = F25(accession_number="0000000042-26-900040", form_type="25-NSE", classes="debt",
              filing_date=date(2026, 2, 23), rule_provision="17 CFR 240.12d2-2(a)(2)",
              description="Guarantor of Global Medium-Term Notes, Series A, Fixed Rate Step-Up "
              "Senior Notes Due 2026")  # fmt: skip
    got, _ = run([cover(1, "2026-02-01", *notes, form="10-K")], [f25])
    assert spans(got["MS26"])[0][1] == "2026-03-05" and spans(got["MS29"])[0][1] is None


def test_a_form_25_ends_a_class_by_its_symbol_or_as_the_one_class_its_one_part_names():
    # the fallback (PM, 14 Dec, after the G-1g census): FedEx's twin 1.300% notes, told apart by
    # the symbol the Form 25 states
    twins = [
        ("1.300% Notes due 2031", "FDX 31", "NYSE"),
        ("1.300% Notes due 2031", "FDX 31B", "NYSE"),
    ]
    paid = F25(accession_number="0000876661-26-000461", form_type="25-NSE", classes="debt",
               filing_date=date(2026, 5, 28), rule_provision="17 CFR 240.12d2-2(a)(1)",
               description="1.300% Notes due 2031 (Security Symbol: FDX 31, CUSIP: "
               "31428XBX3)")  # fmt: skip
    got, _ = run([cover(1, "2026-03-19", *twins, form="10-K")], [paid])
    assert spans(got["FDX31"])[0][1] == "2026-06-07" and spans(got["FDX31B"])[0][1] is None
    # one part, one open class of its kind that agrees with it
    rows = [("Common Stock, $0.0001 par value", "IEA", "NASDAQ"),
            ("Warrants for Common Stock", "IEAWW", "NASDAQ")]  # fmt: skip
    wts = F25(accession_number="0001354457-22-000561", form_type="25-NSE", classes="warrants",
              filing_date=date(2022, 10, 7), description="Warrants")  # fmt: skip
    got, _ = run([cover(1, "2022-08-09", *rows)], [wts])
    assert {k: spans(c)[0][1] for k, c in got.items()} == {"IEA": None, "IEAWW": "2022-10-17"}


@pytest.mark.parametrize(
    ("rows", "classes", "description"),
    [
        # several parts and no symbol (Walmart's move to Nasdaq; a SPAC's liquidation)
        ([("Common Stock", "WMT", "NYSE"), ("1.500% Notes due 2028", "WMT28C", "NYSE")],
         "common,debt", "Common Stock, par value $0.10 per share; 1.500% Notes due 2028"),
        # one run-on part naming two kinds: the head noun does not narrow it to one (Walmart)
        ([("Common Stock", "WMT", "NYSE"), ("1.500% Notes due 2028", "WMT28C", "NYSE")],
         "common,debt", "Common Stock, par value $0.10 per share 1.500% Notes due 2028"),
        ([("Class A ordinary shares included as part of the units", "DLCA", "NASDAQ"),
          ("Units, each consisting of one Class A ordinary share and one-half warrant", "DLCAU",
           "NASDAQ")], "common,units", "Class A Ordinary Shares, Unit"),
        # one part, several open classes of its kind that agree with it (STET; ProShares)
        ([("Class A Warrants", "XWA", "NYSE"),
          ("Warrants, each exercisable for one Class A share", "XW", "NYSE")], "warrants",
         "Class A Warrants"),
        ([("ProShares Short Euro", "EUFX", "NYSEArca"),
          ("ProShares Ultra Euro", "ULE", "NYSEArca")], "fund", "ProShares Short Euro"),
        # the head noun names another kind (Zymeworks: rights, not the common stock)
        ([("Common Shares", "ZYME", "NYSE")], "common,rights", "Common Share Purchase Rights"),
    ],
)  # fmt: skip
def test_otherwise_a_form_25_ends_nothing_and_the_class_is_left_to_the_later_rules(
    rows, classes, description
):
    f25 = F25(accession_number="0000000042-26-900050", form_type="25-NSE", classes=classes,
              filing_date=date(2026, 2, 2), rule_provision="17 CFR 240.12d2-2(a)(1)",
              description=description)  # fmt: skip
    got, unmatched = run([cover(1, "2026-01-05", *rows, form="10-K")], [f25])
    assert unmatched == [f25] and all(spans(c)[0][1] is None for c in got.values())


STALE = "fifteen_months_without_report"


def test_fifteen_months_without_a_periodic_report_end_every_open_class_and_listing():
    # PM, 14 Dec: a delisted or liquidated issuer files no more covers; its classes must not stay
    # issued and listed for ever. The issuer's last 10-Q (no 12(b) class on it) counts as a report
    covers = [cover(1, "2024-02-01", COMMON, NOTES_30, form="10-K")]
    reports = [date(2024, 2, 1), date(2024, 5, 1)]
    got, _ = run(covers, reports=reports, known_through=date(2025, 8, 1))
    for key in ("ABC", "ABC30"):
        (sp,) = got[key].spans
        assert (sp.to, sp.to_basis, sp.cite_to, sp.last_listed) == (
            date(2025, 8, 1),
            STALE,
            None,
            date(2024, 2, 1),
        )
        assert [(r.to, r.to_basis) for r in got[key].listed] == [(date(2025, 8, 1), STALE)]
    # known only through the day before: 15 months have not passed by then (no look-ahead)
    got, _ = run(covers, reports=reports, known_through=date(2025, 7, 31))
    assert got["ABC"].spans[0].to is None and got["ABC"].listed[0].to is None
    # no filing list known: the rule never fires
    got, _ = run(covers, reports=reports, known_through=None)
    assert got["ABC"].spans[0].to is None
    # a list known only to before the 15 months: a later cover is no proof of the gap
    got, _ = run(covers + [cover(2, "2025-10-01", COMMON, form="10-K")], reports=reports,
                 known_through=date(2025, 6, 1))  # fmt: skip
    assert spans(got["ABC"]) == [("2024-02-01", None, "first_loaded", None)]
    assert [
        cs.add_months(date.fromisoformat(d), 15).isoformat()
        for d in ("2024-05-31", "2023-11-30", "2024-12-15")
    ] == ["2025-08-31", "2025-02-28", "2026-03-15"]


def test_a_report_within_fifteen_months_keeps_a_class_and_a_later_cover_starts_it_again():
    covers = [cover(1, "2024-02-01", COMMON, form="10-K")]
    # an amendment within the 15 months is a report
    got, _ = run(covers, reports=[date(2024, 2, 1), date(2025, 4, 30)],
                 known_through=date(2026, 7, 29))  # fmt: skip
    assert got["ABC"].spans[0].to is None
    # an issuer that resumes after the gap: ended at the rule's date, started again by its cover
    got, _ = run(covers + [cover(2, "2026-03-02", COMMON, form="10-K")],
                 reports=[date(2024, 2, 1), date(2026, 3, 2)],
                 known_through=date(2026, 6, 1))  # fmt: skip
    assert spans(got["ABC"]) == [("2024-02-01", "2025-05-01", "first_loaded", STALE),
                                 ("2026-03-02", None, "filing", None)]  # fmt: skip


def test_the_earlier_of_a_form_25_and_the_fifteen_month_end_ends_the_class():
    covers = [cover(1, "2024-02-01", COMMON, form="10-K")]
    early = F25(accession_number="0001354457-25-000100", form_type="25-NSE", classes="common",
                filing_date=date(2025, 4, 1), description="Common Stock")  # fmt: skip
    got, _ = run(covers, [early], reports=[date(2024, 2, 1)], known_through=date(2025, 9, 1))
    assert spans(got["ABC"])[0][1:4:2] == ("2025-04-11", "filing")
    late = F25(accession_number="0001354457-25-000101", form_type="25-NSE", classes="common",
               filing_date=date(2025, 4, 28), description="Common Stock")  # fmt: skip
    got, _ = run(covers, [late], reports=[date(2024, 2, 1)], known_through=date(2025, 9, 1))
    assert spans(got["ABC"])[0][1:4:2] == ("2025-05-01", STALE)


def test_every_node_id_the_graph_generates_fits_the_endpoint_cap():
    # PM, 14 Dec: Microsoft's common stock (68 characters) was served, then refused at 60. Every
    # id family's longest id under the pattern fits NODE_ID_MAX and parses back
    from app.services import graph

    longest = [
        "company:" + "9" * 10, "person:" + "9" * 10, "fund:S" + "9" * 9, "fund:" + "9" * 10,
        "security:US0378331005", "security:" + "9" * 10 + ":0001354457-26-001062",
        "security:" + "9" * 10 + ":cls:" + "A" * 64, "place:US-ABC", "nonprofit:ca:" + "9" * 9
        + "RR" + "9" * 4, "nonprofit:us:" + "9" * 9, "org:" + "9" * 10 + ":s" + "f" * 12,
        "venue:XETA",
    ]  # fmt: skip
    for node in longest:
        assert graph._ID.fullmatch(node) and len(node) <= graph.NODE_ID_MAX, node
    assert graph._ID.fullmatch("security:" + "9" * 10 + ":cls:" + "A" * 65) is None
    # what the cover class generator makes of a very long title or symbol stays inside both
    rows = [("Common Stock " + "with a very long description " * 20, None, "NYSE"),
            ("Warrants", "W" * 90, "NYSE")]  # fmt: skip
    got, _ = run([cover(1, "2026-01-05", *rows, form="10-K")])
    for cls in got.values():
        assert graph._ID.fullmatch(cls.id) and len(cls.id) <= graph.NODE_ID_MAX, cls.id
