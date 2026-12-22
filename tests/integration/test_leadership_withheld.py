"""Leadership launch fix (census C0, 22 Dec): a withheld slot is null in current_leadership and
its reason, 8-K date and link are in `withheld`; a newer Form 3/4/5 naming the role lifts it; a CEO
whose latest form is director-only after the last titled one is withheld (officer_title_dropped)."""

from __future__ import annotations

from datetime import timedelta

import pytest

from app.services import leadership_withheld as W
from tests.integration.test_connections import AAPL, TODAY, connected  # noqa: F401
from tests.integration.test_leadership_k02b import _filing, _fresh, _people  # noqa: F401

pytestmark = pytest.mark.usefixtures("connected")
OWNER = "0000009401"
DAY = TODAY - timedelta(days=200)
ARCH = "https://www.sec.gov/Archives/edgar/data/320193/"


def _row(after):
    return {"cik": AAPL, "role": "cfo", "owner_cik": OWNER, "reason": "departure_filed",
            "after": after, "filing_date": (TODAY - timedelta(days=10)).isoformat(),
            "accession_number": "0000320193-26-000099",
            "source_url": ARCH + "x-index.html"}  # fmt: skip


def test_a_withheld_slot_is_null_with_its_reason(db, monkeypatch):
    _filing(db, OWNER, "CFO PERSON", DAY, title="Chief Financial Officer", n=7)
    db.commit()
    monkeypatch.setitem(W._CACHE, "rows", {(AAPL, "cfo", OWNER): _row(DAY.isoformat())})
    out, _ = _people(db)
    assert out["current_leadership"]["cfo"] is None
    held = out["withheld"]["cfo"]
    assert held["reason"] == "departure_filed"
    assert held["source_url"].startswith("https://www.sec.gov/Archives/")
    assert set(out["withheld"]) == {"cfo"}


def test_a_newer_titled_form_lifts_the_withhold(db, monkeypatch):
    _filing(db, OWNER, "CFO PERSON", DAY, title="Chief Financial Officer", n=7)
    _filing(db, OWNER, "CFO PERSON", TODAY, title="Chief Financial Officer", n=8)
    db.commit()
    monkeypatch.setitem(W._CACHE, "rows", {(AAPL, "cfo", OWNER): _row(DAY.isoformat())})
    out, _ = _people(db)
    assert out["current_leadership"]["cfo"]["name"] and "cfo" not in out["withheld"]


def test_a_ceo_whose_latest_form_is_director_only_is_withheld(db, monkeypatch):
    monkeypatch.setitem(W._CACHE, "rows", {})
    _filing(db, "0000009402", "TOP PERSON", TODAY - timedelta(days=5),
            title="Chief Executive Officer", n=9)  # fmt: skip
    _filing(db, "0000009402", "TOP PERSON", TODAY, officer=False, director=True, n=10)
    db.commit()
    out, _ = _people(db)
    assert out["current_leadership"]["ceo"] is None
    assert out["withheld"]["ceo"]["reason"] == "officer_title_dropped"
