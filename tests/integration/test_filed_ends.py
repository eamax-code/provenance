"""G-1d part 2 (PM, 11 Dec): roles ended by what an 8-K states (app/services/filed_ends.py), the
5.07 reader (meeting_votes.py), and the point-in-time rule: an end shows from the citing filing's
date, with the stated date kept in ended_on."""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta

import pytest
from sqlalchemy import func, select

from app.db.models import Filing, FilingSection, InsiderFiling, OfficerChange
from app.services import filed_ends, graph
from app.services import meeting_votes as mv
from tests.integration.test_connections import AAPL, TODAY, connected  # noqa: F401
from tests.integration.test_knowledge_graph import _in_force, hist, nb

ARCH = "https://www.sec.gov/Archives/edgar/data/320193/x"


@pytest.fixture(autouse=True)
def _fresh():
    graph.clear_cache()
    yield
    graph.clear_cache()


def test_the_507_reader():
    held = ("The 2025 Annual Meeting of Shareholders (the \"Annual Meeting\") was held on "
            "February 25, 2025. The shareholders elected Arthur D. Levinson.")  # fmt: skip
    on = "On May 5, 2024, the Company held its 2024 Annual Meeting of Stockholders."
    special = "On June 1, 2024, the Company held a special meeting of stockholders."
    undated = "At the Company's annual meeting of stockholders, the following were elected."
    assert mv.annual_meeting_date(held) == date(2025, 2, 25)
    assert mv.annual_meeting_date(on) == date(2024, 5, 5)
    assert mv.annual_meeting_date(special) is None and not mv.is_annual(special)
    assert mv.annual_meeting_date(undated) is None and mv.is_annual(undated)
    # the forms the showcase companies' 5.07s use (G-1d scan, 11 Dec)
    forms = {
        "On June 12, 2024, Caterpillar Inc. (the “Company”) held a virtual 2024 Annual "
        "Shareholders Meeting.": date(2024, 6, 12),
        "On December 13, 2022, Microsoft Corporation (the “Company”) held its 2022 Annual "
        "Shareholders Meeting (the “Annual Meeting”).": date(2022, 12, 13),
        "Exxon Mobil Corporation (the “Company” or “ExxonMobil”) held its Annual Meeting of "
        "Shareholders on May 25, 2022, at which the matters": date(2022, 5, 25),
        "On May 6, 2021, at the Annual General Meeting of Shareholders (the “Annual Meeting”)":
            date(2021, 5, 6),
        "On December 15, 2022, Argo Group (the “ Company ”) held its 2022 Annual General "
        "Meeting of Shareholders": date(2022, 12, 15),
        "On June 5, 2025, Netflix, Inc. (the “Company”) held its 2025 annual meeting of "
        "stockholders": date(2025, 6, 5),
    }  # fmt: skip
    for text, day in forms.items():
        assert mv.annual_meeting_date(text) == day, text
    agm = "At the AGM, shareholders voted on the agenda items described below."
    assert mv.is_annual(agm) and mv.annual_meeting_date(agm) is None  # annual, but undated
    assert mv.meeting_year_named("at the 2025 annual meeting of shareholders") == 2025
    assert mv.meeting_year_named("at the next annual meeting") is None
    assert mv.key_from_filed("GORE ALBERT JR") == mv.key_from_text("Albert Gore, Jr.")
    assert mv.key_from_text("Tim Cook") != mv.key_from_filed("COOK TIMOTHY D")  # no nicknames
    owners = {"1": "LEVINSON ARTHUR D", "2": "LEVINSON ARTHUR", "3": "COOK TIMOTHY D"}
    assert mv.match_owner("Arthur D. Levinson", owners) is None  # ambiguous: two owners
    assert mv.match_owner("Timothy D. Cook", owners) == "3"
    assert mv.names_person(held, "Arthur Levinson") and not mv.names_person(held, "Al Gore")


def _owner(db, cik, name, d, officer=False, director=False, title=None):
    db.add(InsiderFiling(accession_number=f"{cik}-21-000001", issuer_cik=AAPL, owner_cik=cik,
                         owner_name=name, is_officer=officer, is_director=director,
                         officer_title=title, form_type="4", filing_date=d,
                         source="filing"))  # fmt: skip


