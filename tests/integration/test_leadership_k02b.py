"""K-02b (PM, 11 Dec): the company page's leadership, the insiders list and the graph read roles in
force by one rule (leadership.roles_in_force: Forms 3/4/5, the Section 16 box, the 8-K ends R1-R3,
the two-year rule). 8-K departure news is shown as filed, never as a status."""

from __future__ import annotations

from datetime import timedelta

import pytest

from app.db.models import InsiderFiling, OfficerChange
from app.services import graph, insiders, leadership
from tests.integration.test_connections import AAPL, TODAY, connected  # noqa: F401
from tests.integration.test_knowledge_graph import nb

pytestmark = pytest.mark.usefixtures("connected")
ARCH = "https://www.sec.gov/Archives/edgar/data/320193/x"


@pytest.fixture(autouse=True)
def _fresh():
    graph.clear_cache()
    yield
    graph.clear_cache()


def _filing(db, owner, name, day, title=None, officer=True, director=False, other=None,
            box=None, n=1):  # fmt: skip
    db.add(InsiderFiling(accession_number=f"{owner}-{day:%y}-{n:06d}", issuer_cik=AAPL,
                         owner_cik=owner, owner_name=name, is_officer=officer,
                         is_director=director, officer_title=title, other_text=other,
                         form_type="4", filing_date=day, not_subject_sec16=box,
                         source="filing"))  # fmt: skip


def _news(db, acc, day, person, kind, role, effective, evidence):
    db.add(OfficerChange(cik=AAPL, accession_number=acc, filing_date=day, seq=1, person=person,
                         role=role, change_type=kind, effective=effective, evidence=evidence,
                         verified=True, source_url=ARCH, extractor_version="t"))  # fmt: skip


def _people(db):
    out = leadership.overview(db, AAPL, insiders.roles(db, AAPL))
    return out, {p["match"]["reporting_owner_cik"]: p for p in out["people"] if p["match"]}


def test_the_census_cases_read_as_the_filings_show(db):
    # each person below was shown ended (or leaving) by an 8-K reading the census found wrong
    d = TODAY - timedelta(days=60)
    cases = [
        ("0000009101", "ADAMS KATHERINE L.", "Kate Adams", "retirement", "late 2026",
         "Ms. Adams will remain at Apple until her retirement in late 2026."),
        ("0000009102", "RIOS BRUNILDA", "Brunilda Rios", "departure", "August 8, 2025",
         "Ms. Rios will continue to serve as a Senior Vice President of the Company."),
        ("0000009103", "HEARNE ANDREW NIGEL", "A. Nigel Hearne", "departure", "October 1, 2024",
         "Mr. Hearne will assume the role of Executive Vice President, Senior Advisor."),
        ("0000009104", "LIEBMAN STEPHANIE", "Stephanie Liebman", "departure",
         "September 12, 2025", "Ms. Liebman will step down as Global Controller."),
    ]  # fmt: skip
    for i, (owner, filed, person, kind, eff, ev) in enumerate(cases):
        _filing(db, owner, filed, d, title="Senior Vice President")
        _news(db, f"0000320193-26-00090{i}", d + timedelta(days=5), person, kind,
              "Senior Vice President", eff, ev)  # fmt: skip
    _filing(db, "0000009105", "WYATT TIM", d, title="SVP, Corp. Dev. and Strategy",
            director=True)  # fmt: skip
    _news(db, "0000320193-26-000909", d + timedelta(days=5), "Tim Wyatt", "departure",
          "member of the Board", "June 28, 2023",
          "Tim Wyatt resigned as a member of the Board and the CMI SPA Committee.")  # fmt: skip
    db.commit()
    _, people = _people(db)
    for owner in ("0000009102", "0000009103", "0000009104", "0000009105"):
        p = people[owner]
        assert "status" not in p and "leaving_on" not in p, owner
        assert p["current"] is True, owner
        officer = next(r for r in p["roles"] if r["role"] == "officer_of")
        assert officer["in_force"] is True and officer["ended"] is None, owner
        assert p["events"][0]["accession_number"].startswith("0000320193-26-"), owner
    # F-086 (PM, 23 Dec): Adams' retirement ("late 2026", no day: its filing date) is later than
    # her last Form 3/4/5, so her entry reads not confirmed; the role is never shown as ended
    adams = people["0000009101"]
    assert adams["withheld"]["reason"] == "change_filed" and adams["current"] is None
    officer = next(r for r in adams["roles"] if r["role"] == "officer_of")
    assert officer["in_force"] is None and officer["ended"] is None
    wyatt = {r["role"]: r["in_force"] for r in people["0000009105"]["roles"]}
    assert wyatt == {"officer_of": True, "director_of": True}


