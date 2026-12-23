"""F-014: total assets, total liabilities and stockholders' equity at one period end are chosen as
a set that holds together (app.services.balance_identity), on the real figures QA found, and every
surface shows the same choice."""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from types import SimpleNamespace

from app.services import balance_identity as bi

A, L, E, NI = "total_assets", "total_liabilities", "stockholders_equity", "net_income"


def fact(cik, metric, value, accession, filed, form="10-K", unit="USD", end=None,
         period_class="annual"):  # fmt: skip
    return SimpleNamespace(
        cik=cik, metric=metric, value=Decimal(value), unit=unit, accession_number=accession,
        filed_date=date.fromisoformat(filed), form_type=form, period_end=end,
        period_class=period_class, quality_status="ok", derived=False,
        observation_key=f"{accession}:{metric}",
    )  # fmt: skip


def filing(cik, accession, filed, figures: dict, form="10-K", unit="USD"):
    return [fact(cik, m, v, accession, filed, form, unit) for m, v in figures.items()]


def shown(cik: str, facts: list) -> dict:
    """The three figures chosen for one period end: (value, accession), or None for a blank."""
    for f in facts:
        f.period_end = f.period_end or date(2021, 12, 31)
    (picked,) = bi.choose(facts, cik).values()
    return {m: (f.value, f.accession_number) if f is not None else None for m, f in picked.items()}


SU = "0001969863"  # SU Group Holdings, FY2022 (September 30, 2022), HKD
SU24, SU25, SU26 = "0001213900-24-008504", "0001213900-25-007523", "0001753926-26-000125"
SU_AMENDED = "0001753926-26-002040"


def su_fy2022(*later):
    return [
        *filing(SU, SU24, "2024-01-31", {A: "93536089", L: "51875012", E: "40085143",
                                         NI: "7762677", "d_and_a": "3604133"}, "20-F", "HKD"),
        *filing(SU, SU25, "2025-01-28", {E: "41661077", NI: "7762677", "d_and_a": "2253593"},
                "20-F", "HKD"),
        *filing(SU, SU26, "2026-01-16", {E: "41661077"}, "20-F", "HKD"),
        *later,
    ]  # fmt: skip


def test_su_group_fy2022_a_mix_whose_only_complete_set_does_not_close_is_blank():
    # today: assets and liabilities from the 2024 20-F, equity from the 20-F/A (a mix). The only
    # filing with all three, the 2024 20-F, is out by 1,575,934 (minority interests, not stored):
    # round 5 (2) fails, so all three are blank. The 20-F/A's figure is FY2023's (a shifted column)
    amended = fact(SU, E, "56424541", SU_AMENDED, "2026-11-02", "20-F/A", "HKD")
    fy2023 = fact(SU, E, "56424541", SU24, "2024-01-31", "20-F", "HKD", end=date(2023, 9, 30))
    facts = su_fy2022(amended)
    for f in facts:
        f.period_end = date(2022, 9, 30)
    picked = bi.choose([*facts, fy2023], SU)[("annual", "HKD", date(2022, 9, 30))]
    assert picked == {A: None, L: None, E: None}


def test_su_group_fy2023_an_unproven_lone_equity_blanks_the_period():
    # round 4 (3d): the 20-F/A of 2026 gives FY2023 equity 55,313,363 alone; no second filing
    # gives it and nothing proves it wrong (the 2026 20-F's October 1, 2023 opening balance is
    # within a week), so the three are left blank rather than shown either way
    year = {A: "114440119", L: "58015578", E: "56424541", NI: "9697369",
            "profit_loss": "9803144"}  # fmt: skip
    facts = [
        *filing(SU, SU24, "2024-01-31", year, "20-F", "HKD"),
        *filing(SU, SU25, "2025-01-28", year, "20-F", "HKD"),
        *filing(SU, SU26, "2026-01-16", {E: "56424541", NI: "9803144"}, "20-F", "HKD"),
        fact(SU, E, "55313363", SU_AMENDED, "2026-11-02", "20-F/A", "HKD"),
    ]
    assert shown(SU, facts) == {A: None, L: None, E: None}


YADKIN = "0001366367"  # Yadkin Financial


def test_yadkin_2010_a_shifted_column_is_never_a_restatement():
    # the 10-K of 2014 gives 2010 assets and equity that are exactly 2011's (a shifted column):
    # they contradict nothing, so the 2012 10-K's complete set, which closes, is shown
    f12, f13, f14 = "0001366367-12-000010", "0001366367-13-000009", "0001366367-14-000012"
    y2010 = [
        *filing(YADKIN, f12, "2012-02-29", {A: "2300594000", L: "2153137000", E: "147457000",
                                            NI: "-12000"}),
        *filing(YADKIN, f13, "2013-02-28", {A: "2300594000", E: "147457000", NI: "-12000"}),
        *filing(YADKIN, f14, "2014-02-28", {A: "1993188000", E: "140586000"}),
    ]  # fmt: skip
    y2011 = filing(YADKIN, f12, "2012-02-29", {A: "1993188000", L: "1852602000", E: "140586000"})
    for f in y2010:
        f.period_end = date(2010, 12, 31)
    for f in y2011:
        f.period_end = date(2011, 12, 31)
    picked = bi.choose(y2010 + y2011, YADKIN)[("annual", "USD", date(2010, 12, 31))]
    assert {m: (f.value, f.accession_number) for m, f in picked.items()} == {
        A: (Decimal("2300594000"), f12),
        L: (Decimal("2153137000"), f12),
        E: (Decimal("147457000"), f12),
    }