def _change(db, acc, filed, person, kind, role="", what="", effective="", successor="",
            evidence="", text=None):  # fmt: skip
    db.add(OfficerChange(cik=AAPL, accession_number=acc, filing_date=filed, seq=1, person=person,
                         role=role, change_type=kind, what=what, effective=effective,
                         successor=successor, evidence=evidence, verified=True,
                         source_url=ARCH, extractor_version="t"))  # fmt: skip
    db.add(FilingSection(cik=AAPL, accession_number=acc, item="5.02", status="ok",
                         text=text or f"Item 5.02. {evidence}", source_url=ARCH))  # fmt: skip


def _vote(db, acc, filed, text):
    db.add(Filing(cik=AAPL, accession_number=acc, form_type="8-K", filing_date=filed,
                  items="5.07", source_url=ARCH, first_detected_at=datetime.now(UTC),
                  quality_status="ok"))  # fmt: skip
    db.add(FilingSection(cik=AAPL, accession_number=acc, item="5.07", status="ok", text=text,
                         source_url=ARCH))  # fmt: skip


@pytest.mark.usefixtures("connected")
def test_r3_ends_a_director_at_the_next_annual_meeting_unless_they_stood(db):
    _owner(db, "0000007001", "WRIGHT ROBERT J", date(2022, 3, 1), director=True)
    _change(db, "0000320193-25-000101", date(2025, 2, 10), "Robert J. Wright",
            "not_standing_for_reelection", effective="the 2025 annual meeting",
            evidence="Robert J. Wright will not stand for re-election at the 2025 annual "
            "meeting.")  # fmt: skip
    _vote(
        db,
        "0000320193-25-000201",
        date(2025, 3, 1),
        "Item 5.07. On February 27, 2025, the Company held a special meeting of stockholders.",
    )
    _vote(db, "0000320193-25-000202", date(2025, 5, 8),
          "Item 5.07. The 2025 Annual Meeting of Stockholders was held on May 6, 2025. Elected: "
          "Jane Roe, John Poe.")  # fmt: skip
    db.commit()
    (e,) = filed_ends.ends(db, AAPL)["0000007001"]
    assert (e.rule, e.flags, e.stated, e.filed, e.accession) == (
        "not_standing", ("is_director",), date(2025, 5, 6), date(2025, 5, 8),
        "0000320193-25-000202")  # fmt: skip
    assert (e.to, e.ended_on) == (date(2025, 5, 8), date(2025, 5, 6))
    # named in that 5.07: they stood after all, nothing ends
    db.query(FilingSection).filter_by(accession_number="0000320193-25-000202").update(
        {"text": "Item 5.07. The 2025 Annual Meeting of Stockholders was held on May 6, 2025. "
                 "Elected: Robert J. Wright, Jane Roe."})  # fmt: skip
    db.commit()
    assert filed_ends.ends(db, AAPL) == {}


@pytest.mark.usefixtures("connected")
@pytest.mark.parametrize("named_year,vote,ends", [
    ("2026", "Item 5.07. The 2025 Annual Meeting of Stockholders was held on May 6, 2025.", False),
    ("2025", "Item 5.07. At the annual meeting of stockholders, the nominees were elected.",
     False),
])  # fmt: skip
def test_r3_needs_the_named_year_and_a_stated_date(db, named_year, vote, ends):
    _owner(db, "0000007001", "WRIGHT ROBERT J", date(2022, 3, 1), director=True)
    _change(db, "0000320193-25-000101", date(2025, 2, 10), "Robert J. Wright",
            "not_standing_for_reelection", effective=f"the {named_year} annual meeting",
            evidence="He will not stand for re-election.")  # fmt: skip
    _vote(db, "0000320193-25-000202", date(2025, 5, 8), vote)
    db.commit()
    assert bool(filed_ends.ends(db, AAPL)) is ends


