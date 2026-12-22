"""Leadership launch fix (census C0, 22 Dec) and F-038 (23 Dec): a withheld slot is null in
current_leadership with its reason, 8-K date and link in `withheld`, read from the
leadership_withheld table on every request; a newer Form 3/4/5 naming the role lifts it; a CEO whose
latest form is director-only is withheld (officer_title_dropped); the nightly refresh replaces the
rows in one transaction only behind its two guards."""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta

import pytest

from app.db.models import Filing, FilingSection, JobState, LeadershipWithheld, utcnow
from app.services import leadership_withheld as W
from tests.integration.test_connections import AAPL, TODAY, connected  # noqa: F401
from tests.integration.test_leadership_k02b import _filing, _fresh, _people  # noqa: F401

pytestmark = pytest.mark.usefixtures("connected")
OWNER = "0000009401"
DAY = TODAY - timedelta(days=200)
ARCH = "https://www.sec.gov/Archives/edgar/data/320193/"
NOW = datetime.now(UTC)


def _row(db, after=DAY, reason="departure_filed"):
    db.add(LeadershipWithheld(cik=AAPL, role="cfo", owner_cik=OWNER, reason=reason, after=after,
                              filing_date=TODAY - timedelta(days=10),
                              accession_number="0000320193-26-000099",
                              source_url=ARCH + "x-index.html", built_at=NOW,
                              builder_sha="t"))  # fmt: skip
    db.commit()


def test_a_withheld_slot_is_null_with_its_reason(db):
    _filing(db, OWNER, "PERSON CFO", DAY, title="Chief Financial Officer", n=7)
    _row(db)
    out, _ = _people(db)
    assert out["current_leadership"]["cfo"] is None
    held = out["withheld"]["cfo"]
    assert held["reason"] == "departure_filed"
    assert held["source_url"].startswith("https://www.sec.gov/Archives/")
    assert set(out["withheld"]) == {"cfo"}


def test_the_table_is_read_on_each_request_so_every_worker_sees_a_replace(db):
    _filing(db, OWNER, "PERSON CFO", DAY, title="Chief Financial Officer", n=7)
    out, _ = _people(db)
    assert "cfo" not in out["withheld"], out["withheld"]  # nothing withheld yet
    W.replace_rows(db, [{"cik": AAPL, "role": "cfo", "owner_cik": OWNER,
                         "reason": "appointment_filed", "after": DAY.isoformat(),
                         "filing_date": TODAY.isoformat(), "accession_number": "a",
                         "source_url": ARCH + "a"}], NOW)  # fmt: skip
    db.commit()
    out, _ = _people(db)  # a new read, no restart: the replace is seen at once
    assert out["withheld"]["cfo"]["reason"] == "appointment_filed"


def test_a_newer_titled_form_lifts_the_withhold(db):
    _filing(db, OWNER, "PERSON CFO", DAY, title="Chief Financial Officer", n=7)
    _filing(db, OWNER, "PERSON CFO", TODAY, title="Chief Financial Officer", n=8)
    _row(db)
    out, _ = _people(db)
    assert out["current_leadership"]["cfo"]["name"] and "cfo" not in out["withheld"]


def test_a_ceo_whose_latest_form_is_director_only_is_withheld(db):
    _filing(db, "0000009402", "PERSON TOP", TODAY - timedelta(days=5),
            title="Chief Executive Officer", n=9)  # fmt: skip
    _filing(db, "0000009402", "PERSON TOP", TODAY, officer=False, director=True, n=10)
    db.commit()
    out, _ = _people(db)
    assert out["current_leadership"]["ceo"] is None
    assert out["withheld"]["ceo"]["reason"] == "officer_title_dropped"


def _eight_k(db, acc, day, text):
    db.add(Filing(cik=AAPL, accession_number=acc, form_type="8-K", filing_date=day,
                  items="5.02", source_url=ARCH + acc, first_detected_at=utcnow(),
                  quality_status="ok"))  # fmt: skip
    if text is not None:
        db.add(FilingSection(cik=AAPL, accession_number=acc, item="5.02", status="ok", text=text,
                             source_url=ARCH + acc))  # fmt: skip
    db.commit()


LEAVES = "On that day, Mr. Person resigned as Chief Financial Officer of the Company."


def test_refresh_applies_the_builders_rows_in_one_replace(db):
    _filing(db, OWNER, "PERSON CFO", DAY, title="Chief Financial Officer", n=7)
    _eight_k(db, "0000320193-26-000101", DAY + timedelta(days=30), LEAVES)
    out = W.refresh(db, NOW, TODAY)
    db.commit()
    assert out["applied"] and out["after"] == 1
    row = db.get(LeadershipWithheld, (AAPL, "cfo", OWNER))
    assert (row.reason, row.accession_number) == ("departure_filed", "0000320193-26-000101")


def test_refresh_refuses_when_more_8ks_have_no_text_than_the_baseline(db):
    _filing(db, OWNER, "PERSON CFO", DAY, title="Chief Financial Officer", n=7)
    _eight_k(db, "0000320193-26-000102", DAY + timedelta(days=30), None)  # no text anywhere
    _row(db, reason="appointment_filed")
    db.merge(JobState(name=W.BASELINE, value="0", updated_at=NOW))
    db.commit()
    out = W.refresh(db, NOW, TODAY)
    db.rollback()
    assert not out["applied"] and "no text" in out["refused"]
    assert db.get(LeadershipWithheld, (AAPL, "cfo", OWNER)).reason == "appointment_filed"


def test_refresh_refuses_a_drop_with_no_reason(db):
    # the row's 8-K still says the person left, but the build (texts gone from its source) would
    # drop it: never drop on missing evidence
    _filing(db, OWNER, "PERSON CFO", DAY, title="Chief Financial Officer", n=7)
    _row(db)
    db.merge(JobState(name=W.BASELINE, value="5", updated_at=NOW))
    db.commit()
    out = W.refresh(db, NOW, TODAY)
    db.rollback()
    assert not out["applied"] and "drop with no reason" in out["refused"]
    assert db.get(LeadershipWithheld, (AAPL, "cfo", OWNER)) is not None


def test_seed_loads_the_reviewed_csv_and_records_the_baseline(db, tmp_path, monkeypatch):
    csv_path = tmp_path / "w.csv"
    csv_path.write_text(",".join(W.FIELDS) + "\n" + ",".join([
        AAPL, "cfo", OWNER, "departure_filed", DAY.isoformat(), TODAY.isoformat(), "acc",
        ARCH + "acc"]) + "\n")  # fmt: skip
    monkeypatch.setattr(W, "DATA", csv_path)
    monkeypatch.setattr(W.load, "__defaults__", (csv_path,))
    assert W.seed(db, NOW, 27) == 1
    db.commit()
    assert db.get(LeadershipWithheld, (AAPL, "cfo", OWNER)).after == date.fromisoformat(
        DAY.isoformat()
    )
    assert db.get(JobState, W.BASELINE).value == "27"
