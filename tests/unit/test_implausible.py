"""F-001 + F-010 (QA, 22 Dec): the implausible-value check (app/services/implausible.py), with the
figures as stored for the companies QA named."""

from __future__ import annotations

from datetime import date

from app.services.implausible import adjacent, currency, judge

# McDonald's 10-K filed 2026 (0000063908-26-000035), FY2025
MCD = {"net_income": 8_563e6, "eps_diluted": 11.95, "shares_diluted_weighted": 716.4,
       "shares_outstanding": 710_398_642}  # fmt: skip


def test_mcdonalds_diluted_shares_are_1000000_times_below_the_corroborated_cover():
    rule, factor = judge(MCD, "shares_diluted_weighted", 716.4, {})
    assert rule == "S" and 900_000 < factor < 1_100_000


def test_a_wrong_cover_is_never_the_reason():
    # Packaging Corp shape: the cover is 1,000 times too high; EPS x W / N agrees with W
    filing = {"net_income": 805e6, "eps_diluted": 8.93, "shares_diluted_weighted": 90.1e6,
              "shares_outstanding": 90.1e9}  # fmt: skip
    assert judge(filing, "shares_diluted_weighted", 90.1e6, {}) is None


def test_without_eps_and_net_income_the_cover_alone_flags_nothing():
    # round 2: S(b) dropped (a real 32,000-share pre-reorganisation count was flagged)
    assert judge({"shares_outstanding": 50e6}, "shares_basic_weighted", 49_800,
                 {"shares_basic_weighted": [49.5e6]}) is None  # fmt: skip


def test_a_jump_against_adjacent_years_alone_flags_nothing():
    # round 2: J dropped (the adjacent years were as often the odd ones)
    assert judge({}, "shares_basic_weighted", 20_000, {"shares_basic_weighted": [20e6, 21e6]}) \
        is None  # fmt: skip


def test_the_currency_of_a_unit():
    assert [currency(u) for u in ("USD", "USD/shares", "CNY", "shares", None)] == \
        ["USD", "USD", "CNY", None, None]  # fmt: skip


def test_adjacent_years_are_the_fiscal_years_just_before_and_after():
    series = {date(2023, 12, 31): 1.0, date(2024, 12, 31): 2.0, date(2025, 12, 31): 3.0,
              date(2025, 6, 30): 9.0}  # fmt: skip
    assert sorted(adjacent(series, date(2024, 12, 31))) == [1.0, 3.0]