@pytest.mark.usefixtures("connected")
@pytest.mark.parametrize("what,ends", [
    ("transitions to serve as senior advisor", True),
    ("becomes Non-Executive Chair of the Board", True),
    ("becomes Executive Chair", False),
    ("becomes Executive Chair and a senior advisor", False),  # still a Section 16 officer
    ("becomes Vice Chair and a senior advisor", False),
    ("becomes Vice Chair", False),
    ("becomes Head of Special Projects", False),
    ("moves to a new role", False),
])  # fmt: skip
def test_r2_ends_the_officer_role_only_for_a_listed_non_officer_role(db, what, ends):
    _owner(db, "0000007002", "SMITH JANE Q", date(2022, 3, 1), officer=True, title="CEO")
    _change(db, "0000320193-25-000102", date(2025, 2, 10), "Jane Q. Smith", "role_change",
            role="Chief Executive Officer", what=what, effective="April 1, 2025",
            evidence="Jane Q. Smith will step down as Chief Executive Officer.")  # fmt: skip
    db.commit()
    got = filed_ends.ends(db, AAPL).get("0000007002", [])
    assert bool(got) is ends, what
    if ends:
        (e,) = got
        assert (e.rule, e.flags, e.to, e.ended_on) == (
            "role_change",
            ("is_officer",),
            date(2025, 4, 1),
            None,
        )  # announced in advance


@pytest.mark.usefixtures("connected")
@pytest.mark.parametrize("pred_title,text,stated", [
    ("Chief Financial Officer", "Ann Lee will succeed John Doe as Chief Financial Officer.",
     date(2025, 6, 1)),
    ("Chief Financial Officer", "Ann Lee will succeed John Doe. John Doe will retire effective "
     "March 31, 2025.", date(2025, 3, 31)),
    ("General Counsel", "Ann Lee will succeed John Doe as Chief Financial Officer.", None),
    ("Chief Financial Officer", "Ann Lee will succeed John Doe. John Doe will remain with the "
     "Company as an advisor.", None),
    ("Chief Financial Officer", "Ann Lee will succeed Mr. Doe as Chief Financial Officer.", None),
])  # fmt: skip
def test_r1_ends_the_named_predecessor_holding_the_same_title(db, pred_title, text, stated):
    _owner(db, "0000007003", "DOE JOHN", date(2022, 3, 1), officer=True, title=pred_title)
    _change(db, "0000320193-25-000103", date(2025, 2, 10), "Ann Lee", "appointment",
            role="Chief Financial Officer", what="succeeds Mr. Doe as Chief Financial Officer",
            effective="June 1, 2025", evidence=text, text=f"Item 5.02. {text}")  # fmt: skip
    db.commit()
    got = filed_ends.ends(db, AAPL).get("0000007003", [])
    assert [(e.rule, e.stated) for e in got] == (
        [("departure_successor", stated)] if stated else []
    ), text


@pytest.mark.usefixtures("connected")
def test_plain_and_history_agree_around_a_filed_end_on_both_boundaries(client, auth, db):
    # R3 with the meeting before its 5.07 is filed: in force through the day before the filing,
    # ended from the filing; ended_on says the meeting's date
    filed = TODAY - timedelta(days=60)
    held = filed - timedelta(days=3)
    _owner(db, "0000007001", "WRIGHT ROBERT J", TODAY - timedelta(days=400), director=True)
    _change(db, "0000320193-26-000101", TODAY - timedelta(days=150), "Robert J. Wright",
            "not_standing_for_reelection", effective="the next annual meeting",
            evidence="Robert J. Wright will not stand for re-election.")  # fmt: skip
    _vote(db, "0000320193-26-000202", filed,
          f"Item 5.07. The Annual Meeting of Stockholders was held on "
          f"{held.strftime('%B')} {held.day}, {held.year}.")  # fmt: skip
    db.commit()
    graph.clear_cache()
    edge = f"e_director_of:person:0000007001>company:{AAPL}"
    (s,) = {e["id"]: e for e in hist(client, auth, f"company:{AAPL}", limit=300)["edges"]}[
        edge]["spans"]  # fmt: skip
    assert (s["to"], s["ended_on"], s["to_basis"]) == (filed.isoformat(), held.isoformat(),
                                                       "filing")  # fmt: skip
    assert s["citation_to"]["accession_number"] == "0000320193-26-000202"
    for d, shown in ((held - timedelta(days=1), True), (held, True),
                     (filed - timedelta(days=1), True), (filed, False)):  # fmt: skip
        graph.clear_cache()
        ids = {e["id"] for e in nb(client, auth, f"company:{AAPL}", limit=300,
                                   as_of=d.isoformat())["edges"]}  # fmt: skip
        assert (edge in ids) is shown, (d, shown)
        assert _in_force(s, d.isoformat()) is shown, d


