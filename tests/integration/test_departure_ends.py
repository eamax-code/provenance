"""G-1d census 1 (PM, 11 Dec): the departure path's four defects, in the census cases' wording.
C1 an officer end tied to a named successor's start; C2 a continuing officer title ends nothing;
C3 a departure ends only the roles it names; C4 a future point with no day ends nothing."""

from __future__ import annotations

from datetime import date

import pytest

from app.db.models import OfficerChange
from app.services import filed_ends
from tests.integration.test_connections import AAPL, connected  # noqa: F401
from tests.integration.test_filed_ends import ARCH, _change, _owner

pytestmark = pytest.mark.usefixtures("connected")


@pytest.fixture(autouse=True)
def _departure_ends_on(monkeypatch):
    # the departure path is off in the graph (final census, PM 11 Dec); its rules are tested on
    monkeypatch.setattr(filed_ends, "DEPARTURE_ENDS", True)


def _ends(db, owner):
    return sorted(((e.rule, e.flags, e.to, e.ended_on, e.accession)
                   for e in filed_ends.ends(db, AAPL).get(owner, [])), key=str)  # fmt: skip


def _appoint(db, acc, filed, person, role, effective, what, evidence, seq=2):
    db.add(OfficerChange(cik=AAPL, accession_number=acc, filing_date=filed, seq=seq,
                         person=person, role=role, change_type="appointment", what=what,
                         effective=effective, evidence=evidence, verified=True,
                         source_url=ARCH, extractor_version="t"))  # fmt: skip


def test_c1_the_officer_role_ends_when_the_named_successor_starts(db):
    # Panikar (Linde): retires March 31, 2025; his successor took over November 1, 2024
    text = ("John Panikar, Executive Vice President-APAC, has announced that he will retire from "
            "Linde effective March 31, 2025, after serving 33 years with Linde. Binod Patwari has "
            "been appointed as Senior Vice President-APAC, succeeding Mr. Panikar, effective "
            "November 1, 2024.")  # fmt: skip
    _owner(db, "0000008001", "PANIKAR JOHN", date(2021, 11, 4), officer=True,
           title="Executive Vice President-APAC")  # fmt: skip
    _change(db, "0001654954-24-013677", date(2024, 11, 4), "John Panikar", "retirement",
            role="Executive Vice President-APAC", effective="March 31, 2025",
            evidence=text.split(". ")[0] + ".", text=f"Item 5.02. {text}")  # fmt: skip
    _appoint(db, "0001654954-24-013677", date(2024, 11, 4), "Binod Patwari",
             "Senior Vice President-APAC", "November 1, 2024",
             "appointed as Senior Vice President-APAC, succeeding Mr. Panikar",
             "Binod Patwari has been appointed as Senior Vice President-APAC, succeeding Mr. "
             "Panikar, effective November 1, 2024.")  # fmt: skip
    db.commit()
    (e,) = _ends(db, "0000008001")
    # the officer end is the successor's start, which is before the filing: shown from the filing
    assert (e[0], e[1], e[2], e[3]) == ("departure", ("is_officer",), date(2024, 11, 4),
                                        date(2024, 11, 1))  # fmt: skip


def test_c1_upon_the_appointment_of_her_successor(db):
    # Liebman (HP): leaves September 12, 2025; steps down as Global Controller on her successor's
    # appointment, effective July 14, 2025
    text = ("On June 18, 2025, Stephanie Liebman notified HP Inc. that she will be leaving HP to "
            "pursue an outside opportunity, effective September 12, 2025. Ms. Liebman will step "
            "down as Global Controller effective upon the appointment of her successor, as noted "
            "below. On June 18, 2025, HP appointed Manpreet S. Grewal as Chief Accounting Officer "
            "and Global Controller, effective July 14, 2025.")  # fmt: skip
    _owner(db, "0000008002", "LIEBMAN STEPHANIE", date(2023, 12, 21), officer=True,
           title="Global Controller")  # fmt: skip
    _change(db, "0001140361-25-023655", date(2025, 6, 25), "Stephanie Liebman", "departure",
            role="Global Controller", effective="September 12, 2025",
            evidence=text.split(". ")[0] + ".", text=f"Item 5.02. {text}")  # fmt: skip
    _appoint(db, "0001140361-25-023655", date(2025, 6, 25), "Manpreet S. Grewal",
             "Chief Accounting Officer and Global Controller", "July 14, 2025",
             "appointed as Chief Accounting Officer and Global Controller",
             "HP appointed Manpreet S. Grewal as Chief Accounting Officer and Global Controller, "
             "effective July 14, 2025.")  # fmt: skip
    db.commit()
    (e,) = _ends(db, "0000008002")
    assert (e[1], e[2], e[3]) == (("is_officer",), date(2025, 7, 14), None)


def test_c1_an_unrelated_successor_title_keeps_the_later_date(db):
    text = ("Jane Roe, Executive Vice President-Chief Human Resources Officer, will retire "
            "effective March 31, 2026. John Poe has been appointed Senior Vice President-Supply "
            "Chain, succeeding Ms. Roe, effective September 1, 2025.")  # fmt: skip
    _owner(db, "0000008003", "ROE JANE", date(2022, 3, 9), officer=True,
           title="Executive Vice President-Chief Human Resources Officer")  # fmt: skip
    _change(db, "0001654954-25-009209", date(2025, 8, 7), "Jane Roe", "retirement",
            role="Executive Vice President-Chief Human Resources Officer",
            effective="March 31, 2026", evidence=text.split(". ")[0] + ".",
            text=f"Item 5.02. {text}")  # fmt: skip
    _appoint(db, "0001654954-25-009209", date(2025, 8, 7), "John Poe",
             "Senior Vice President-Supply Chain", "September 1, 2025",
             "appointed Senior Vice President-Supply Chain, succeeding Ms. Roe",
             "John Poe has been appointed Senior Vice President-Supply Chain, succeeding Ms. Roe, "
             "effective September 1, 2025.")  # fmt: skip
    db.commit()
    (e,) = _ends(db, "0000008003")
    assert e[2] == date(2026, 3, 31)  # unsure: the later date, the stated retirement


