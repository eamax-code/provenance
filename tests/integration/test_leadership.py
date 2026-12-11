"""K-02 and U-03: an 8-K departure ends an insider role at once; leadership by person."""

from __future__ import annotations

from datetime import date, timedelta

import pytest

from app.db.models import Company, InsiderFiling, OfficerChange, utcnow
from app.services import insiders, leadership

CIK = "0000320193"
TODAY = date.today()


def _filing(db, n, owner, name, title, day, officer=True, director=False):
    db.add(InsiderFiling(
        accession_number=f"0001-26-{n:06d}", issuer_cik=CIK, owner_cik=f"{owner:010d}",
        owner_name=name, is_officer=officer, is_director=director, officer_title=title,
        form_type="4", filing_date=day, source="filing",
    ))  # fmt: skip


def _change(db, n, person, role, kind, day, effective=None, what=None):
    db.add(OfficerChange(
        cik=CIK, accession_number=f"0002-26-{n:06d}", seq=1, filing_date=day, person=person,
        role=role, change_type=kind, effective=effective, verified=True, what=what,
        source_url=f"https://www.sec.gov/Archives/edgar/data/320193/{n}/",
        extractor_version="test",
    ))  # fmt: skip


def test_keys_match_across_forms_and_8ks():
    assert leadership.key_from_filed("COOK TIMOTHY D") == leadership.key_from_text("Tim Cook")
    assert leadership.key_from_text("Luca Maestri, Jr.") == ("maestri", "l")
    assert leadership.effective_date("effective January 1, 2025") == date(2025, 1, 1)
    chair = leadership.ROLES["chair"]
    assert chair.search("Chairman and Chief Executive Officer")
    assert not chair.search("Vice Chair and President") and not chair.search("Vice-Chairman")


@pytest.mark.parametrize("filed,text,same", [
    ("ADAMS KATHERINE L.", "Kate Adams", True),  # kate is in two groups: katherine, catherine
    ("ADAMS CATHERINE", "Kate Adams", True),
    ("ADAMS KATHERINE", "Catherine Adams", False),
    ("COOK STEPHEN", "Steve Cook", True),
    ("COOK STEVEN", "Steve Cook", True),
    ("COOK STEVEN", "Stephen Cook", False),
    ("COOK EDWARD", "Ted Cook", True),
    ("COOK THEODORE", "Ted Cook", True),
])  # fmt: skip
def test_a_nickname_in_two_groups_matches_both(filed, text, same):
    assert (leadership.match_people(filed, text) is not None) is same


def test_departure_ends_the_role_and_leadership_is_by_person(db):
    db.add(Company(cik=CIK, legal_name="Apple Inc.", quality_status="ok",
                   source_url="https://www.sec.gov/", first_detected_at=utcnow()))  # fmt: skip
    _filing(db, 1, 1, "COOK TIMOTHY D", "Chief Executive Officer", TODAY - timedelta(days=30),
            director=True)  # fmt: skip
    _filing(db, 2, 2, "MAESTRI LUCA", "Senior VP, CFO", TODAY - timedelta(days=200))
    _filing(db, 3, 3, "PAREKH KEVAN", "Senior VP, CFO", TODAY - timedelta(days=20))
    _filing(db, 4, 4, "WILLIAMS JEFFREY E", "COO", TODAY - timedelta(days=10))
    _change(db, 1, "Luca Maestri", "Chief Financial Officer", "departure",
            TODAY - timedelta(days=100), "effective December 31, 2024")  # fmt: skip
    _change(db, 2, "Kevan Parekh", "Chief Financial Officer", "appointment",
            TODAY - timedelta(days=100), "effective January 1, 2025")  # fmt: skip
    leave = (TODAY + timedelta(days=60)).strftime("%B %-d, %Y")
    _change(db, 3, "Jeff Williams", "Chief Operating Officer", "retirement",
            TODAY - timedelta(days=5), f"effective {leave}")  # fmt: skip
    db.commit()
    owners = insiders.roles(db, CIK)
    leadership.apply_to_roles(db, CIK, owners)
    by = {o["name_as_filed"]: o for o in owners}
    assert by["MAESTRI LUCA"]["current"] is False  # ended by the 8-K, not by two quiet years
    assert by["MAESTRI LUCA"]["ended"]["basis"] == "8-K item 5.02"
    assert by["WILLIAMS JEFFREY E"]["current"] is True and by["WILLIAMS JEFFREY E"]["leaving_on"]
    # K-02b (PM, 11 Dec): the overview reads roles from the graph's rule; 8-K news is shown as
    # filed, never as a status, so Maestri's departure (an 8-K end, off in the graph) leaves his
    # role in force under the two-year rule
    out = leadership.overview(db, CIK, owners)
    cur = out["current_leadership"]
    assert cur["ceo"]["name"] == "Timothy D Cook" and cur["ceo"]["basis"] == "Form 3/4/5"
    # two CFO titles in force: the more recent filing showing the title wins
    assert cur["cfo"]["name"] == "Kevan Parekh" and cur["cfo"]["basis"] == "Form 3/4/5"
    assert cur["chair"] is None
    people = {p["name"]: p for p in out["people"]}
    # the Form 4 (legal) name, with the 8-K spelling as an alias
    assert "status" not in people["Jeffrey E Williams"] and "leaving_on" not in people[
        "Jeffrey E Williams"]  # fmt: skip
    assert people["Jeffrey E Williams"]["aliases"] == ["Jeff Williams"]
    assert people["Jeffrey E Williams"]["match"]["method"] == "name_nickname"
    assert people["Luca Maestri"]["current"] is True  # roles end only by the filings rules
    assert people["Luca Maestri"]["events"][0]["change"] == "departure"
    assert out["people"][0]["name"] == "Jeffrey E Williams"  # newest event first