@pytest.mark.usefixtures("connected")
def test_an_end_announced_in_advance_shows_in_force_until_its_date(client, auth, db):
    effective = TODAY - timedelta(days=30)
    _owner(db, "0000007002", "SMITH JANE Q", TODAY - timedelta(days=400), officer=True,
           title="CEO")  # fmt: skip
    _change(db, "0000320193-26-000102", TODAY - timedelta(days=90), "Jane Q. Smith",
            "role_change", role="Chief Executive Officer",
            what="transitions to serve as senior advisor",
            effective=f"{effective.strftime('%B')} {effective.day}, {effective.year}",
            evidence="Jane Q. Smith will step down.")  # fmt: skip
    db.commit()
    edge = f"e_officer_of:person:0000007002>company:{AAPL}"
    (s,) = {e["id"]: e for e in hist(client, auth, f"company:{AAPL}", limit=300)["edges"]}[
        edge]["spans"]  # fmt: skip
    assert (s["to"], s["ended_on"]) == (effective.isoformat(), None)
    for d, shown in ((TODAY - timedelta(days=90), True), (effective - timedelta(days=1), True),
                     (effective, False)):  # fmt: skip
        graph.clear_cache()
        ids = {e["id"] for e in nb(client, auth, f"company:{AAPL}", limit=300,
                                   as_of=d.isoformat())["edges"]}  # fmt: skip
        assert (edge in ids) is shown, (d, shown)


@pytest.mark.usefixtures("connected")
def test_not_standing_alone_never_ends_a_director_at_the_502_date(client, auth, db):
    # PM, 11 Dec: in the graph a not_standing_for_reelection 5.02 is not a departure. Without an
    # annual 5.07 after it, the director stays in force under the two-year rule
    _owner(db, "0000007001", "WRIGHT ROBERT J", TODAY - timedelta(days=400), director=True)
    _change(db, "0000320193-26-000101", TODAY - timedelta(days=150), "Robert J. Wright",
            "not_standing_for_reelection", effective="",
            evidence="Robert J. Wright will not stand for re-election.")  # fmt: skip
    db.commit()
    edge = f"e_director_of:person:0000007001>company:{AAPL}"
    (s,) = {e["id"]: e for e in hist(client, auth, f"company:{AAPL}", limit=300)["edges"]}[
        edge]["spans"]  # fmt: skip
    assert (s["to"], s["to_basis"]) == (None, None)
    for days in (151, 150, 10):
        graph.clear_cache()
        d = (TODAY - timedelta(days=days)).isoformat()
        assert edge in {e["id"] for e in nb(client, auth, f"company:{AAPL}", limit=300,
                                            as_of=d)["edges"]}, d  # fmt: skip


LYNCH = (
    "On December 11, 2023, Thomas J. Lynch notified TE Connectivity Ltd. (the “Company”) that "
    "he has decided to retire from the Board of Directors and will not stand for re-election at "
    "the Company’s {year} Annual General Meeting of Shareholders to be held in March {year}."
)
JEFFREY = (
    "On October 6, 2026, William A. Jeffrey notified TE Connectivity plc (the “Company”) that "
    "he has decided to retire from the Board of Directors and will not stand for re-election "
    "at the Company’s {year} Annual General Meeting of Shareholders."
)


@pytest.mark.usefixtures("connected")
@pytest.mark.parametrize("person,filed_name,wording", [
    ("Thomas J. Lynch", "LYNCH THOMAS J", LYNCH),
    ("William A. Jeffrey", "JEFFREY WILLIAM ALAN", JEFFREY),
])  # fmt: skip
@pytest.mark.parametrize("same_year", [True, False])
def test_a_retirement_at_the_annual_meeting_ends_at_the_meeting(
    client, auth, db, person, filed_name, wording, same_year
):
    # attempt 1 of the gate (PM, 11 Dec): a retirement whose effective text is an annual meeting
    # without a day is no departure on the 5.02's filing date; it ends at the meeting the next
    # annual 5.07 reports, from that 5.07's filing date; a meeting outside the named year ends
    # nothing
    announced = TODAY - timedelta(days=200)
    held, filed = TODAY - timedelta(days=60), TODAY - timedelta(days=57)
    year = held.year if same_year else held.year + 1
    _owner(db, "0000007005", filed_name, TODAY - timedelta(days=400), director=True)
    _change(db, "0000320193-26-000105", announced, person, "retirement",
            role="Board of Directors", effective=f"the {year} annual meeting",
            evidence=wording.format(year=year))  # fmt: skip
    _vote(db, "0000320193-26-000205", filed,
          f"Item 5.07. On {held.strftime('%B')} {held.day}, {held.year}, the Company held its "
          f"{held.year} Annual General Meeting of Shareholders.")  # fmt: skip
    db.commit()
    edge = f"e_director_of:person:0000007005>company:{AAPL}"
    spans = {e["id"]: e for e in hist(client, auth, f"company:{AAPL}", limit=300)["edges"]}
    (s,) = spans[edge]["spans"]
    if not same_year:
        assert s["to"] is None  # no end: the role goes on under the two-year rule
        return
    assert (s["to"], s["ended_on"]) == (filed.isoformat(), held.isoformat())
    for d, shown in ((announced, True), (announced + timedelta(days=1), True),
                     (filed - timedelta(days=1), True), (filed, False)):  # fmt: skip
        graph.clear_cache()
        ids = {e["id"] for e in nb(client, auth, f"company:{AAPL}", limit=300,
                                   as_of=d.isoformat())["edges"]}  # fmt: skip
        assert (edge in ids) is shown, (d, shown)