@pytest.mark.parametrize("text,ends", [
    ("A. Nigel Hearne will resign from his position as Executive Vice President, Oil, Products & "
     "Gas effective October 1, 2024, and retire from the Company on or about February 14, 2025. "
     "To support a smooth transition, on October 1, 2024, Mr. Hearne will assume the role of "
     "Executive Vice President, Senior Advisor, a position that he will hold until his "
     "retirement from the Company.", False),
    ("A. Nigel Hearne will step down as Chief Product Officer effective October 1, 2024. Mr. "
     "Hearne will continue to serve as a Senior Vice President of the Company.", False),
    ("A. Nigel Hearne will transition from his role on October 1, 2024. Mr. Hearne will continue "
     "to lead Corporate Services teams, reporting to the CEO.", True),
    ("A. Nigel Hearne will step down effective October 1, 2024, and then serve as Special "
     "Advisor to the Chief Executive Officer.", True),
])  # fmt: skip
def test_c2_a_continuing_officer_title_ends_nothing(db, text, ends):
    _owner(db, "0000008004", "HEARNE ANDREW NIGEL", date(2022, 10, 5), officer=True,
           title="Executive Vice President")  # fmt: skip
    _change(db, "0000093410-24-000037", date(2024, 8, 2), "A. Nigel Hearne", "departure",
            role="Executive Vice President", effective="October 1, 2024",
            evidence=text.split(". ")[0] + ".", text=f"Item 5.02. {text}")  # fmt: skip
    db.commit()
    got = [e for e in _ends(db, "0000008004") if "is_officer" in e[1]]
    assert bool(got) is ends, text


def test_c3_a_departure_ends_only_the_roles_it_names(db):
    # Wyatt: a board and committee resignation leaves the officer role in force
    _owner(db, "0000008005", "WYATT TIM", date(2022, 9, 29), officer=True, director=True,
           title="Chief Executive Officer")  # fmt: skip
    _change(db, "0001193125-23-177509", date(2023, 6, 28), "Tim Wyatt", "departure",
            role="member of the Board and the CMI SPA Committee", effective="June 28, 2023",
            evidence="Tim Wyatt resigned as a member of the Board and the CMI SPA Committee, "
            "effective as of June 28, 2023.")  # fmt: skip
    db.commit()
    assert [e[1] for e in _ends(db, "0000008005")] == [("is_director",)]


def test_c3_a_later_board_resignation_never_moves_an_earlier_officer_end(db):
    # Almeida (ACI): CEO employment ended November 8, 2022; board resignation November 28, 2022
    _owner(db, "0000008006", "ALMEIDA ODILON", date(2021, 11, 9), officer=True, director=True,
           title="President and Chief Executive Officer")  # fmt: skip
    _change(db, "0001193125-22-283000", date(2022, 11, 8), "Odilon Almeida", "departure",
            role="President and Chief Executive Officer", effective="November 8, 2022",
            evidence="Odilon Almeida's employment as President and Chief Executive Officer was "
            "terminated effective November 8, 2022.")  # fmt: skip
    db.add(
        OfficerChange(
            cik=AAPL,
            accession_number="0001193125-22-294298",
            filing_date=date(2022, 11, 29),
            seq=1,
            person="Odilon Almeida",
            role="Board of Directors",
            change_type="departure",
            what="resigned from the Board of Directors",
            effective="November 28, 2022",
            evidence="Odilon Almeida resigned from the Board of Directors on November 28, 2022.",
            verified=True,
            source_url=ARCH,
            extractor_version="t",
        )
    )
    from app.db.models import FilingSection

    db.add(FilingSection(cik=AAPL, accession_number="0001193125-22-294298", item="5.02",
                         status="ok", source_url=ARCH,
                         text="Item 5.02. Odilon Almeida resigned from the Board of Directors on "
                         "November 28, 2022."))  # fmt: skip
    db.commit()
    got = {e[1]: (e[2], e[4]) for e in _ends(db, "0000008006")}
    assert got == {
        ("is_officer",): (date(2022, 11, 8), "0001193125-22-283000"),
        ("is_director",): (date(2022, 11, 29), "0001193125-22-294298"),
    }


@pytest.mark.parametrize("effective", ["late 2026", "early 2027", "mid-2026", "March 2026",
                                       "2026"])  # fmt: skip
def test_c4_a_future_point_without_a_day_ends_nothing(db, effective):
    _owner(db, "0000008007", "ADAMS KATHERINE L.", date(2021, 10, 5), officer=True,
           title="General Counsel")  # fmt: skip
    _change(
        db,
        "0001140361-25-044561",
        date(2025, 12, 5),
        "Kate Adams",
        "retirement",
        role="General Counsel",
        effective=effective,
        evidence=f"Ms. Adams will remain at Apple until her retirement in {effective}.",
    )
    db.commit()
    assert _ends(db, "0000008007") == []