def test_an_ended_role_reads_as_the_graph_history(db):
    # a Section 16 box ends the role; the overview says how and when, as /graph/ does
    _filing(db, "0000009201", "BOX JANE", TODAY - timedelta(days=300), title="CFO")
    _filing(db, "0000009201", "BOX JANE", TODAY - timedelta(days=100), title="CFO", box=True,
            n=2)  # fmt: skip
    _news(db, "0000320193-26-000920", TODAY - timedelta(days=90), "Jane Box", "departure",
          "Chief Financial Officer", "", "Jane Box left.")  # fmt: skip
    db.commit()
    _, people = _people(db)
    p = people["0000009201"]
    (r,) = p["roles"]
    assert p["current"] is False and r["in_force"] is False
    assert (r["ended"]["to"], r["ended"]["to_basis"]) == (
        (TODAY - timedelta(days=100)).isoformat(), "no_longer_subject")  # fmt: skip
    assert (
        r["ended"]["citation"]["accession_number"]
        == f"0000009201-{(TODAY - timedelta(days=100)):%y}-000002"
    )


def test_a_new_ceos_form_3_after_the_old_ceos_last_form_4_picks_the_new_ceo(db):
    _filing(
        db, "0000009301", "OLD CEO", TODAY - timedelta(days=300), title="Chief Executive Officer"
    )
    _filing(db, "0000009302", "NEW CEO", TODAY, title="Chief Executive Officer", n=3)
    db.commit()
    out, _ = _people(db)
    # the old CEOs (this one and the fixture's) stay in force: departure ends are off
    assert out["current_leadership"]["ceo"]["name"] == "Ceo New"
    assert out["current_leadership"]["ceo"]["basis"] == "Form 3/4/5"


@pytest.mark.parametrize("title,other,officer", [
    (None, "Chairman of the Board", False),  # a director-only chair names it in otherText
    ("Executive Chairman", None, True),
])  # fmt: skip
def test_the_chair_is_read_from_the_officer_title_or_other_text(db, title, other, officer):
    _filing(db, "0000009401", "CHAIR PAT", TODAY - timedelta(days=50), title=title,
            officer=officer, director=True, other=other)  # fmt: skip
    db.commit()
    out, _ = _people(db)
    chair = out["current_leadership"]["chair"]
    assert chair is not None and chair["name"] == "Pat Chair"
    assert chair["title"] == (title or other)


def test_the_company_page_insiders_list_and_graph_agree_on_roles_in_force(client, auth, db):
    # the fixture's insiders plus a box end, an expired role and a reopened one
    _filing(db, "0000009501", "BOXED ONE", TODAY - timedelta(days=400), title="CFO")
    _filing(db, "0000009501", "BOXED ONE", TODAY - timedelta(days=200), title="CFO", box=True,
            n=2)  # fmt: skip
    _filing(db, "0000009502", "EXPIRED TWO", TODAY - timedelta(days=900), director=True,
            officer=False)  # fmt: skip
    _filing(db, "0000009503", "BACK THREE", TODAY - timedelta(days=500), director=True,
            officer=False, box=True)  # fmt: skip
    _filing(db, "0000009503", "BACK THREE", TODAY - timedelta(days=30), director=True,
            officer=False, n=2)  # fmt: skip
    db.commit()
    rif = leadership.roles_in_force(db, AAPL)
    page = {(o, r["role"]) for o, e in rif.items() for r in e["roles"] if r["in_force"]}
    kinds = ("officer_of", "director_of", "ten_pct_owner_of")
    edges = nb(client, auth, f"company:{AAPL}", limit=300)["edges"]
    plain = {(e["source"].split(":")[-1], e["kind"]) for e in edges if e["kind"] in kinds}
    assert page == plain and page
    listed = client.get(f"/v1/companies/{AAPL}/insiders", headers=auth).json()["data"]
    assert {i["owner_cik"] for i in listed} == {o for o, _ in page}
    assert {"0000009501", "0000009502"}.isdisjoint({i["owner_cik"] for i in listed})
    assert "0000009503" in {i["owner_cik"] for i in listed}


def test_a_segment_ceo_filing_after_the_company_ceo_is_not_the_ceo(db):
    # K-02c step 1 (PM, 17 Dec), JPMorgan's shape: the company CEO "Chairman & CEO"; a segment head
    # "Co-President; CEO CIB" files later (both after the fixture's officers). The CEO is the
    # company's, and the chair stays the same person
    _filing(db, "0000009501", "DIMON JAMES", TODAY - timedelta(days=2), title="Chairman & CEO",
            director=True)  # fmt: skip
    _filing(db, "0000009502", "PETNO DOUGLAS B", TODAY,
            title="Co-President; CEO CIB", n=2)  # fmt: skip
    db.commit()
    out, _ = _people(db)
    assert out["current_leadership"]["ceo"]["name"] == "James Dimon"
    assert out["current_leadership"]["chair"]["name"] == "James Dimon"
