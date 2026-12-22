"""F-006 (QA, 22 Dec): a company-year (mart_company_period, the overview's years) is dated by the
company's own fiscal year end when one fiscal year holds two annual period ends more than a week
apart. Dates and values are the stored facts of each company (fiscal_year_ends as stored)."""

from __future__ import annotations

from datetime import date

from app.services.marts import place

D = date.fromisoformat
TYSON = tuple(map(D, ("2017-09-30", "2018-09-29", "2019-09-28", "2020-10-03")))
SANMINA = tuple(map(D, ("2019-09-28", "2020-10-03", "2021-10-02", "2022-10-01")))
MOOG = tuple(map(D, ("2022-10-01", "2023-09-30", "2024-09-28", "2025-09-27")))
FERGUSON = tuple(map(D, ("2023-07-31", "2024-07-31", "2025-07-31")))


def _year(figures, own_ends):
    wide: dict = {}
    for end, metric, value in figures:
        place(wide, ("c", 0), D(end), metric, value, f"src-{metric}-{end}", own_ends)
    return wide[("c", 0)]


def test_tyson_fy2018_is_its_own_year_end_not_a_restated_quarter_balance():
    # the 10-K/A of 2021-02-11 restated quarter-end balances, stored as annual instants
    figures = [("2018-09-29", "revenue", 40_052), ("2018-09-29", "total_assets", 28_987),
               ("2018-12-29", "total_assets", 32_185)]  # fmt: skip
    for order in (figures, figures[::-1]):
        row = _year(order, TYSON)
        assert row["period_end"] == D("2018-09-29")
        assert row["values"] == {"revenue": 40_052, "total_assets": 28_987}


def test_tyson_fy2019_keeps_its_year_end_among_three_quarter_balances():
    figures = [("2019-03-30", "total_assets", 32_305), ("2019-06-29", "total_assets", 33_482),
               ("2019-09-28", "revenue", 42_405), ("2019-09-28", "total_assets", 32_918),
               ("2019-12-28", "total_assets", 33_564)]  # fmt: skip
    row = _year(figures, TYSON)
    assert (row["period_end"], row["values"]) == (
        D("2019-09-28"),
        {"revenue": 42_405, "total_assets": 32_918},
    )


def test_sanmina_fy2020_and_moog_fy2023():
    s = _year([("2021-01-02", "total_assets", 3_793_511), ("2020-10-03", "revenue", 6_950_208),
               ("2020-10-03", "total_assets", 3_772_656)], SANMINA)  # fmt: skip
    assert (s["period_end"], s["values"]["total_assets"]) == (D("2020-10-03"), 3_772_656)
    assert s["values"]["revenue"] == 6_950_208
    m = _year([("2023-09-30", "revenue", 3_316_190), ("2023-09-30", "total_assets", 3_768_347),
               ("2023-12-30", "total_assets", 3_980_265)], MOOG)  # fmt: skip
    assert (m["period_end"], m["values"]) == (
        D("2023-09-30"),
        {"revenue": 3_316_190, "total_assets": 3_768_347},
    )


def test_ferguson_fy2025_is_the_year_to_july_not_the_transition_period_balance():
    # Ferguson moved its year end to December: the 10-KT's 2025-12-31 balance is a transition
    # period, not fiscal 2025 (ended 2025-07-31, its 10-K)
    row = _year([("2025-07-31", "revenue", 30_762), ("2025-07-31", "total_assets", 17_729),
                 ("2025-12-31", "total_assets", 17_152)], FERGUSON)  # fmt: skip
    assert (row["period_end"], row["values"]) == (
        D("2025-07-31"),
        {"revenue": 30_762, "total_assets": 17_729},
    )


def test_ends_within_a_week_are_one_year_dated_by_the_later():
    # S-07b: Delta Tucker's 2011 income at December 30, its balance sheet at December 31
    row = _year([("2011-12-30", "net_income", 5), ("2011-12-31", "total_assets", 9)], ())
    assert (row["period_end"], row["values"]) == (
        D("2011-12-31"),
        {"net_income": 5, "total_assets": 9},
    )


def test_a_change_of_year_end_the_company_reports_keeps_the_later_period():
    # both ends are the company's own (or neither is known): the later one, as before
    both = (D("2020-03-31"), D("2020-12-31"))
    for ends in (both, ()):
        row = _year([("2020-03-31", "revenue", 1), ("2020-12-31", "revenue", 2)], ends)
        assert (row["period_end"], row["values"]) == (D("2020-12-31"), {"revenue": 2})
        row = _year([("2020-12-31", "revenue", 2), ("2020-03-31", "revenue", 1)], ends)
        assert (row["period_end"], row["values"]) == (D("2020-12-31"), {"revenue": 2})
