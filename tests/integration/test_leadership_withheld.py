"""Leadership launch fix (census C0, 22 Dec) and F-038 (23 Dec): a withheld slot is null in
current_leadership with its reason, 8-K date and link in `withheld`, read from the
leadership_withheld table on every request; a newer Form 3/4/5 naming the role lifts it; a CEO
whose latest form is director-only is withheld (officer_title_dropped). The nightly refresh keeps a
company's rows when one of its 8-Ks has no text and refuses the whole run only on a lost text, an
unexplained drop or a jump in the share of new 8-Ks without text (QA and PM, 23 Dec)."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest

from app.db.models import Filing, FilingSection, InsiderFiling, LeadershipWithheld, utcnow
from app.services import leadership_withheld as W
from tests.integration.test_connections import AAPL, MSFT, TODAY, connected  # noqa: F401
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


def _eight_k(db, acc, day, text, cik=AAPL):
    db.add(Filing(cik=cik, accession_number=acc, form_type="8-K", filing_date=day,
                  items="5.02", source_url=ARCH + acc, first_detected_at=utcnow(),
                  quality_status="ok"))  # fmt: skip
    if text is not None:
        db.add(FilingSection(cik=cik, accession_number=acc, item="5.02", status="ok", text=text,
                             source_url=ARCH + acc))  # fmt: skip
    db.commit()


def _other_cfo(db, day):
    # a second company, MSFT, with its own CFO on a Form 4
    db.add(InsiderFiling(accession_number=f"0000009501-{day:%y}-000001", issuer_cik=MSFT,
                         owner_cik="0000009501", owner_name="OTHER CFO", is_officer=True,
                         is_director=False, officer_title="Chief Financial Officer",
                         form_type="4", filing_date=day, source="filing"))  # fmt: skip
    db.commit()


LEAVES = "On that day, Mr. Person resigned as Chief Financial Officer of the Company."
OTHER_LEAVES = "On that day, Mr. Other resigned as Chief Financial Officer of the Company."
RECENT = TODAY - timedelta(days=2)  # after the seed's data date: a new 8-K


def test_refresh_applies_the_builders_rows(db):
    _filing(db, OWNER, "PERSON CFO", DAY, title="Chief Financial Officer", n=7)
    _eight_k(db, "0000320193-26-000101", DAY + timedelta(days=30), LEAVES)
    out = W.refresh(db, NOW, TODAY)
    db.commit()
    assert out["applied"] and out["after"] == 1
    row = db.get(LeadershipWithheld, (AAPL, "cfo", OWNER))
    assert (row.reason, row.accession_number) == ("departure_filed", "0000320193-26-000101")


def test_a_company_with_an_unreadable_8k_keeps_its_rows_and_the_others_refresh(db):
    _filing(db, OWNER, "PERSON CFO", DAY, title="Chief Financial Officer", n=7)
    _row(db, reason="appointment_filed")  # AAPL's row as seeded, its 8-K's text held
    _eight_k(db, "0000320193-26-000099", TODAY - timedelta(days=10), "Ms. New was appointed "
             "Chief Financial Officer of the Company.")  # fmt: skip
    _eight_k(db, "0000320193-26-000102", RECENT, None)  # AAPL: a new 8-K no source has text of
    _other_cfo(db, DAY)
    _eight_k(db, "0000789019-26-000103", RECENT, OTHER_LEAVES, cik=MSFT)
    for i in range(12):  # readable new 8-Ks elsewhere keep the no-text share under 10%
        _eight_k(db, f"0000789019-26-0002{i:02d}", RECENT, "Nothing on officers.", cik=MSFT)
    out = W.refresh(db, NOW, TODAY)
    db.commit()
    assert out["applied"], out.get("refused")
    assert out["kept_companies"] == 1 and out["kept"] == [AAPL]
    kept = db.get(LeadershipWithheld, (AAPL, "cfo", OWNER))
    assert (kept.reason, kept.builder_sha) == ("appointment_filed", "t")  # untouched
    assert db.get(LeadershipWithheld, (MSFT, "cfo", "0000009501")).reason == "departure_filed"


def test_a_refused_company_does_not_stall_the_next_nights(db):
    # QA's case: one unreadable 8-K used to refuse every night; a later readable departure at
    # another company is now withheld on the first night
    _filing(db, OWNER, "PERSON CFO", DAY, title="Chief Financial Officer", n=7)
    _eight_k(db, "0000320193-26-000104", DAY + timedelta(days=40), None)
    _other_cfo(db, DAY)
    _eight_k(db, "0000789019-26-000105", RECENT, OTHER_LEAVES, cik=MSFT)
    out = W.refresh(db, NOW, TODAY)
    db.commit()
    assert out["applied"] and out["new_8ks"] == 1 and out["new_no_text"] == 0
    assert db.get(LeadershipWithheld, (MSFT, "cfo", "0000009501")) is not None


def test_refresh_refuses_when_a_rows_text_is_gone(db):
    _filing(db, OWNER, "PERSON CFO", DAY, title="Chief Financial Officer", n=7)
    _row(db)  # its 8-K's text is in no source
    out = W.refresh(db, NOW, TODAY)
    db.rollback()
    assert not out["applied"] and "text is gone" in out["refused"]
    assert db.get(LeadershipWithheld, (AAPL, "cfo", OWNER)) is not None


def test_refresh_refuses_a_jump_in_new_8ks_without_text(db):
    _filing(db, OWNER, "PERSON CFO", DAY, title="Chief Financial Officer", n=7)
    for i in range(3):
        _eight_k(db, f"0000320193-26-00030{i}", RECENT, None)
    _eight_k(db, "0000320193-26-000310", RECENT, "Nothing on officers.")
    out = W.refresh(db, NOW, TODAY)
    db.rollback()
    assert not out["applied"] and "no text for 3 of 4 new 8-Ks" in out["refused"]
    # the threshold changes alone, without reseeding: the same run then applies
    assert W.set_threshold(db, NOW, share=0.9) == {"share": 0.9, "min": 3}
    db.commit()
    assert W.refresh(db, NOW, TODAY)["applied"]


def test_refresh_refuses_above_twice_the_trailing_share(db):
    _filing(db, OWNER, "PERSON CFO", DAY, title="Chief Financial Officer", n=7)
    W._set_state(db, W.HISTORY, [{"day": "2026-12-20", "new": 100, "no_text": 2}], NOW)
    W.set_threshold(db, NOW, share=0.5)
    for i in range(3):  # 3 of 30 = 10%: under the 50% threshold, above twice the trailing 2%
        _eight_k(db, f"0000320193-26-00040{i}", RECENT, None)
    for i in range(27):
        _eight_k(db, f"0000320193-26-0005{i:02d}", RECENT, "Nothing on officers.")
    out = W.refresh(db, NOW, TODAY)
    db.rollback()
    assert not out["applied"] and out["trailing_share"] == 0.02


def test_refresh_refuses_a_drop_with_no_reason(db, monkeypatch):
    # the row's 8-K still says the person left, but the build would leave it out
    _filing(db, OWNER, "PERSON CFO", DAY, title="Chief Financial Officer", n=7)
    _eight_k(db, "0000320193-26-000106", DAY + timedelta(days=30), LEAVES)
    db.add(LeadershipWithheld(cik=AAPL, role="cfo", owner_cik=OWNER, reason="departure_filed",
                              after=DAY, filing_date=DAY + timedelta(days=30),
                              accession_number="0000320193-26-000106", source_url=ARCH + "x",
                              built_at=NOW, builder_sha="t"))  # fmt: skip
    db.commit()
    monkeypatch.setattr(W, "build_rows", lambda db, today: ([], {
        "companies": 1, "slots": 1, "withheld": 0, "8-Ks": 1, "no text": 0, "blocked": [],
        "examined": {}}))  # fmt: skip
    out = W.refresh(db, NOW, TODAY)
    db.rollback()
    assert not out["applied"] and "drop with no reason" in out["refused"]


def test_seed_loads_the_reviewed_csv_and_starts_the_count_at_its_data_date(
    db, tmp_path, monkeypatch
):
    csv_path = tmp_path / "w.csv"
    csv_path.write_text(",".join(W.FIELDS) + "\n" + ",".join([
        AAPL, "cfo", OWNER, "departure_filed", DAY.isoformat(), TODAY.isoformat(), "acc",
        ARCH + "acc"]) + "\n")  # fmt: skip
    monkeypatch.setattr(W.load, "__defaults__", (csv_path,))
    W.set_threshold(db, NOW, share=0.2)
    assert W.seed(db, NOW) == 1
    db.commit()
    assert db.get(LeadershipWithheld, (AAPL, "cfo", OWNER)).after == DAY
    assert W._state(db, W.LAST_DAY, None) == W.SEED_DATA_DATE
    assert W._state(db, W.THRESHOLD, None)["share"] == 0.2  # seeding leaves the threshold alone


class _Sec:
    """A stand-in SEC client: each accession's full submission text, or an exception."""

    def __init__(self, bodies):
        self.bodies, self.urls = bodies, []

    def get_text(self, url, store=True):
        from types import SimpleNamespace

        self.urls.append(url)
        body = next(v for k, v in self.bodies.items() if k in url)
        if isinstance(body, Exception):
            raise body
        return SimpleNamespace(data=body)


