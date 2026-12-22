"""Leadership launch fix D (census C0, 22 Dec): an 8-K item 5.02 sentence that reports a change in a
CEO, CFO or chair role withholds the slot (app/services/leadership_withheld.py). Sentences are from
C0's 8-Ks (k02c/launch: the tuning set), shortened where marked."""

from __future__ import annotations

from datetime import date

from app.services.leadership_withheld import reason, surname, withheld

TODAY = date(2026, 12, 22)


def test_the_surname_of_a_reporting_owner():
    assert surname("Umpleby III Donald J") == "Umpleby"
    assert surname("BURNS THOMAS M.") == "BURNS"
    assert surname("Hanley Ronald P O") == "Hanley"
    assert surname("") is None


def test_the_person_leaving_the_role_is_a_departure():
    # Daktronics 8-K 2026-11-30 (shortened): the acting CFO hands over
    t = ("On November 25, 2026, the Board appointed Ms. Sriram Chief Financial Officer and "
         "Treasurer, effective December 10, 2026. On the Effective Date, Mr. Atkins will cease to "
         "serve as Acting Chief Financial Officer.")  # fmt: skip
    assert reason(t, "Atkins Howard I", "cfo", TODAY) == "departure_filed"


def test_leaving_every_office_at_once_is_a_departure_from_each_role():
    # TruGolf 8-K 2026-09-24
    t = ("Departure of Christopher Jones On September 22, 2026, Christopher Jones voluntarily "
         "resigned from all employment and from all officer, director, and committee positions "
         "with the Company and each of its subsidiaries, effective as of such date.")  # fmt: skip
    assert reason(t, "Jones Christopher Jon", "ceo", TODAY) == "departure_filed"
    assert reason(t, "Hirsch Natalie Marie", "ceo", TODAY) is None
    # leaving one committee names no role and not every office
    t = "On May 1, 2026, Christopher Jones resigned from the Audit Committee of the Board."
    assert reason(t, "Jones Christopher Jon", "ceo", TODAY) is None


def test_another_person_appointed_to_the_company_role():
    t = "As previously disclosed, David Rokach was appointed Chief Financial Officer of the Company"
    t += "."
    assert reason(t, "Wolfson Marina", "cfo", TODAY) == "appointment_filed"
    # the role of a unit or subsidiary is not the company's (the K-02c unit rule)
    t = "Mr. Smith was appointed Chief Financial Officer of the Company's Asia Pacific subsidiary."
    assert reason(t, "Wolfson Marina", "cfo", TODAY) is None


def test_a_change_not_yet_in_force_does_not_count():
    # SiriusXM 8-K 2026-11-09 (shortened): Sud succeeds Witz from 1 January 2027
    t = ("Sirius XM Holdings Inc. announced the appointment of Anjali Sud to serve as its Chief "
         "Executive Officer, effective as of January 1, 2027.")  # fmt: skip
    assert reason(t, "Witz Jennifer C", "ceo", TODAY) is None
    assert reason(t, "Witz Jennifer C", "ceo", date(2027, 1, 2)) == "appointment_filed"


def test_undated_sentences_of_an_8k_dating_the_change_later_do_not_count():
    # HP 8-K 2026-11-04 (shortened): a CEO appointment from 4 January 2027, and its pay sentence
    t = ("The Board of Directors appointed Emma Walmsley as Chief Executive Officer of the "
         "Company, effective as of January 4, 2027. In connection with Ms. Walmsley's appointment "
         "as Chief Executive Officer, the Company entered into an offer letter.")  # fmt: skip
    assert reason(t, "BROUSSARD BRUCE D", "ceo", TODAY) is None


def test_the_person_named_with_the_role_without_leaving_is_not_a_change():
    t = "On September 1, 2026, the Board approved an increase in the base salary for our President "
    t += "and Chief Executive Officer, Ramesh Jayaraman."
    assert reason(t, "Jayaraman Ramesh", "ceo", TODAY) is None


def test_a_committee_chair_is_not_the_board_chair():
    t = "Mr. Berry will transition to Chair of the Audit Committee upon Mr. Gill's resignation."
    assert reason(t, "Halligan Brian", "chair", TODAY) is None


def test_a_withhold_lapses_when_a_newer_titled_form_is_filed(monkeypatch):
    from app.services import leadership_withheld as W

    row = {"cik": "1", "role": "cfo", "owner_cik": "9", "reason": "departure_filed",
           "after": "2026-09-23", "filing_date": "2026-11-30", "accession_number": "a",
           "source_url": "https://www.sec.gov/Archives/x"}  # fmt: skip
    monkeypatch.setitem(W._CACHE, "rows", {("1", "cfo", "9"): row})
    assert withheld("1", "cfo", "9", "2026-09-23")["reason"] == "departure_filed"
    assert withheld("1", "cfo", "9", "2026-12-01") is None
    assert withheld("1", "ceo", "9", "2026-09-23") is None


def test_a_ceo_whose_latest_form_drops_the_officer_mark_is_withheld():
    from types import SimpleNamespace as R

    from app.services.leadership import title_dropped

    d = date.fromisoformat
    # Berkshire: Buffett's "Chairman and CEO" Form 4 of 2026-03-19, then a director-only one
    a, b = "0000315090-26-000010", "0000315090-26-000020"
    rows = [R(filing_date=d("2026-03-19"), is_officer=True, accession_number=a),
            R(filing_date=d("2026-11-17"), is_officer=False, accession_number=b)]  # fmt: skip
    held = title_dropped("0001067983", rows, "2026-03-19")
    assert held["reason"] == "officer_title_dropped" and held["filing_date"] == "2026-11-17"
    assert held["source_url"].startswith("https://www.sec.gov/Archives/edgar/data/1067983/")
    assert title_dropped("0001067983", rows[:1], "2026-03-19") is None  # still an officer
    assert title_dropped("0001067983", rows, "2026-11-17") is None  # nothing filed after