def test_a_set_out_by_less_than_a_tenth_of_a_percent_but_more_than_its_unit_does_not_close():
    # constructed on XBP's 2023 figures: equity -12,500,000 leaves the set 68,000 out (0.07% of
    # assets, 68 units of a thousand); a later 10-K repeats only the equity, so today's figures
    # mix two filings and the only complete set must close exactly: all three blank
    facts = [
        *filing(XBP, "0001558370-24-004558", "2024-04-01",
                {A: "102739000", L: "115307000", E: "-12500000"}),
        fact(XBP, E, "-12500000", "0001558370-25-003247", "2025-03-19"),
    ]  # fmt: skip
    assert shown(XBP, facts) == {A: None, L: None, E: None}


def test_a_mix_with_one_filings_values_is_re_cited_to_that_filing_two_figures_as_two():
    # constructed on XBP's 2023 figures, no liabilities tagged anywhere: assets from the 2024
    # 10-K, equity last given by the 2025 10-K with the same value. No real mix: both are cited
    # to the 2024 10-K, the latest filing that states both, as filed
    f24, f25 = "0001558370-24-004558", "0001558370-25-003247"
    facts = [
        *filing(XBP, f24, "2024-04-01", {A: "102739000", E: "-12568000"}),
        fact(XBP, E, "-12568000", f25, "2025-03-19"),
    ]
    assert shown(XBP, facts) == {A: (Decimal("102739000"), f24),
                                 E: (Decimal("-12568000"), f24)}  # fmt: skip


def test_a_rounded_figure_shown_today_gives_way_to_the_cited_filings_own_value():
    # constructed on XBP's 2023 set: a later filing gives equity as -12,600,000 (its own unit,
    # 100,000); today that rounded figure is shown beside the 2024 10-K's assets and liabilities.
    # Re-cited to the 2024 10-K, its stated -12,568,000 is shown (QA limit 1)
    f24 = "0001558370-24-004558"
    facts = [
        *filing(XBP, f24, "2024-04-01", {A: "102739000", L: "115307000", E: "-12568000"}),
        fact(XBP, E, "-12600000", "0001558370-25-003247", "2025-03-19"),
    ]
    assert shown(XBP, facts)[E] == (Decimal("-12568000"), f24)


def test_a_re_citation_a_later_filing_contradicts_is_not_made():
    # constructed on XBP's 2023 set: the 2025 10-K states equity -14,000,000, the 2026 10-K
    # -12,568,000 again. The 2024 10-K states all three shown figures, but a later filing
    # contradicts its equity (1b), and so every complete set: all three blank
    f24 = "0001558370-24-004558"
    facts = [
        *filing(XBP, f24, "2024-04-01", {A: "102739000", L: "115307000", E: "-12568000"}),
        fact(XBP, E, "-14000000", "0001558370-25-003247", "2025-03-19"),
        fact(XBP, E, "-12568000", "0001104659-26-037421", "2026-03-31"),
    ]
    assert shown(XBP, facts) == {A: None, L: None, E: None}


def test_the_latest_complete_set_that_passes_is_cited():
    # constructed on Yadkin's 2010 figures, given complete by both the 2012 and 2013 10-Ks; the
    # 2014 10-K's shifted column (2011's values) is shown today, so no filing states today's
    # figures and the complete sets are judged: the 2013 10-K's, the latest, is cited
    f12, f13, f14 = "0001366367-12-000010", "0001366367-13-000009", "0001366367-14-000012"
    y2010 = [
        *filing(YADKIN, f12, "2012-02-29", {A: "2300594000", L: "2153137000", E: "147457000"}),
        *filing(YADKIN, f13, "2013-02-28", {A: "2300594000", L: "2153137000", E: "147457000"}),
        *filing(YADKIN, f14, "2014-02-28", {A: "1993188000", E: "140586000"}),
    ]  # fmt: skip
    y2011 = filing(YADKIN, f12, "2012-02-29", {A: "1993188000", L: "1852602000", E: "140586000"})
    for f in y2010:
        f.period_end = date(2010, 12, 31)
    for f in y2011:
        f.period_end = date(2011, 12, 31)
    picked = bi.choose(y2010 + y2011, YADKIN)[("annual", "USD", date(2010, 12, 31))]
    assert {m: f.accession_number for m, f in picked.items()} == {A: f13, L: f13, E: f13}


def test_a_later_figure_within_the_coarser_rounding_unit_does_not_contradict():
    # constructed on XBP's real 2023 set (which closes): a later filing giving equity in hundreds
    # of thousands, -12,600,000, is within its own unit of -12,568,000; -12,700,000 is not
    f24, f25 = "0001558370-24-004558", "0001558370-25-003247"
    year = {A: "102739000", L: "115307000", E: "-12568000"}

    def facts(later):
        return [*filing(XBP, f24, "2024-04-01", year), *filing(XBP, f25, "2025-03-19", year),
                fact(XBP, E, later, "0000000000-26-000001", "2026-03-31")]  # fmt: skip

    assert shown(XBP, facts("-12600000"))[E] == (Decimal("-12568000"), f25)
    assert shown(XBP, facts("-12700000")) == {A: None, L: None, E: None}


