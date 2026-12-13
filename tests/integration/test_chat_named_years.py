"""C-17 (PM, 13 Dec 2026): a chat question that names a year asks about that calendar year, and
every window is computed from the caller's today (so a test can pin it), for every intent with a
window: IPOs, filers, filing counts, activist stakes, the insider screen and private raises.

d3c035b fixed private raises; the others fell back to their defaults ("insider buys in 2025" read
the last 30 days, "IPOs in 2025" the last 6 months)."""

from __future__ import annotations

from datetime import date, timedelta

import pytest

from app.services import conversation as cv

TODAY = date(2026, 12, 13)


@pytest.mark.parametrize("text,since,until,label", [
    ("... in 2025", date(2025, 1, 1), date(2025, 12, 31), "2025"),
    ("... in 2026", date(2026, 1, 1), TODAY, "2026"),  # the running year: to today
    ("... during 2024", date(2024, 1, 1), date(2024, 12, 31), "2024"),
    ("... since 2025", date(2025, 1, 1), TODAY, "from 2025-01-01 to 2026-12-13"),
    ("... this year", date(2026, 1, 1), TODAY, "this year"),  # from the given today
    ("... this month", date(2026, 12, 1), TODAY, "this month"),
    ("... in the last 30 days", TODAY - timedelta(days=30), TODAY, "the last 30 days"),
    ("... with no window", TODAY - timedelta(days=45), TODAY, "the default"),
])  # fmt: skip
def test_one_span_for_every_intent(text, since, until, label):
    got = cv.question_span(text, TODAY, 45, "the default")
    assert (got.since, got.until, got.label) == (since, until, label)


def test_this_year_uses_the_given_today_not_the_clock():
    days, label = cv._window("insider buys this year", date(2026, 3, 1))
    assert (days, label) == (59, "this year")  # 1 Jan to 1 Mar 2026, whatever the clock says


def test_insider_screen_names_a_year():
    f = cv.insider_screen_request("Which insiders bought shares in 2025?", TODAY)
    assert (f["since"], f["until"], f["label"]) == (date(2025, 1, 1), date(2025, 12, 31), "2025")
    f = cv.insider_screen_request("Which insiders bought over $1M last month?", TODAY)
    assert f["until"] == TODAY  # relative windows unchanged


def test_activist_stakes_name_a_year():
    f = cv.activist_request("new activist stakes in 2025", TODAY)
    assert (f["since"], f["until"], f["label"]) == (date(2025, 1, 1), date(2025, 12, 31), "2025")
    f = cv.activist_request("new activist stakes this month", TODAY)
    assert (f["since"], f["until"]) == (date(2026, 12, 1), TODAY)


@pytest.mark.parametrize("text,kind", [
    ("Which companies went public in 2025?", "ipos"),
    ("Which companies filed a 424B4 in 2025?", "filers"),
    ("How many 10-K were filed in 2025?", "filing_count"),
])  # fmt: skip
def test_ipos_filers_and_counts_name_a_year(text, kind):
    p = cv.plan(text, None, today=TODAY)
    assert p.kind == kind
    assert (p.since, p.until, p.window_label) == (date(2025, 1, 1), date(2025, 12, 31), "2025")
    assert cv._when(p) == "in 2025"


def test_a_since_label_reads_as_a_range():
    p = cv.plan("Which companies went public since 2025?", None, today=TODAY)
    assert cv._when(p) == "from 2025-01-01 to 2026-12-13"


def test_a_named_year_answers_from_that_year_only(db):
    # the upper bound: filings after the named year are not counted
    from app.db.models import Company, Filing, utcnow

    for i, (cik, day) in enumerate([("0000900001", date(2025, 3, 3)),
                                    ("0000900002", date(2025, 11, 20)),
                                    ("0000900003", date(2026, 2, 2))]):  # fmt: skip
        db.add(Company(cik=cik, legal_name=f"Co {i}", source_url="https://www.sec.gov/",
                       first_detected_at=utcnow(), quality_status="ok"))  # fmt: skip
        db.add(Filing(cik=cik, accession_number=f"{cik}-25-00000{i}", form_type="424B4",
                      filing_date=day, source_url="https://www.sec.gov/Archives/x",
                      first_detected_at=utcnow(), quality_status="ok"))  # fmt: skip
    db.commit()
    from app.services import marts

    marts.build_company_marts(db)  # the filer list names companies from the company mart
    marts.build_filing_activity(db)
    p = cv.plan("Which companies filed a 424B4 in 2025?", None, today=TODAY)
    a = cv.answer(db, p, None, TODAY)
    assert a.answer.startswith("2 companies filed a 424B4 in 2025"), a.answer
    p = cv.plan("How many 424B4 were filed in 2025?", None, today=TODAY)
    assert cv.answer(db, p, None, TODAY).answer.startswith("2 424B4 filings were filed in 2025")