def test_a_missing_502_text_is_fetched_then_the_refresh_counts_it(db):
    # F-061 (QA, 23 Dec): an 8-K filed between the dump and go-live had no text anywhere
    _filing(db, OWNER, "PERSON CFO", DAY, title="Chief Financial Officer", n=7)
    _eight_k(db, "0000320193-26-000701", RECENT, None)
    body = (
        "<html><p>Item 5.02 Departure of Directors or Certain Officers.</p><p>On that day, "
        "Mr. Person resigned as Chief Financial Officer of the Company.</p><p>Item 9.01 "
        "Financial Statements and Exhibits.</p></html>"
    )
    sec = _Sec({"000032019326000701": body})
    got = W.fetch_missing_texts(db, sec, TODAY)
    assert (got["missing"], got["read"], got["added"], got["stopped"]) == (1, 1, 1, None)
    assert sec.urls[0].endswith("/000032019326000701/0000320193-26-000701.txt")
    out = W.refresh(db, NOW, TODAY)
    db.commit()
    assert out["applied"] and out["new_no_text"] == 0
    assert db.get(LeadershipWithheld, (AAPL, "cfo", OWNER)).reason == "departure_filed"


def test_the_fetch_stops_on_a_halt_and_keeps_nothing_it_did_not_read(db):
    from app.services.sec_client import SecHalted

    _filing(db, OWNER, "PERSON CFO", DAY, title="Chief Financial Officer", n=7)
    _eight_k(db, "0000320193-26-000702", RECENT, None)
    got = W.fetch_missing_texts(db, _Sec({"000032019326000702": SecHalted("rate 403")}), TODAY)
    assert got["read"] == 0 and got["added"] == 0 and got["stopped"].startswith("halted")