XBP = "0001839530"  # XBP Global Holdings, FY2023 (December 31, 2023)


def test_xbp_global_fy2023_a_lone_equity_from_one_later_10k_blanks_the_period():
    # round 4 (3d): the accounting acquirer's equity, from one later 10-K, beside the old
    # entity's balance sheet: neither proven, so all three blank
    f24, f25 = "0001558370-24-004558", "0001558370-25-003247"
    year = {A: "102739000", L: "115307000", E: "-12568000", NI: "-11047000"}
    facts = [
        *filing(XBP, f24, "2024-04-01", year),
        *filing(XBP, f25, "2025-03-19", year),
        fact(XBP, E, "-1244278000", "0001104659-26-037421", "2026-03-31"),
    ]
    assert shown(XBP, facts) == {A: None, L: None, E: None}


AFL = "0000004977"  # Aflac


def test_aflac_2021_a_restated_equity_beside_the_old_balance_sheet_is_blank():
    # today: assets and liabilities from the 2023 10-K, equity (LDTI-restated) from 2025: a mix.
    # The complete sets close, but later filings state another equity (3): all three blank
    f22, f23 = "0000004977-22-000058", "0000004977-23-000055"
    old = {A: "157542000000", L: "124289000000", E: "33253000000", NI: "4325000000"}
    facts = [
        *filing(AFL, f22, "2022-02-23", old),
        *filing(AFL, f23, "2023-02-24", old),
        *filing(AFL, "0000004977-24-000053", "2024-02-22", {E: "17031000000", NI: "4231000000"}),
        fact(AFL, E, "17031000000", "0000004977-25-000047", "2025-02-26"),
    ]
    assert shown(AFL, facts) == {A: None, L: None, E: None}


def test_aflac_2022_a_whole_set_restated_by_a_later_10k_wins():
    f23, f24 = "0000004977-23-000055", "0000004977-24-000053"
    facts = [
        *filing(AFL, f23, "2023-02-24", {A: "131017000000", L: "108652000000",
                                         E: "22365000000"}),
        *filing(AFL, f24, "2024-02-22", {A: "131738000000", L: "111598000000",
                                         E: "20140000000"}),
        fact(AFL, E, "20140000000", "0000004977-25-000047", "2025-02-26"),
        fact(AFL, E, "20140000000", "0001628280-26-011402", "2026-02-25"),
    ]  # fmt: skip
    assert shown(AFL, facts) == {  # the 2024 10-K's set, which later filings repeat
        A: (Decimal("131738000000"), f24),
        L: (Decimal("111598000000"), f24),
        E: (Decimal("20140000000"), f24),
    }


GRINDR = "0001820144"


def test_grindr_fy2021_a_balance_sheet_one_later_filing_gives_blanks_the_period():
    # the 10-K of 2022 is the pre-merger shell's (no revenue); the 10-K of 2023 gives Grindr's
    # assets and liabilities but no equity, and no second filing gives them (round 4, 3d)
    f22, f23 = "0001140361-22-010575", "0001820144-23-000005"
    facts = [
        *filing(GRINDR, f22, "2022-03-22", {A: "284521025", L: "36447246", E: "-36206221",
                                            NI: "23194905"}),
        *filing(GRINDR, f23, "2023-03-17", {A: "449726000", L: "186489000", NI: "5064000"}),
    ]  # fmt: skip
    assert shown(GRINDR, facts) == {
        A: None,
        L: None,
        E: None,
    }  # never the shell's equity beside them


RGA = "0000898174"  # Reinsurance Group of America


def test_reinsurance_group_fy2021_single_filing_restatements_blank_the_period():
    # LDTI: the 10-K of 2024 restates 2021 assets, the 10-K of 2025 equity, each alone and
    # neither given by a second filing (round 4, 3d): all three blank
    f22, f23 = "0000898174-22-000005", "0000898174-23-000046"
    old = {A: "92175000000", L: "79161000000", E: "13014000000", NI: "617000000"}
    f24, f25 = "0000898174-24-000048", "0000898174-25-000027"
    facts = [
        *filing(RGA, f22, "2022-02-25", old),
        *filing(RGA, f23, "2023-02-24", old),
        *filing(RGA, f24, "2024-02-26", {A: "92941000000", NI: "1170000000"}),
        fact(RGA, E, "8180000000", f25, "2025-02-21"),
        fact(RGA, NI, "617000000", "0000898174-26-000017", "2026-04-09", "DEF 14A"),
    ]
    facts = [f for f in facts if f.form_type != "DEF 14A"]  # F-011: proxies are not candidates
    assert shown(RGA, facts) == {A: None, L: None, E: None}


CALLON = "0000928022"