@pytest.mark.usefixtures("connected")
@pytest.mark.parametrize("report_date,ended_on", [(-5, -5), (None, None)])
def test_effective_immediately_takes_the_8k_period_of_report(
    client, auth, db, report_date, ended_on, monkeypatch
):
    from app.services import filed_ends as _fe

    monkeypatch.setattr(_fe, "DEPARTURE_ENDS", True)  # the departure path, tested on
    # PM, 11 Dec: "effective immediately" happened on the 8-K's Date of Report (earliest event),
    # a date the filing itself states; without one, no ended_on
    filed = TODAY - timedelta(days=100)
    _owner(db, "0000007006", "WARSOP THOMAS W III", TODAY - timedelta(days=400), officer=True,
           title="Chief Executive Officer")  # fmt: skip
    _change(db, "0000320193-26-000106", filed, "Thomas W. Warsop III", "departure",
            role="Chief Executive Officer", effective="immediately",
            evidence="Thomas W. Warsop III resigned, effective immediately.")  # fmt: skip
    db.add(Filing(cik=AAPL, accession_number="0000320193-26-000106", form_type="8-K",
                  filing_date=filed, items="5.02", source_url=ARCH,
                  report_date=None if report_date is None else filed + timedelta(report_date),
                  first_detected_at=datetime.now(UTC), quality_status="ok"))  # fmt: skip
    db.commit()
    edge = f"e_officer_of:person:0000007006>company:{AAPL}"
    (s,) = {e["id"]: e for e in hist(client, auth, f"company:{AAPL}", limit=300)["edges"]}[
        edge]["spans"]  # fmt: skip
    want = None if ended_on is None else (filed + timedelta(ended_on)).isoformat()
    assert (s["to"], s["ended_on"]) == (filed.isoformat(), want)


BARNUM = (
    "On November 17, 2026, JPMorgan Chase & Co. announced that Bregje de Best, 43, will "
    "succeed Jeremy Barnum as Chief Financial Officer (“CFO”) of the Firm, following its "
    "first-quarter 2027 financial reporting. At that time, Ms. de Best will join the Firm's "
    "Operating Committee, and Mr. Barnum will become a Vice Chairman of the Firm."
)


@pytest.mark.usefixtures("connected")
def test_r1_does_not_fire_when_the_predecessor_will_become_another_officer(db):
    # attempt 2 of the gate (PM, 11 Dec): "will become a Vice Chairman" is a continuing role
    _owner(db, "0000007007", "BARNUM JEREMY", date(2022, 3, 1), officer=True,
           title="Chief Financial Officer")  # fmt: skip
    _change(db, "0000320193-26-000107", date(2026, 11, 17), "Bregje de Best", "appointment",
            role="Chief Financial Officer", what="will succeed Jeremy Barnum as CFO",
            effective="following its first-quarter 2027 financial reporting", evidence=BARNUM,
            text=f"Item 5.02. {BARNUM}")  # fmt: skip
    db.commit()
    assert filed_ends.ends(db, AAPL).get("0000007007", []) == []


