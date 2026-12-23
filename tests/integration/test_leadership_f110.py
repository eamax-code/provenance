"""F-110 (QA and PM, 23 Dec): a reporting owner that is not a person never fills a CEO, CFO or chair
slot, blank-only (no one in its place), and an entity is never listed as a person; a surname that
looks like an entity word stays shown."""

from __future__ import annotations

from datetime import timedelta

import pytest

from app.db.models import InsiderFiling
from app.services import leadership
from tests.integration.test_connections import AAPL, TODAY, connected  # noqa: F401
from tests.integration.test_leadership_k02b import _filing, _fresh, _news, _people  # noqa: F401

pytestmark = pytest.mark.usefixtures("connected")
NEW = TODAY - timedelta(days=3)  # newer than every fixture form: this owner is the pick
OLD = TODAY - timedelta(days=30)

# the 17 served slots the scan of 23 Dec blanked (nonperson_scan, f110 before/after)
NOT_PEOPLE = [
    "of Warren E. Buffett, Deceased, Personal Corepresentatives Estate",
    "Nicholas & Melinda Gerber Living Trust", "MANCHESTER MANAGEMENT CO LLC",
    "SHONGHOYA INTL. GROUP, INC.", "Mammoth Crest Capital LLC", "JW Asset Management, LLC",
    "Vikasati Partners LLC", "Kandal M Venture Ltd", "Vendome Acquisition Holding I LLC",
    "Attovia Therapeutics, Inc.", "Emmis Capital Sponsor LLC",
    "Insight Digital Partners Sponsor LLC", "Paddington Partners 88 LLC",
    "Keystone International Acquisition Management LLC", "Boulds Cpa, Pllc Rachel",
]  # fmt: skip
PEOPLE = ["HOLDING FRANK B JR", "Trust Jane", "AGRAWAL SHANTANU (SA)", "COOK TIMOTHY D"]


@pytest.mark.parametrize("name", NOT_PEOPLE)
def test_an_entity_form_is_not_a_person(name):
    assert leadership.not_a_person(name)


@pytest.mark.parametrize("name", PEOPLE)
def test_a_surname_like_an_entity_word_is_a_person(name):
    assert not leadership.not_a_person(name)


@pytest.mark.parametrize("name", ["of Warren E. Buffett, Deceased, Personal Corepresentatives "
                                  "Estate", "Emmis Capital Sponsor LLC"])  # fmt: skip
def test_an_entity_ceo_leaves_the_slot_blank_and_no_one_takes_it(db, name):
    # a real person holds the title on an older form: blank-only, never the next holder
    _filing(db, "0000009801", "OLDER PERSON", OLD, title="Chief Executive Officer", n=51)
    _filing(db, "0000009802", name, NEW, title="Chief Executive Officer", n=52)
    db.commit()
    out, _ = _people(db)
    assert out["current_leadership"]["ceo"] is None


@pytest.mark.parametrize("name,shown", [("HOLDING FRANK B JR", "Frank B Holding"),
                                        ("TRUST JANE", "Jane Trust"),
                                        ("AGRAWAL SHANTANU (SA)", "Agrawal")])  # fmt: skip
def test_a_person_whose_surname_looks_like_an_entity_word_stays_shown(db, name, shown):
    _filing(db, "0000009803", name, NEW, title="Chief Executive Officer", n=53)
    db.commit()
    out, _ = _people(db)
    ceo = out["current_leadership"]["ceo"]
    assert ceo and shown.split()[0].lower() in ceo["name"].lower(), ceo


def test_the_person_shown_is_tested_not_an_entity_co_signer(db):
    # a joint form: an entity owner (10% holder, no title) and the CEO on one accession
    acc = "0000009805-26-000001"
    for owner, name, officer, title in (("0000009804", "BIG FUND LLC", False, None),
                                        ("0000009805", "PERSON REAL", True,
                                         "Chief Executive Officer")):  # fmt: skip
        db.add(InsiderFiling(accession_number=acc, issuer_cik=AAPL, owner_cik=owner,
                             owner_name=name, is_officer=officer, is_director=False,
                             officer_title=title, other_text=None, form_type="4",
                             filing_date=NEW, not_subject_sec16=None, source="filing"))  # fmt: skip
    db.commit()
    out, _ = _people(db)
    assert out["current_leadership"]["ceo"]["name"].lower() == "real person"


def test_an_entity_named_in_an_8k_is_not_listed_as_a_person(db):
    _news(db, "0000320193-26-000977", NEW, "Argo Group International Holdings, Ltd.",
          "departure", "Chief Executive Officer", "", "The company announced.")  # fmt: skip
    db.commit()
    out, _ = _people(db)
    assert all("Argo" not in (p["name"] or "") for p in out["people"])