def test_callon_fy2021_a_lone_restated_equity_blanks_the_period():
    # successful efforts adopted 2023: the 10-K of 2024 gives 2021 equity 2,396.5M alone and
    # no second filing gives it (round 4, 3d): all three blank, never the old assets beside it
    f22, f23, f24 = "0000928022-22-000027", "0000928022-23-000017", "0000928022-24-000031"
    old = {A: "5547503000", L: "3681735000", E: "1865768000", NI: "365151000"}
    facts = [
        *filing(CALLON, f22, "2022-02-24", old),
        *filing(CALLON, f23, "2023-02-23", old),
        *filing(CALLON, f24, "2024-02-26", {E: "2396500000", NI: "133561000"}),
    ]
    assert shown(CALLON, facts) == {A: None, L: None, E: None}


XERIANT = "0001481504"  # FY2022 (June 30, 2022): its own filings show the same gap every year


def test_xeriant_fy2022_a_gap_its_own_filings_show_is_unchanged():
    # 6c (PM and QA, 23 Dec): one filing's set is shown as filed whatever its gap
    f22, f23 = "0001477932-22-007622", "0001477932-23-007646"
    facts = [
        *filing(XERIANT, f22, "2022-10-13", {A: "1269676", L: "4231381", E: "-164094",
                                             NI: "-15882195"}),
        *filing(XERIANT, f23, "2023-10-16", {A: "1269676", L: "4231381", E: "-164094",
                                             NI: "-13301270"}),
    ]  # fmt: skip
    assert shown(XERIANT, facts) == {A: (Decimal("1269676"), f23), L: (Decimal("4231381"), f23),
                                     E: (Decimal("-164094"), f23)}  # fmt: skip


def test_one_filings_set_with_a_negative_gap_within_its_assets_stays():
    # constructed on Xeriant's assets: a negative gap smaller than total assets (negative
    # minority interests, as at Hilton 2015) is kept as filed
    f23 = "0001477932-23-007646"
    facts = filing(XERIANT, f23, "2023-10-16", {A: "1269676", L: "1500000", E: "-100000"})
    assert shown(XERIANT, facts) == {A: (Decimal("1269676"), f23), L: (Decimal("1500000"), f23),
                                     E: (Decimal("-100000"), f23)}  # fmt: skip


ORIGINCLEAR = "0001419793"
KAYA = "0001530746"  # Kaya Holdings
AMERICAN_OCEAN = "0000798528"  # American Ocean Minerals


def test_originclear_q1_2023_a_positive_gap_larger_than_its_assets_stays():
    # PM 23 Dec: assets above liabilities plus equity, even by more than the assets, is
    # mezzanine or temporary equity (redeemable preferred), right as filed: shown
    f = "0001213900-23-042005"
    facts = _at(filing(ORIGINCLEAR, f, "2023-05-22", {A: "5477191", L: "22449665",
                                                      E: "-26959246"}, "10-Q"),
                date(2023, 3, 31), "quarterly")  # fmt: skip
    assert shown(ORIGINCLEAR, facts) == {A: (Decimal("5477191"), f), L: (Decimal("22449665"), f),
                                         E: (Decimal("-26959246"), f)}  # fmt: skip


def test_kaya_and_american_ocean_negative_gaps_larger_than_their_assets_stay():
    # 6c (QA, 23 Dec): liabilities plus equity above the assets, even by more than the assets,
    # is a negative minority interest the filing does not tag: right as filed, shown
    kf, af = "0001903596-25-000287", "0001193125-19-292364"
    kaya = _at(filing(KAYA, kf, "2025-05-21", {A: "197289", L: "18994740", E: "-16659235"},
                      "10-Q"), date(2025, 3, 31), "quarterly")  # fmt: skip
    ocean = _at(filing(AMERICAN_OCEAN, af, "2019-11-14", {A: "4778568", L: "54537837",
                                                          E: "-27030941"}, "10-Q"),
                date(2019, 9, 30), "quarterly")  # fmt: skip
    assert shown(KAYA, kaya) == {A: (Decimal("197289"), kf), L: (Decimal("18994740"), kf),
                                 E: (Decimal("-16659235"), kf)}  # fmt: skip
    assert shown(AMERICAN_OCEAN, ocean) == {A: (Decimal("4778568"), af),
                                            L: (Decimal("54537837"), af),
                                            E: (Decimal("-27030941"), af)}  # fmt: skip


AI_ERA = "0001605331"


def test_ai_era_2015_a_liabilities_equity_pair_beside_stated_cash_is_an_adjustment_column():
    # 6c F-058 (QA, 23 Dec): the 10-K of 2016 gives liabilities 6,779 and equity -6,779 for
    # August 31, 2015, but also cash of 5,857, so the pair is not a shell's balance sheet: it is
    # the adjustment column 5R took it for, and the 2015 10-K's set stays
    f15 = "0001605331-15-000013"
    facts = [
        *filing(AI_ERA, f15, "2015-10-01", {A: "15627", L: "22406", E: "-6779"}),
        *filing(AI_ERA, "0001640334-16-002243", "2016-12-16",
                {L: "6779", E: "-6779", "cash_and_equivalents": "5857"}),
    ]  # fmt: skip
    for f in facts:
        f.period_end = date(2015, 8, 31)
    assert shown(AI_ERA, facts) == {A: (Decimal("15627"), f15), L: (Decimal("22406"), f15),
                                    E: (Decimal("-6779"), f15)}  # fmt: skip


