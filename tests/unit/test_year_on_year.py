"""F-002 (QA, 22 Dec): "Revenue growth, latest year" compares the latest fiscal year with the one
just before it, never across a gap (Rio Tinto's 2025 was compared with 2023)."""

from __future__ import annotations

from datetime import date

from app.services.company_overview import year_on_year


def test_consecutive_years_give_the_change():
    assert year_on_year("2025-12-31", 110.0, "2024-12-31", 100.0) == 10.0
    assert year_on_year(date(2025, 9, 27), 90.0, date(2024, 9, 28), 100.0) == -10.0  # 52 weeks
    assert year_on_year("2024-09-28", 106.0, "2023-09-23", 100.0) == 6.0  # a 53-week year


def test_a_gap_or_a_transition_period_gives_none():
    assert year_on_year("2025-12-31", 106.7, "2023-12-31", 100.0) is None  # Rio Tinto shape
    assert year_on_year("2025-12-31", 50.0, "2025-07-31", 100.0) is None  # 5-month transition
    assert year_on_year("2025-12-31", 50.0, "2024-12-31", 0) is None