def test_apple_cook_and_ternus(db):
    """K-02b: the current CEO and chair come from the titles on Forms 3/4/5 in force, the most
    recent filing showing the title winning; the 8-K announcement is news (people[].events)."""
    db.add(Company(cik=CIK, legal_name="Apple Inc.", quality_status="ok",
                   source_url="https://www.sec.gov/", first_detected_at=utcnow()))  # fmt: skip
    _filing(db, 1, 1, "COOK TIMOTHY D", "Chief Executive Officer", date(2026, 5, 2),
            director=True)  # fmt: skip
    _filing(db, 4, 1, "COOK TIMOTHY D", "Executive Chair", date(2026, 9, 3), director=True)
    _filing(db, 2, 2, "TERNUS JOHN", "Chief Executive Officer", date(2026, 9, 2))
    _filing(db, 3, 3, "LEVINSON ARTHUR D", None, date(2026, 8, 1), officer=False, director=True)
    _change(db, 1, "Tim Cook", "Chief Executive Officer", "role_change", date(2026, 4, 20),
            "September 1, 2026",
            "transitions from Chief Executive Officer to Executive Chair of Board")  # fmt: skip
    _change(db, 2, "John Ternus", "Chief Executive Officer", "appointment", date(2026, 4, 20),
            "September 1, 2026")  # fmt: skip
    db.commit()
    owners = insiders.roles(db, CIK)
    out = leadership.overview(db, CIK, owners, date(2026, 11, 22))
    cur = out["current_leadership"]
    # Cook's CEO title (May) and Ternus's (2 Sep) are both on a filing in force: Ternus's is newer
    assert (cur["ceo"]["name"], cur["ceo"]["since"], cur["ceo"]["basis"]) == (
        "John Ternus", "2026-09-02", "Form 3/4/5")  # fmt: skip
    assert (cur["chair"]["name"], cur["chair"]["title"]) == ("Timothy D Cook", "Executive Chair")
    assert cur["chair"]["reporting_since"] == "2026-05-02"
    cook = next(p for p in out["people"] if p["name"] == "Timothy D Cook")
    assert cook["aliases"] == ["Tim Cook"] and cook["match"]["confidence"] == "high"
    assert cook["events"][0]["change"] == "role_change"
    assert leadership.match_people("COOK TIMOTHY D", "Tim Cook") == ("name_nickname", "high")
    assert leadership.match_people("COOK T", "Tim Cook") == ("name_initial", "medium")
    assert leadership.match_people("COOK THOMAS", "Tim Cook") is None


def test_co_registrants_share_reports(db, client, auth):
    from app.db.models import Filing
    from app.services import company_graph

    for cik, name in (("0000017797", "Duke Energy Corp"), ("0000030371", "Duke Energy Carolinas"),
                      ("0000000099", "Someone Else Inc")):  # fmt: skip
        db.add(Company(cik=cik, legal_name=name, quality_status="ok",
                       source_url="https://www.sec.gov/", first_detected_at=utcnow()))  # fmt: skip
    for cik in ("0000017797", "0000030371"):  # one combined 10-K, two registrants
        db.add(Filing(cik=cik, accession_number="0001326160-26-000010", form_type="10-K",
                      filing_date=TODAY - timedelta(days=60), first_detected_at=utcnow(),
                      quality_status="ok", source_url="https://www.sec.gov/x/"))  # fmt: skip
    db.add(Filing(cik="0000000099", accession_number="0001-26-000555", form_type="4",
                  filing_date=TODAY - timedelta(days=5), first_detected_at=utcnow(),
                  quality_status="ok", source_url="https://www.sec.gov/y/"))  # fmt: skip
    db.commit()
    g = company_graph.build(db, "0000017797", layers=("co_registrants",))
    edges = [e for e in g["edges"] if e["type"] == "co_registrant"]
    assert [e["target"] for e in edges] == ["company:0000030371"]
    assert edges[0]["filings"] == 1 and g["sources"]["co_registrants"]["count"] == 1