NEW_CONCEPT = "0000105744"  # New Concept Energy
BOFA = "0000070858"  # Bank of America
KOPIN = "0000771266"
HB_FULLER = "0000039368"


def _year_and_later_10q(cik, end, year: dict, later: list[tuple[str, str, dict]], twice=False):
    """A 10-K's set for the year end (and, twice, the next 10-K's same set), then later 10-Qs'
    figures for the same date (period class quarterly: F-057's other class)."""
    facts = _at(filing(cik, f"{cik[-6:]}-K1", "2012-03-30", year), end)
    if twice:
        facts += _at(filing(cik, f"{cik[-6:]}-K2", "2013-03-29", year), end)
    for acc, filed, figures in later:
        facts += _at(filing(cik, acc, filed, figures, "10-Q"), end, "quarterly")
    return facts


def shown_year(cik: str, facts: list, end: date) -> dict:
    """The annual row's three figures: value, or None for a blank."""
    picked = bi.choose(facts, cik)[("annual", "USD", end)]
    return {m: f.value if f is not None else None for m, f in picked.items()}


def test_new_concept_energy_2011_a_later_figure_1000_times_off_and_outnumbered_is_a_slip():
    # 6c (b): a later 10-Q's 13,450 against 13,450,000, which two 10-Ks state: the 10-Q's
    # figure is the slip, the set stays
    end = date(2011, 12, 31)
    year = {A: "13450000", L: "3450000", E: "10000000"}
    facts = _year_and_later_10q(
        NEW_CONCEPT, end, year, [("NCE-Q1", "2013-05-15", {A: "13450"})], twice=True
    )
    assert shown_year(NEW_CONCEPT, facts, end) == {m: Decimal(v) for m, v in year.items()}


def test_bank_of_america_2008_a_later_assets_tagged_zero_is_a_slip():
    # 6c (a): a later figure of zero contradicts nothing
    end = date(2008, 12, 31)
    year = {A: "1817943000000", L: "1640891000000", E: "177052000000"}
    facts = _year_and_later_10q(
        BOFA, end, year, [("BAC-Q1", "2012-05-08", {A: "0", L: "1640891000000"})]
    )
    assert shown_year(BOFA, facts, end) == {m: Decimal(v) for m, v in year.items()}


def test_kopin_2015_a_later_total_below_its_own_current_assets_is_a_slip():
    # 6c (c): a later 10-Q tags total assets of 2.7M beside its own current assets of 98M: the
    # 10-Q's total is the slip, the year's set stays
    end = date(2015, 12, 26)
    year = {A: "131532000", L: "20101000", E: "111431000"}
    later = [("KOPN-Q1", "2016-05-10", {A: "2700000", "current_assets": "98000000"})]
    facts = _year_and_later_10q(KOPIN, end, year, later)
    assert shown_year(KOPIN, facts, end) == {m: Decimal(v) for m, v in year.items()}


def test_hb_fuller_november_2013_the_shown_value_is_the_slip_and_stays_blank():
    # 6c (b) the other way: the 10-K's 1,873,028 against 1,873,028,000 in two later 10-Qs;
    # more filings state the scaled value, so the shown value is the slip: blank
    end = date(2013, 11, 30)
    year = {A: "1873028", L: "873028000", E: "1000000000"}
    later = [("FUL-Q1", "2014-04-02", {A: "1873028000"}),
             ("FUL-Q2", "2014-07-02", {A: "1873028000"})]  # fmt: skip
    facts = _year_and_later_10q(HB_FULLER, end, year, later)
    assert shown_year(HB_FULLER, facts, end) == {A: None, L: None, E: None}


def test_a_same_class_slip_does_not_make_5s_show_what_5r_blanks():
    # blank-only: the slips are 6c's (5S) only; a later 10-K's assets of zero contradict in 5R,
    # which blanks the year, so 5S, which would let the zero pass, blanks it too
    end = date(2008, 12, 31)
    year = {A: "1817943000000", L: "1640891000000", E: "177052000000"}
    facts = _year_and_later_10q(BOFA, end, year, [])
    facts += _at(filing(BOFA, "BAC-K3", "2014-02-25", {A: "0", L: "1640891000000"}), end)
    assert shown_year(BOFA, facts, end) == {A: None, L: None, E: None}


# --- round 4 (PM 23 Dec, after QA's census of round 3) ---------------------------------------


def _at(facts, end, period_class="annual"):
    for f in facts:
        f.period_end, f.period_class = end, period_class
    return facts


MIMEDX = "0001376339"


def test_mimedx_2015_a_restated_equity_one_filing_gives_blanks_the_period():
    # the 10-K of 2020 restates 2015 equity to 34,724K (from 107,988K); no second filing gives it
    old = {A: "135913000", L: "27925000", E: "107988000", NI: "29446000"}
    facts = _at([
        *filing(MIMEDX, "0001376339-16-000138", "2016-02-29", old),
        *filing(MIMEDX, "0001376339-17-000018", "2017-02-22", old),
        *filing(MIMEDX, "0001376339-17-000042", "2017-03-01", old),
        fact(MIMEDX, E, "34724000", "0001376339-20-000009", "2020-03-17"),
    ], date(2015, 12, 31))  # fmt: skip
    assert shown(MIMEDX, facts) == {A: None, L: None, E: None}