@pytest.mark.usefixtures("connected")
@pytest.mark.parametrize("effective,ends_on", [
    ("following its first-quarter 2027 financial reporting", None),  # future, no day: no end
    ("upon the appointment of his successor", None),
    ("effective after the close of business on March 1, 2024", date(2024, 3, 1)),  # dated: ends
])  # fmt: skip
def test_a_departure_at_a_future_undated_point_ends_nothing(
    client, auth, db, effective, ends_on, monkeypatch
):
    from app.services import filed_ends as _fe

    monkeypatch.setattr(_fe, "DEPARTURE_ENDS", True)  # the departure path, tested on
    filed = date(2024, 1, 10)
    _owner(db, "0000007008", "BARNUM JEREMY", date(2023, 3, 1), officer=True,
           title="Chief Financial Officer")  # fmt: skip
    _change(db, "0000320193-24-000108", filed, "Jeremy Barnum", "departure",
            role="Chief Financial Officer", effective=effective,
            evidence="Jeremy Barnum will step down as Chief Financial Officer.")  # fmt: skip
    db.commit()
    edge = f"e_officer_of:person:0000007008>company:{AAPL}"
    (s,) = {e["id"]: e for e in hist(client, auth, f"company:{AAPL}", limit=300)["edges"]}[
        edge]["spans"]  # fmt: skip
    if ends_on is None:
        # no end from the 8-K: the two-year rule ends it (the last filing showing it, 2023-03-01)
        assert s["to_basis"] == "two_years_without_filing", s
    else:
        assert (s["to"], s["to_basis"]) == (ends_on.isoformat(), "filing")


@pytest.mark.usefixtures("connected")
def test_an_undated_later_reference_never_overrides_a_dated_announcement(
    client, auth, db, monkeypatch
):
    from app.services import filed_ends as _fe

    monkeypatch.setattr(_fe, "DEPARTURE_ENDS", True)  # the departure path, tested on
    # attempt 3 of the gate (PM, 11 Dec): Caterpillar announced Marvel's retirement effective
    # April 1, 2022 (8-K of 2022-02-08); a week later another 8-K referred to "the previously
    # announced retirement" without a date. The dated event is used and cited, and the role stays
    # in force until its date
    announced, referred = TODAY - timedelta(days=300), TODAY - timedelta(days=293)
    effective = TODAY - timedelta(days=240)
    eff = f"{effective.strftime('%B')} {effective.day}, {effective.year}"
    _owner(db, "0000007009", "MARVEL GARY MICHAEL", TODAY - timedelta(days=500), officer=True,
           title="Chief Accounting Officer")  # fmt: skip
    _change(
        db,
        "0000018230-22-000021",
        announced,
        "Gary Michael Marvel",
        "retirement",
        role="Chief Accounting Officer",
        effective=eff,
        evidence=f"Gary Michael Marvel will retire as Chief Accounting Officer effective {eff}.",
    )
    db.flush()
    db.add(OfficerChange(cik=AAPL, accession_number="0000018230-22-000048", filing_date=referred,
                         seq=2, person="Gary Michael Marvel", role="Chief Accounting Officer",
                         change_type="retirement", what="retirement as Chief Accounting Officer",
                         effective="", verified=True, source_url=ARCH, extractor_version="t",
                         evidence="Mr. Schaupp's appointment follows the previously announced "
                         "retirement of Gary Michael Marvel."))  # fmt: skip
    db.commit()
    edge = f"e_officer_of:person:0000007009>company:{AAPL}"
    (s,) = {e["id"]: e for e in hist(client, auth, f"company:{AAPL}", limit=300)["edges"]}[
        edge]["spans"]  # fmt: skip
    assert (s["to"], s["ended_on"], s["citation_to"]["accession_number"]) == (
        effective.isoformat(), None, "0000018230-22-000021")  # fmt: skip
    for d, shown in ((referred, True), (effective - timedelta(days=1), True), (effective, False)):
        graph.clear_cache()
        ids = {e["id"] for e in nb(client, auth, f"company:{AAPL}", limit=300,
                                   as_of=d.isoformat())["edges"]}  # fmt: skip
        assert (edge in ids) is shown, (d, shown)