MITEL = "0001170534"


def test_mitel_2013_a_revised_equity_one_filing_gives_blanks_the_period():
    old = {A: "620500000", L: "502100000", E: "118400000"}
    facts = _at([
        *filing(MITEL, "0001193125-14-124245", "2014-03-31", old, "10-KT"),
        *filing(MITEL, "0001193125-15-064260", "2015-02-26", old),
        fact(MITEL, E, "118400000", "0001193125-16-483558", "2016-02-29"),
        fact(MITEL, E, "108300000", "0001193125-17-065673", "2017-03-01"),
    ], date(2013, 12, 31))  # fmt: skip
    assert shown(MITEL, facts) == {A: None, L: None, E: None}


MMP = "0001424328"  # Multimedia Platforms


def test_multimedia_platforms_q2_2015_a_liabilities_equity_pair_proves_nothing():
    # F-058: liabilities 9,966,174 and equity -9,966,174 in the 10-Q/A are no longer a proven
    # adjustment column (liabilities = -equity is a shell with no assets): they contradict the
    # 10-Q's set, and all three are blank (5R kept the 10-Q's set)
    f15 = "0001477932-15-005243"
    facts = _at([
        *filing(MMP, f15, "2015-08-14", {A: "2644844", L: "725620", E: "1919224"}, "10-Q"),
        *filing(MMP, "0001477932-15-007074", "2015-11-16", {L: "9966174", E: "-9966174"},
                "10-Q/A"),
    ], date(2015, 6, 30), "quarterly")  # fmt: skip
    assert shown(MMP, facts) == {A: None, L: None, E: None}


STAR = "0001210708"  # Star Equity Holdings


def test_star_equity_q1_2017_segment_table_figures_blank_the_period():
    # a 10-Q of 2018 gives Q1 2017 assets 15,803K and equity 8,014K from segment and region
    # tables; one filing, not proven either way (3d)
    facts = _at([
        *filing(STAR, "0001210708-17-000014", "2017-05-04",
                {A: "104619000", L: "62784000", E: "41835000"}, "10-Q"),
        *filing(STAR, "0001210708-18-000037", "2018-05-15", {A: "15803000", E: "8014000"},
                "10-Q"),
    ], date(2017, 3, 31), "quarterly")  # fmt: skip
    assert shown(STAR, facts) == {A: None, L: None, E: None}


FORD = "0000037996"


def test_ford_2011_restated_equity_is_never_shown_beside_an_older_filings_assets():
    # the 10-K of 2015 restates 2011 equity to 14,778M (stored alone: its 178,420M assets are not
    # tagged as Assets for 2011); the 10-K of 2014 gives assets 177,386M alone. Round 3 showed
    # 14,778M beside 177,386M. Neither is given by a second filing: all three blank (3d)
    old = {A: "178348000000", L: "163277000000", E: "15028000000"}
    facts = _at([
        *filing(FORD, "0000037996-12-000007", "2012-02-21", old),
        *filing(FORD, "0000037996-13-000014", "2013-02-19", old),
        *filing(FORD, "0000037996-14-000010", "2014-02-18", {A: "177386000000",
                                                              E: "15028000000"}),
        fact(FORD, E, "14778000000", "0000037996-15-000013", "2015-02-13"),
    ], date(2011, 12, 31))  # fmt: skip
    picked = shown(FORD, facts)
    assert picked == {A: None, L: None, E: None}


AMEX = "0000004962"


def test_american_express_q2_2015_figures_rounded_to_billions_keep_the_exact_ones():
    # a 10-Q of 2016 gives Q2 2015 assets 157.0B and equity 22.0B (its segment table's billions)
    # where the Q2 10-Q filed 157,152M and 21,885M: the same figures rounded (2), not new ones
    f15 = "0001193125-15-267714"
    facts = _at([
        *filing(AMEX, f15, "2015-07-29", {A: "157152000000", L: "135267000000",
                                          E: "21885000000"}, "10-Q"),
        *filing(AMEX, "0001193125-16-657869", "2016-07-26", {A: "157000000000",
                                                             E: "22000000000"}, "10-Q"),
    ], date(2015, 6, 30), "quarterly")  # fmt: skip
    assert shown(AMEX, facts) == {A: (Decimal("157152000000"), f15),
                                  L: (Decimal("135267000000"), f15),
                                  E: (Decimal("21885000000"), f15)}  # fmt: skip


MEDINNOV = "0001093248"  # Medical Innovation Holdings, FY2011 (April 30, 2011)


def test_medical_innovation_2011_never_shows_the_later_equity_beside_the_old_set():
    # today: assets and liabilities from the 10-K of 2012, equity -2,237,973 from the 10-K of
    # 2013 and its amendments (a mix). The 2012 set closes (-2,244,973), but later filings state
    # another equity: all three blank, never -2,237,973 beside 580,285 and 2,825,258
    f12 = "0001072588-12-000105"
    facts = _at([
        *filing(MEDINNOV, f12, "2012-08-14", {A: "580285", L: "2825258", E: "-2244973"}),
        fact(MEDINNOV, E, "-2237973", "0001072588-13-000093", "2013-08-13"),
        fact(MEDINNOV, E, "-2237973", "0001072588-13-000100", "2013-09-06", "10-K/A"),
        fact(MEDINNOV, E, "-2237973", "0001072588-13-000104", "2013-09-27", "10-K/A"),
    ], date(2011, 4, 30))  # fmt: skip
    picked = shown(MEDINNOV, facts)
    assert picked == {A: None, L: None, E: None}
    assert all(f is None or f[0] != Decimal("-2237973") for f in picked.values())


TODOS = "0001645260"


def test_todos_2018_a_mix_whose_set_does_not_close_is_blank():
    # today: assets from the 20-F/A of 2020, liabilities 373,000 (a royalty-commitment total)
    # from the 20-F of 2019, equity from the 10-K of 2021 (a mix of three). The 2019 20-F's set
    # is out by 1,042,059: all three blank
    facts = _at([
        *filing(TODOS, "0001213900-19-005040", "2019-03-28",
                {A: "199125", L: "373000", E: "-1215934"}, "20-F"),
        *filing(TODOS, "0001493152-20-011206", "2020-06-15", {A: "199125", E: "-1215934"}, "20-F"),
        *filing(TODOS, "0001493152-20-014849", "2020-08-06", {A: "199125", E: "-1215934"},
                "20-F/A"),
        fact(TODOS, E, "-1216000", "0001493152-21-009396", "2021-04-21"),
    ], date(2018, 12, 31))  # fmt: skip
    assert shown(TODOS, facts) == {A: None, L: None, E: None}


CASS = "0000708781"


def test_cass_2017_a_set_a_later_10k_revises_is_blank():
    # the 2018 10-K's set, the 2019 10-K's grossed-up set (1,657,209K), then the 2020 10-K back
    # to 1,603,209K: every complete set is contradicted by a later filing, so all three blank
    f18, f19, f20 = "0001206774-18-000614", "0001206774-19-000648", "0001206774-20-000650"
    facts = _at([
        *filing(CASS, f18, "2018-02-28", {A: "1603209000", L: "1378121000", E: "225088000"}),
        *filing(CASS, f19, "2019-03-01", {A: "1657209000", L: "1432121000", E: "225088000"}),
        *filing(CASS, f20, "2020-02-28", {A: "1603209000", E: "225088000"}),
        *filing(CASS, "0001206774-20-000716", "2020-03-06", {A: "1603209000", E: "225088000"},
                "10-K/A"),
        fact(CASS, E, "225088000", "0001206774-21-000530", "2021-02-26"),
    ], date(2017, 12, 31))  # fmt: skip
    assert shown(CASS, facts) == {A: None, L: None, E: None}


NWBI = "0001471265"  # Northwest Bancshares


def test_northwest_2012_a_revision_within_a_fifth_of_a_percent_still_contradicts():
    # the 10-Ks of 2013 and 2014 give a set that closes; the 10-K of 2015 revises assets and
    # equity by 0.018%, beyond the filing's rounding unit (thousands): all three blank
    f13, f14 = "0001104659-13-016545", "0001104659-14-014649"
    old = {A: "7942600000", L: "6814131000", E: "1128469000"}
    facts = _at([
        *filing(NWBI, f13, "2013-03-01", old),
        *filing(NWBI, f14, "2014-02-28", old),
        *filing(NWBI, "0001104659-15-014991", "2015-02-27", {A: "7941163000", E: "1127032000"}),
        fact(NWBI, E, "1127032000", "0001471265-16-000006", "2016-02-29"),
    ], date(2012, 12, 31))  # fmt: skip
    assert shown(NWBI, facts) == {A: None, L: None, E: None}


def test_one_filings_figures_are_left_as_filed():
    # A: where each figure's latest filing is the same filing, nothing is mixed: shown as filed,
    # two of three included (Xeriant's set with its own gap is the three-figure case)
    only = filing(MEDINNOV, "0001093248-14-000001", "2014-08-14", {A: "580285", E: "-2244973"})
    for f in only:
        f.period_end = date(2011, 4, 30)
    assert shown(MEDINNOV, only) == {A: (Decimal("580285"), "0001093248-14-000001"),
                                     E: (Decimal("-2244973"), "0001093248-14-000001")}  # fmt: skip


TARGET = "0000027419"


def test_target_january_2015_a_quarterly_row_a_later_10k_restates_is_blank():
    # F-057: the 10-Qs of 2015 show assets 41,404M at January 31, 2015; the 10-K of March 2016
    # restates them to 41,172M. A later filing of either period class contradicts: blank
    end = date(2015, 1, 31)
    q = _at(
        [
            *filing(
                TARGET,
                "0000027419-15-000018",
                "2015-05-28",
                {A: "41404000000", E: "13997000000"},
                "10-Q",
            ),
            *filing(
                TARGET,
                "0000027419-15-000036",
                "2015-11-25",
                {A: "41404000000", E: "13997000000"},
                "10-Q",
            ),
            fact(TARGET, E, "13997000000", "0000027419-16-000058", "2016-08-24", "10-Q"),
        ],
        end,
        "quarterly",
    )
    a = _at([
        *filing(TARGET, "0000027419-15-000012", "2015-03-13", {A: "41404000000",
                                                                E: "13997000000"}),
        *filing(TARGET, "0000027419-16-000043", "2016-03-11", {A: "41172000000",
                                                                E: "13997000000"}),
    ], end)  # fmt: skip
    picked = bi.choose(q + a, TARGET)
    assert picked[("quarterly", "USD", end)] == {A: None, E: None}