@pytest.mark.usefixtures("connected")
def test_the_departure_path_is_off_in_the_graph_by_default(client, auth, db):
    # PM, 11 Dec: with DEPARTURE_ENDS off, a dated departure ends nothing in the graph; the role
    # goes on under the two-year rule
    _owner(db, "0000008008", "DOE JOHN", date(2024, 1, 10), officer=True, title="CFO")
    _change(db, "0000320193-24-000301", date(2024, 3, 1), "John Doe", "departure",
            role="Chief Financial Officer", effective="March 31, 2024",
            evidence="John Doe will step down as Chief Financial Officer effective March 31, "
            "2024.")  # fmt: skip
    db.commit()
    assert filed_ends.ends(db, AAPL).get("0000008008", []) == []
    edge = f"e_officer_of:person:0000008008>company:{AAPL}"
    (s,) = {e["id"]: e for e in hist(client, auth, f"company:{AAPL}", limit=300)["edges"]}[
        edge]["spans"]  # fmt: skip
    assert s["to_basis"] in (None, "two_years_without_filing")


@pytest.mark.usefixtures("connected")
def test_current8k_reads_the_507_a_pending_not_standing_director_needs_and_r3_ends_it(
    db, settings, sec_client, fake_sec
):
    # ticket 21 (PM, 15 Dec): production runs with the model off, so no new 5.02 is extracted and
    # nothing stored a 5.07. current8k now stores, by rules, the 5.07 of an issuer with a director
    # known not to stand (a 5.02 within the last 15 months), and R3 closes the role at the meeting
    from app.jobs import current_8k
    from app.services import officer_changes as oc
    from tests.integration.test_officer_changes import FIX

    _owner(db, "0000007001", "WRIGHT ROBERT J", TODAY - timedelta(days=400), director=True)
    _change(db, "0000320193-26-000101", TODAY - timedelta(days=60), "Robert J. Wright",
            "not_standing_for_reelection", effective="the annual meeting",
            evidence="Robert J. Wright will not stand for re-election at the annual "
            "meeting.")  # fmt: skip
    # the other issuer's director left the plan 500 days ago: outside R3's 15 months, no read
    db.add(OfficerChange(cik="0002109823", accession_number="0002109823-24-000101",
                         filing_date=TODAY - timedelta(days=500), seq=1, person="Ann Old",
                         change_type="not_standing_for_reelection", verified=True,
                         source_url=ARCH, extractor_version="t"))  # fmt: skip
    held = TODAY - timedelta(days=3)
    vote = Filing(cik=AAPL, accession_number="0000320193-26-000301", form_type="8-K",
                  filing_date=TODAY - timedelta(days=1), items="5.07",
                  primary_document="d507.htm", source_url=ARCH,
                  first_detected_at=datetime.now(UTC), quality_status="ok")  # fmt: skip
    db.add(vote)
    db.commit()
    fake_sec.add(oc.document_url(vote), (
        "<html><body><p>Item 5.07 Submission of Matters to a Vote of Security Holders.</p><p>The "
        f"Annual Meeting of Stockholders was held on {held:%B} {held.day}, {held.year}. The "
        "shareholders elected Jane Roe and John Poe as directors.</p><p>SIGNATURES</p>"
        "</body></html>"))  # fmt: skip
    feed = (FIX / "edgar_current_8k.atom").read_text(encoding="utf-8")
    entries = {e.cik: e for e in current_8k.parse_feed(feed)}
    # Apple's 5.07 (the 2.02 entry, repointed), and a 5.07 from an issuer with no such director
    feed = feed.replace("(0001810560)", "(0000320193)").replace(
        entries["0001810560"].accession_number, vote.accession_number).replace(
        "Item 2.02", "Item 5.07").replace("Item 8.01", "Item 5.07", 1)  # fmt: skip
    fake_sec.add(current_8k.FEED_URL, feed)
    got = current_8k.run_once(db, settings, sec_client, None)
    # the other issuer's 5.07: no read (its ingest would fail here, a third error); the two errors
    # are the 5.02 entries' filers, absent from the fake SEC
    assert (got["with_507"], got["read_507"], got["errors"]) == (2, 1, 2)
    row = db.scalar(select(FilingSection).where(
        FilingSection.accession_number == vote.accession_number,
        FilingSection.item == "5.07"))  # fmt: skip
    assert row.status == "ok" and "Annual Meeting" in row.text
    assert db.scalar(select(func.count()).select_from(FilingSection).where(
        FilingSection.item == "5.07", FilingSection.cik != AAPL)) == 0  # fmt: skip
    (e,) = filed_ends.ends(db, AAPL)["0000007001"]
    assert (e.rule, e.stated, e.accession) == ("not_standing", held, vote.accession_number)
    assert current_8k.run_once(db, settings, sec_client, None)["read_507"] == 0  # read once