TRILLIANT = "0001378948"


def test_trilliant_december_2012_liabilities_and_equity_pair_proves_nothing():
    # F-058: a later 10-Q gives liabilities 4,104,043 and equity -4,103,983 (a shell: assets 60);
    # 5R took them for an adjustment column and kept the July 10-Q's set; now they contradict it
    end = date(2012, 12, 31)
    facts = _at([
        *filing(TRILLIANT, "0001477932-13-003113", "2013-07-09",
                {A: "60", L: "1649850", E: "-1649790"}, "10-Q"),
        *filing(TRILLIANT, "0001477932-13-003827", "2013-08-16",
                {L: "1649850", E: "-1649790"}, "10-Q"),
        *filing(TRILLIANT, "0001477932-13-004863", "2013-10-28",
                {L: "4104043", E: "-4103983"}, "10-Q"),
    ], end, "quarterly")  # fmt: skip
    assert shown(TRILLIANT, facts) == {A: None, L: None, E: None}


AIG = "0000005272"


def test_aig_2009_assets_an_8k_recast_restates_are_blank():
    # F-057 with QA's reconciliation: an 8-K of May 2012 recasts December 31, 2009 total assets
    # to 838,346M (the 10-K of 2011 gave 847,585M). An 8-K's figures (period class "other")
    # are never shown, but a later one contradicts like a filing of another class
    end = date(2009, 12, 31)
    facts = [
        *_at([fact(AIG, A, "847585000000", "0001047469-11-001283", "2011-02-24")], end),
        *_at([fact(AIG, A, "838346000000", "0001047469-12-005364", "2012-05-04", "8-K")], end,
             "other"),
    ]  # fmt: skip
    picked = bi.choose(facts, AIG)
    assert picked == {("annual", "USD", end): {A: None}}


SEYCHELLE = "0001056757"  # Seychelle Environmental Technologies, February 28, 2017


def test_seychelle_q4_2017_5s_blanks_rather_than_showing_an_earlier_set():
    # round 5R shows the July 2018 10-Q's set (4,301,115 / 619,534 / 3,681,581). The 10-K of
    # May 2019, filed later, states equity 3,020,674 (F-057), which rules it out; the January
    # 2018 10-Q's set would then pass. 5S only blanks: never a set 5R does not show
    end = date(2017, 2, 28)
    old = {A: "3615557", L: "594883", E: "3020674"}
    q = _at(
        [
            *filing(SEYCHELLE, "0001079974-17-000340", "2017-07-17", old, "10-Q"),
            *filing(SEYCHELLE, "0001079974-18-000014", "2018-01-12", old, "10-Q"),
            *filing(
                SEYCHELLE,
                "0001079974-18-000378",
                "2018-07-13",
                {A: "4301115", L: "619534", E: "3681581"},
                "10-Q",
            ),
            fact(SEYCHELLE, E, "3518494", "0001079974-19-000368", "2019-07-19", "10-Q"),
        ],
        end,
        "quarterly",
    )
    a = _at([
        *filing(SEYCHELLE, "0001079974-17-000313", "2017-06-14", old),
        *filing(SEYCHELLE, "0001079974-18-000342", "2018-06-08", old),
        fact(SEYCHELLE, E, "3020674", "0001079974-19-000303", "2019-05-29"),
    ], end)  # fmt: skip
    # the July 2018 and 2019 10-Qs' figures are other periods' values (shifted columns), so the
    # January 2018 set passes once the 10-K rules out the July 2018 one
    shifted = [
        *_at(filing(SEYCHELLE, "0001079974-18-000378", "2018-07-13",
                    {A: "4301115", L: "619534", E: "3681581"}, "10-Q"), date(2018, 5, 31),
             "quarterly"),
        *_at([fact(SEYCHELLE, E, "3518494", "0001079974-19-000368", "2019-07-19", "10-Q")],
             date(2019, 5, 31), "quarterly"),
    ]  # fmt: skip
    picked = bi.choose([*q, *a, *shifted], SEYCHELLE)[("quarterly", "USD", end)]
    assert picked == {A: None, L: None, E: None}


CORNING = "0000024751"  # Corning Natural Gas


def test_corning_2010_total_liabilities_below_current_liabilities_is_blank():
    # F-059: the 10-K/A gives total liabilities 7,971,558 beside current liabilities 11,186,890
    # for September 30, 2010: an impossible total, so the three are blank
    f11, f12 = "0000024751-11-000060", "0000024751-12-000060"
    facts = _at([
        *filing(CORNING, f11, "2011-12-29", {A: "41491639", L: "7971558", E: "13676797",
                                             "current_liabilities": "11186890",
                                             "current_assets": "5759246"}, "10-K/A"),
        fact(CORNING, E, "13676797", f12, "2012-12-28"),
    ], date(2010, 9, 30))  # fmt: skip
    assert shown(CORNING, facts) == {A: None, L: None, E: None}
