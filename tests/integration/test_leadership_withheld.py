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


NEUTRAL = (
    "The Board approved a new form of indemnification agreement for its directors; no "
    "officer changed."
)  # a usable text (60+ characters) that withholds no one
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


def test_a_slot_past_an_unreadable_8k_is_withheld_and_the_others_refresh(db):
    # F-078 (QA and PM, 23 Dec): fail closed. A CFO shown past an 8-K item 5.02 no source could
    # read is withheld as filing_unread, with that 8-K linked; other companies refresh normally
    _filing(db, OWNER, "PERSON CFO", DAY, title="Chief Financial Officer", n=7)
    _eight_k(db, "0000320193-26-000102", RECENT, None)  # AAPL: a new 8-K no source has text of
    _other_cfo(db, DAY)
    _eight_k(db, "0000789019-26-000103", RECENT, OTHER_LEAVES, cik=MSFT)
    for i in range(12):  # readable new 8-Ks elsewhere keep the no-text share under 10%
        _eight_k(db, f"0000789019-26-0002{i:02d}", RECENT, NEUTRAL, cik=MSFT)
    out = W.refresh(db, NOW, TODAY)
    db.commit()
    assert out["applied"], out.get("refused")
    held = db.get(LeadershipWithheld, (AAPL, "cfo", OWNER))
    assert (held.reason, held.accession_number) == ("filing_unread", "0000320193-26-000102")
    assert db.get(LeadershipWithheld, (MSFT, "cfo", "0000009501")).reason == "departure_filed"
    people, _ = _people(db)
    assert people["current_leadership"]["cfo"] is None
    assert people["withheld"]["cfo"]["reason"] == "filing_unread"


def test_a_blank_or_fragment_text_is_not_held(db):
    # F-077: Apple Hospitality's 8-K stored " of Form 8-K. "; a blank passed `if t`
    from app.db.models import Leadership8kText

    _filing(db, OWNER, "PERSON CFO", DAY, title="Chief Financial Officer", n=7)
    _eight_k(db, "0000320193-26-000111", RECENT, None)
    db.add(Leadership8kText(accession_number="0000320193-26-000111", item="5.02", cik=AAPL,
                            text=" of Form 8-K. ", source="local-read",
                            fetched_at=NOW))  # fmt: skip
    db.commit()
    assert W.text_of(db, AAPL, "0000320193-26-000111") is None
    got = W.fetch_missing_texts(db, _Sec({"000032019326000111": READABLE}), TODAY)
    assert (got["replaced"], got["added"]) == (1, 0)  # re-read, and the fragment replaced
    assert W.text_of(db, AAPL, "0000320193-26-000111").startswith(" Departure")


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
    _eight_k(db, "0000320193-26-000310", RECENT, NEUTRAL)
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
        _eight_k(db, f"0000320193-26-0005{i:02d}", RECENT, NEUTRAL)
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


READABLE = (
    "<html><p>Item 5.02 Departure of Directors or Certain Officers.</p><p>On that day, Mr. "
    "Person resigned as Chief Financial Officer of the Company.</p><p>Item 9.01 "
    "Financial Statements and Exhibits.</p></html>"
)


def test_each_text_is_kept_as_it_is_read_and_a_halt_keeps_the_earlier_ones(db):
    # F-069 (QA, 23 Dec): the go-live fetch saved only at the end
    from app.db.models import Leadership8kText
    from app.services.sec_client import SecHalted

    _filing(db, OWNER, "PERSON CFO", DAY, title="Chief Financial Officer", n=7)
    _eight_k(db, "0000320193-26-000801", RECENT, None)
    _eight_k(db, "0000320193-26-000802", RECENT, None)
    got = W.fetch_missing_texts(
        db, _Sec({"000032019326000801": READABLE, "000032019326000802": SecHalted("rate")}), TODAY
    )
    db.rollback()  # what was read is already committed
    assert got["added"] == 1 and got["stopped"].startswith("halted")
    assert db.get(Leadership8kText, ("0000320193-26-000801", "5.02")) is not None


def test_a_text_another_run_stored_meanwhile_is_not_a_lost_run(db):
    # F-069: the scheduler's refresh and the go-live fetch read the same filing; the second used
    # to hit a duplicate key and lose everything it had read
    from sqlalchemy import insert

    from app.db.models import Leadership8kText

    _filing(db, OWNER, "PERSON CFO", DAY, title="Chief Financial Officer", n=7)
    _eight_k(db, "0000320193-26-000803", RECENT, None)
    _eight_k(db, "0000320193-26-000804", RECENT, None)

    class Racing(_Sec):
        def get_text(self, url, store=True):
            if "000032019326000804" in url:  # the other run stores it while this one reads
                db.execute(insert(Leadership8kText).values(
                    accession_number="0000320193-26-000804", item="5.02", cik=AAPL,
                    text="theirs", source="refresh-read", fetched_at=NOW))  # fmt: skip
            return super().get_text(url, store)

    sec = Racing({"000032019326000803": READABLE, "000032019326000804": READABLE})
    got = W.fetch_missing_texts(db, sec, TODAY)
    assert (got["added"], got["raced"], got["stopped"]) == (1, 1, None)
    assert db.get(Leadership8kText, ("0000320193-26-000803", "5.02")) is not None


def test_an_unreadable_8k_is_tried_once_a_day_then_left_out_of_the_share(db):
    # F-070 (QA, 23 Dec): an unreadable filing was re-read every night and counted in the share
    from datetime import timedelta as td

    _filing(db, OWNER, "PERSON CFO", DAY, title="Chief Financial Officer", n=7)
    _eight_k(db, "0000320193-26-000805", RECENT, None)
    sec = _Sec({"000032019326000805": "<html>No items here.</html>"})
    for d in range(W.GIVE_UP_AFTER):
        got = W.fetch_missing_texts(db, sec, TODAY + td(days=d))
        assert got["no_item_text"] == 1
        again = W.fetch_missing_texts(db, sec, TODAY + td(days=d))  # same day: not re-read
        assert again["read"] == 0
    assert len(sec.urls) == W.GIVE_UP_AFTER
    last = W.fetch_missing_texts(db, sec, TODAY + td(days=W.GIVE_UP_AFTER))
    assert (last["missing"], last["unreadable"], last["read"]) == (0, 1, 0)
    out = W.refresh(db, NOW, TODAY)
    db.rollback()
    assert out["new_no_text"] == 0 and out["new_unreadable"] == 1


def test_a_filing_too_large_to_read_is_skipped_not_a_stop(db):
    # 23 Dec, the real fetch: one 8-K's full submission text passed the client's size limit and
    # the fetch stopped at read 350 of 486; it is now counted, tried again later, and skipped
    from sqlalchemy import update

    from app.db.models import Filing, Leadership8kText
    from app.services.sec_client import SecClientError

    _filing(db, OWNER, "PERSON CFO", DAY, title="Chief Financial Officer", n=7)
    _eight_k(db, "0000320193-26-000901", RECENT, None)
    _eight_k(db, "0000320193-26-000902", RECENT, None)
    db.execute(update(Filing).where(Filing.accession_number == "0000320193-26-000902")
               .values(primary_document="d902d8k.htm"))  # fmt: skip
    db.commit()
    sec = _Sec({"000032019326000901": SecClientError("SEC response exceeded size limit"),
                "000032019326000902": READABLE})  # fmt: skip
    got = W.fetch_missing_texts(db, sec, TODAY)
    assert (got["too_large"], got["added"], got["stopped"]) == (1, 1, None)
    assert any(u.endswith("/000032019326000902/d902d8k.htm") for u in sec.urls)  # its own doc
    assert db.get(Leadership8kText, ("0000320193-26-000902", "5.02")) is not None


@pytest.mark.parametrize("big", [0, 2, 4])  # first, middle, last (QA's batch 6 plan)
def test_too_large_anywhere_is_skipped_the_rest_read_and_the_counts_add_up(db, big):
    from app.services.sec_client import SecClientError

    _filing(db, OWNER, "PERSON CFO", DAY, title="Chief Financial Officer", n=7)
    accs = [f"0000320193-26-0009{i:02d}" for i in range(10, 15)]
    for a in accs:
        _eight_k(db, a, RECENT, None)
    bodies = {a.replace("-", ""): READABLE for a in accs}
    bodies[accs[big].replace("-", "")] = SecClientError("SEC response exceeded size limit")
    got = W.fetch_missing_texts(db, _Sec(bodies), TODAY)
    assert (got["too_large"], got["added"], got["stopped"]) == (1, 4, None)
    assert got["read"] == (got["added"] + got["replaced"] + got["raced"] + got["no_item_text"]
                           + got["not_found"] + got["too_large"])  # fmt: skip
    assert got["missing"] == 5 and got["unreadable"] == 0
    again = W.fetch_missing_texts(db, _Sec(bodies), TODAY)  # same day: the big one waits
    assert again["read"] == 0 and again["missing"] == 1


# ---- F-085/F-086 (QA and PM, 23 Dec): the people list never shows a withheld role "in office" ----
from tests.integration.test_leadership_k02b import _news  # noqa: E402


def _ceo_handover(db, old_later_form=False, kind="departure", effective=""):
    # the old CEO (also a director) leaves by an 8-K; the new CEO files a later Form 4 with the
    # title (HubSpot's shape, 12 Nov 2026: Rangan out, Halligan in)
    _filing(db, "0000009601", "OLD ANNA", DAY, title="Chief Executive Officer", director=True,
            n=31)  # fmt: skip
    _filing(db, "0000009602", "NEW BEN", RECENT, title="Chief Executive Officer", n=32)
    if old_later_form:
        _filing(db, "0000009601", "OLD ANNA", RECENT + timedelta(days=1),
                title="Chief Executive Officer", director=True, n=33)  # fmt: skip
    _news(db, "0000320193-26-000962", RECENT - timedelta(days=5), "Anna Old", kind,
          "Chief Executive Officer", effective, "Anna Old left.")  # fmt: skip
    _news(db, "0000320193-26-000963", RECENT - timedelta(days=5), "Ben New", "appointment",
          "Chief Executive Officer", "", "Ben New appointed.")  # fmt: skip
    db.commit()
    return _people(db)


def test_a_departed_ceo_reads_not_confirmed_while_the_new_one_stays_in_office(db):
    # F-086 (PM's neutral rule, 23 Dec): a leaving event later than the role's last form
    out, people = _ceo_handover(db)
    old, new = people["0000009601"], people["0000009602"]
    assert old["withheld"]["reason"] == "change_filed"
    assert set(old["withheld"]["roles"]) == {"officer_of", "director_of"}
    assert old["current"] is None
    assert all(r["in_force"] is None for r in old["roles"])
    assert new["withheld"] == {} and new["current"] is True  # an appointment never marks
    assert out["current_leadership"]["ceo"]["name"]


def test_a_later_form_naming_the_role_lifts_the_people_withhold(db):
    _, people = _ceo_handover(db, old_later_form=True)
    assert people["0000009601"]["withheld"] == {}


def test_a_leaving_date_still_ahead_or_in_a_later_year_does_not_mark(db):
    # JPMorgan's Barnum ("after Q1 2027 results"); Chevron's Pate (31 December 2026)
    _, people = _ceo_handover(db, effective=f"after the first quarter {TODAY.year + 1} results")
    assert people["0000009601"]["withheld"] == {}


def test_not_standing_marks_only_the_board_seat(db):
    # QA's trap: "CFO, Director" keeps its CFO part; only the director role is not confirmed
    _filing(db, "0000009611", "SEAT CARL", DAY, title="Chief Financial Officer", director=True,
            n=51)  # fmt: skip
    _news(db, "0000320193-26-000981", RECENT, "Carl Seat", "not_standing_for_reelection",
          "director", "", "Carl Seat will not stand.")  # fmt: skip
    db.commit()
    _, people = _people(db)
    seat = people["0000009611"]
    assert seat["withheld"]["roles"] == ["director_of"]
    roles = {r["role"]: r["in_force"] for r in seat["roles"]}
    assert roles == {"officer_of": True, "director_of": None} and seat["current"] is True


def test_the_slot_holder_named_interim_is_withheld_in_the_people_list_too(db):
    # 1630212's shape: the CEO slot is withheld, and the people list named the same person
    # "Interim CEO", current, which both pages rendered "In office"
    day = TODAY - timedelta(days=1)  # the newest titled form: Li holds the slot
    _filing(db, OWNER, "LI MENG", day, title="Interim CEO", n=41)
    _news(db, "0000320193-26-000971", day, "Meng Li", "appointment", "Interim CEO", "",
          "Meng Li appointed.")  # fmt: skip
    db.add(LeadershipWithheld(cik=AAPL, role="ceo", owner_cik=OWNER, reason="departure_filed",
                              after=day, filing_date=TODAY,
                              accession_number="0000320193-26-000972",
                              source_url=ARCH + "x-index.htm", built_at=NOW,
                              builder_sha="t"))  # fmt: skip
    db.commit()
    out, people = _people(db)
    assert out["current_leadership"]["ceo"] is None and out["withheld"]["ceo"]
    li = people[OWNER]
    assert li["withheld"]["role"] == "ceo" and li["withheld"]["roles"] == ["officer_of"]
    assert li["withheld"]["reason"] == out["withheld"]["ceo"]["reason"]
    assert li["current"] is None  # no other role in force


def test_a_deputy_cfo_is_not_the_cfo_in_the_people_list(db):
    from app.services.leadership import holds_title

    assert not holds_title("cfo", "Deputy CFO", set())
    assert not holds_title("cfo", "Assistant Chief Financial Officer", set())
    assert not holds_title("ceo", "Former CEO", set())
    assert not holds_title("chair", "Vice Chairman", set())
    assert not holds_title("chair", "Chair of the Audit Committee", set())
    assert not holds_title("ceo", "CEO, Consumer Division", set())
    assert holds_title("ceo", "Interim CEO", set()) and holds_title("ceo", "Acting CEO", set())
    assert holds_title("ceo", "Co-Chief Executive Officer", set())


def test_a_withhold_override_beats_the_pick_and_an_empty_one_leaves_no_one(db, monkeypatch):
    # F-087/F-088 (PM, 23 Dec): hand-confirmed lines, applied at every refresh
    from app.services import leadership as L

    _filing(db, OWNER, "PERSON CFO", DAY, title="Chief Financial Officer", n=7)
    _eight_k(db, "0000320193-26-000991", DAY - timedelta(days=20), NEUTRAL)
    monkeypatch.setattr(L, "slot_overrides", lambda: {
        (AAPL, "cfo"): {"action": "withhold", "accession": "0000320193-26-000991",
                        "withheld_reason": "departure_filed", "confirmed_by": f"QA {TODAY}"},
        (AAPL, "chair"): {"action": "empty", "confirmed_by": f"QA {TODAY}"},
    })  # fmt: skip
    rows, stats = W.build_rows(db, TODAY)
    held = next(r for r in rows if (r["cik"], r["role"]) == (AAPL, "cfo"))
    assert (held["reason"], held["accession_number"]) == ("departure_filed", "0000320193-26-000991")
    out, _ = _people(db)
    assert out["current_leadership"]["chair"] is None and "chair" not in out["withheld"]


def test_an_override_older_than_a_newer_form_is_reported_and_not_applied(db, monkeypatch):
    from app.services import leadership as L

    _filing(db, OWNER, "PERSON CFO", TODAY - timedelta(days=1), title="Chief Financial Officer",
            n=7)  # fmt: skip
    db.commit()
    monkeypatch.setattr(L, "slot_overrides", lambda: {
        (AAPL, "cfo"): {"action": "withhold", "accession": "0000320193-26-000992",
                        "withheld_reason": "departure_filed", "confirmed_by": "QA 2026-01-01"},
    })  # fmt: skip
    rows, stats = W.build_rows(db, TODAY)
    assert not any((r["cik"], r["role"]) == (AAPL, "cfo") for r in rows), (rows, stats)
    assert f"{AAPL} cfo" in stats.get("override_stale", []), stats


def test_a_dated_withhold_applies_from_its_day_and_not_before(db, monkeypatch):
    # PM, 23 Dec: a successor announced for a later day (Omada 1 Jan 2027, WM 4 Jan 2027): the
    # holder is right until then; the nightly refresh withholds from that day on
    from app.services import leadership as L

    _filing(db, OWNER, "PERSON CFO", DAY, title="Chief Financial Officer", n=7)
    _eight_k(db, "0000320193-26-000993", DAY - timedelta(days=20), NEUTRAL)
    starts = TODAY + timedelta(days=3)
    monkeypatch.setattr(L, "slot_overrides", lambda: {
        (AAPL, "cfo"): {"action": "withhold", "accession": "0000320193-26-000993",
                        "withheld_reason": "departure_filed", "confirmed_by": f"QA {TODAY}",
                        "from": starts.isoformat()},
    })  # fmt: skip
    rows, stats = W.build_rows(db, TODAY)
    assert not any((r["cik"], r["role"]) == (AAPL, "cfo") for r in rows), rows
    assert f"{AAPL} cfo from {starts.isoformat()}" in stats["override_pending"], stats
    for day in (starts, starts + timedelta(days=1)):
        rows, _ = W.build_rows(db, day)
        held = next(r for r in rows if (r["cik"], r["role"]) == (AAPL, "cfo"))
        assert held["accession_number"] == "0000320193-26-000993", day


def test_a_withhold_line_without_a_held_text_never_blocks_the_next_refresh(db, monkeypatch):
    # pv, 23 Dec: a hand-confirmed line may cite a filing with no 8-K text (a Form 4, or Ontrak's
    # 5.02 that only points to Item 8.01). The refresh's "text is gone" guard is for rows built
    # from a text: the second refresh must apply, not freeze the table
    from app.services import leadership as L

    _filing(db, OWNER, "PERSON CFO", DAY, title="Chief Financial Officer", n=7)
    db.commit()
    monkeypatch.setattr(L, "slot_overrides", lambda: {
        (AAPL, "cfo"): {"action": "withhold", "accession": "0000320193-26-000994",
                        "withheld_reason": "newer_holder_filed", "confirmed_by": f"QA {TODAY}"},
    })  # fmt: skip
    for _ in range(2):  # the second refresh finds the first's row in the table
        out = W.refresh(db, NOW, TODAY)
        db.commit()
        assert out["applied"], out.get("refused")
        row = db.get(LeadershipWithheld, (AAPL, "cfo", OWNER))
        assert row is not None
    assert (row.reason, row.accession_number) == ("newer_holder_filed", "0000320193-26-000994")


def test_a_chair_who_did_not_stand_is_withheld_after_the_annual_meeting(db):
    # F-089: Netflix's chair (8-K of 16 Apr 2026: no re-election, chairman until the 4 Jun
    # annual meeting; the 5.07 does not name him); CEO and CFO slots untouched
    from app.db.models import Filing, FilingSection, utcnow

    meeting = TODAY - timedelta(days=30)
    _filing(db, OWNER, "HASTINGS REED", DAY, title="Chairman", director=True, n=61)
    _news(db, "0000320193-26-000993", DAY + timedelta(days=10), "Reed Hastings",
          "not_standing_for_reelection", "Chairman", f"{meeting.year} annual meeting",
          "Reed Hastings will not stand for re-election.")  # fmt: skip
    acc = "0000320193-26-000994"
    db.add(Filing(cik=AAPL, accession_number=acc, form_type="8-K", items="5.07",
                  filing_date=meeting + timedelta(days=2), source_url=ARCH + acc,
                  first_detected_at=utcnow(), quality_status="ok"))  # fmt: skip
    db.add(FilingSection(cik=AAPL, accession_number=acc, item="5.07", status="ok",
                         source_url=ARCH + acc,
                         text=f"The Company held its annual meeting of stockholders on "
                              f"{meeting:%B} {meeting.day}, {meeting.year}. Directors elected: "
                              "Jane Roe, John Doe."))  # fmt: skip
    db.commit()
    rows, stats = W.build_rows(db, TODAY)
    chair = [r for r in rows if (r["cik"], r["role"]) == (AAPL, "chair")]
    assert chair and chair[0]["accession_number"] == "0000320193-26-000993"
    assert stats.get("not_standing") == 1
    assert not any((r["cik"], r["role"]) in ((AAPL, "ceo"), (AAPL, "cfo")) for r in rows)


def _line(owner, starts=""):
    return {(AAPL, "cfo"): {"action": "withhold", "accession": "0000320193-26-000993",
                            "withheld_reason": "departure_filed", "confirmed_by": f"QA {TODAY}",
                            "from": starts, "owner_cik": owner}}  # fmt: skip


def _held(rows):
    return next((r for r in rows if (r["cik"], r["role"]) == (AAPL, "cfo")), None)


def test_f094_the_leavers_own_forms_never_cancel_a_dated_line(db, monkeypatch):
    # PM, 23 Dec: a routine year-end Form 4 by the departing person (WM's Fish, Textron's
    # Donnelly) cancelled the line as "stale"; the line names its person and their forms keep it
    from app.services import leadership as L

    starts = TODAY + timedelta(days=3)
    _filing(db, OWNER, "PERSON CFO", DAY, title="Chief Financial Officer", n=7)
    _filing(db, OWNER, "PERSON CFO", starts - timedelta(days=1), title="Chief Financial Officer",
            n=8)  # fmt: skip
    _filing(db, OWNER, "PERSON CFO", starts + timedelta(days=4), title="Chief Financial Officer",
            n=9)  # fmt: skip
    _eight_k(db, "0000320193-26-000993", DAY - timedelta(days=20), NEUTRAL)
    monkeypatch.setattr(L, "slot_overrides", lambda: _line(OWNER, starts.isoformat()))
    for day in (starts, starts + timedelta(days=5)):
        rows, stats = W.build_rows(db, day)
        assert _held(rows) and _held(rows)["owner_cik"] == OWNER, (day, stats)
        assert not stats.get("override_stale"), stats
    # served: the leaver's form filed after the row was built does not lift it either
    W.replace_rows(db, [{**_held(rows), "after": (starts - timedelta(days=1)).isoformat()}], NOW)
    db.commit()
    out, _ = _people(db)
    assert out["current_leadership"]["cfo"] is None and out["withheld"]["cfo"]


def test_f094_an_undated_line_survives_a_late_form_by_the_leaver(db, monkeypatch):
    from app.services import leadership as L

    _filing(db, OWNER, "PERSON CFO", DAY, title="Chief Financial Officer", n=7)
    _filing(db, OWNER, "PERSON CFO", TODAY + timedelta(days=2), title="Chief Financial Officer",
            n=8)  # fmt: skip
    _eight_k(db, "0000320193-26-000993", DAY - timedelta(days=20), NEUTRAL)
    monkeypatch.setattr(L, "slot_overrides", lambda: _line(OWNER))
    rows, stats = W.build_rows(db, TODAY + timedelta(days=3))
    assert _held(rows) and not stats.get("override_stale"), stats


def test_f094_another_persons_new_form_makes_the_line_stale_and_reports_it(db, monkeypatch):
    from app.services import leadership as L

    _filing(db, OWNER, "PERSON CFO", DAY, title="Chief Financial Officer", n=7)
    _filing(db, "0000009409", "PERSON NEXT", TODAY + timedelta(days=2),
            title="Chief Financial Officer", n=8)  # fmt: skip
    _eight_k(db, "0000320193-26-000993", DAY - timedelta(days=20), NEUTRAL)
    monkeypatch.setattr(L, "slot_overrides", lambda: _line(OWNER))
    rows, stats = W.build_rows(db, TODAY + timedelta(days=3))
    held = _held(rows)
    assert held is None or held["accession_number"] != "0000320193-26-000993", held
    assert f"{AAPL} cfo" in stats["override_stale"], stats


def test_f094_the_person_is_shown_until_from_at_build_and_when_served(db, monkeypatch):
    # PM, 23 Dec: Textron's Donnelly is chair until 31 Dec and is shown until then. The line's own
    # 8-K announces the later change ("will step down ... effective <from>"); before `from` neither
    # the line nor that 8-K withholds the slot
    from app.services import leadership as L

    starts = TODAY + timedelta(days=3)
    _filing(db, OWNER, "PERSON CFO", DAY, title="Chief Financial Officer", n=7)
    _eight_k(db, "0000320193-26-000993", DAY + timedelta(days=10),
             f"Mr. Person will resign as Chief Financial Officer of the Company effective "
             f"{starts:%B} {starts.day}, {starts.year}, and Ms. Next will succeed "
             f"him.")  # fmt: skip
    monkeypatch.setattr(L, "slot_overrides", lambda: _line(OWNER, starts.isoformat()))
    for day in (TODAY, starts - timedelta(days=1)):
        rows, stats = W.build_rows(db, day)
        assert _held(rows) is None, (day, _held(rows))
        assert f"{AAPL} cfo from {starts.isoformat()}" in stats["override_pending"], stats
    out = W.refresh(db, NOW, TODAY)
    db.commit()
    assert out["applied"], out.get("refused")
    people, _ = _people(db)
    assert people["current_leadership"]["cfo"]["name"] and "cfo" not in people["withheld"]
    rows, _ = W.build_rows(db, starts)
    assert _held(rows)["accession_number"] == "0000320193-26-000993"


def test_f094_an_older_holder_behind_the_leaver_never_makes_the_line_stale(db, monkeypatch):
    # QA and PM, 23 Dec (1936224, 1781174): the leaver's exit form ends their role, the slot falls
    # back to an older holder with no form since the line was confirmed; that is not a new holder,
    # so the slot stays withheld (at build and when served) instead of showing the old name
    from app.services import leadership as L

    older = "0000009408"
    _filing(db, older, "PERSON OLD", DAY - timedelta(days=400), title="Chief Financial Officer",
            n=6)  # fmt: skip
    _filing(db, OWNER, "PERSON CFO", DAY, title="Chief Financial Officer", n=7)
    _eight_k(db, "0000320193-26-000993", DAY - timedelta(days=20), NEUTRAL)
    monkeypatch.setattr(L, "slot_overrides", lambda: _line(OWNER))
    rows, _ = W.build_rows(db, TODAY)
    W.replace_rows(db, rows, NOW)
    db.commit()
    _filing(db, OWNER, "PERSON CFO", TODAY + timedelta(days=1), title="Chief Financial Officer",
            box=True, n=8)  # fmt: skip  # the exit form: "no longer subject to Section 16"
    db.commit()
    people, _ = _people(db)  # served before the next refresh
    assert people["current_leadership"]["cfo"] is None, people["current_leadership"]["cfo"]
    rows, stats = W.build_rows(db, TODAY + timedelta(days=2))
    assert _held(rows) and _held(rows)["accession_number"] == "0000320193-26-000993", rows
    assert not stats.get("override_stale"), stats
    W.replace_rows(db, rows, NOW)
    db.commit()
    people, _ = _people(db)
    assert people["current_leadership"]["cfo"] is None, people["current_leadership"]["cfo"]


# F-109 (PM, 23 Dec): a read_no_change line acts on 8-Ks with a text too, scoped by role and person
BORETA = "0000009701"
BORETA_8K = "0000320193-26-000985"
BORETA_TEXT = ("As a result of the Appointment, Ronald Boreta, the Chief Executive Officer "
               "(Principal Executive Officer) of the Company, stepped down from the role of "
               "Principal Financial Officer and Chief Financial Officer of the Company, also "
               "effective on that day.")  # fmt: skip


@pytest.fixture
def overrides_file(tmp_path, monkeypatch):
    """A real overrides CSV in place of the shipped one, its cached readers cleared both ways."""
    from app.services import leadership as L

    caches = [f for f in (getattr(L, n, None) for n in ("slot_overrides", "read_no_change",
              "no_change_lines")) if hasattr(f, "cache_clear")]  # fmt: skip
    path = tmp_path / "overrides.csv"
    monkeypatch.setattr(L, "OVERRIDES", path)

    def write(lines):
        path.write_text("cik,role,action,accession,withheld_reason,note,confirmed_by,from,"
                        "owner_cik\n" + "".join(f"{AAPL},{role},read_no_change,{acc},,read,"
                                                f"QA 2026-12-23,,{owner}\n"
                                                for acc, role, owner in lines))  # fmt: skip
        for f in caches:
            f.cache_clear()

    yield write
    for f in caches:
        f.cache_clear()


def _boreta(db, write, lines):
    # his form is the newest naming either role, so he holds both slots
    _filing(db, BORETA, "BORETA RONALD", RECENT - timedelta(days=3),
            title="Chief Executive Officer and Chief Financial Officer", n=41)  # fmt: skip
    _eight_k(db, BORETA_8K, RECENT, BORETA_TEXT)
    _news(db, BORETA_8K, RECENT, "Ronald Boreta", "departure", "Chief Financial Officer", "",
          BORETA_TEXT)  # fmt: skip
    db.commit()
    write(lines)
    rows, _ = W.build_rows(db, TODAY)
    return {r["role"]: r["reason"] for r in rows if (r["cik"], r["owner_cik"]) == (AAPL, BORETA)}


def test_f109_without_a_line_both_slots_are_withheld(db, overrides_file):
    assert set(_boreta(db, overrides_file, [])) == {"ceo", "cfo"}


def test_f109_a_role_scoped_line_lifts_only_its_own_slot(db, overrides_file):
    # Boreta: the CEO stays; the CFO role the 8-K really changed stays withheld
    assert _boreta(db, overrides_file, [(BORETA_8K, "ceo", BORETA)]) == {"cfo": "departure_filed"}


def test_f109_a_star_line_applies_to_every_slot_of_the_company(db, overrides_file):
    assert _boreta(db, overrides_file, [(BORETA_8K, "*", "")]) == {}


def test_f109_the_people_list_no_longer_marks_the_named_person_from_that_8k(db, overrides_file):
    _boreta(db, overrides_file, [(BORETA_8K, "ceo", BORETA)])
    _, people = _people(db)
    assert people[BORETA]["withheld"].get("reason") != "change_filed"


# F-114 (PM, 23 Dec): a drop the refusal took for unexplained, explained by a blank slot or by the
# same slot still withheld under another holder; a real unexplained drop still refuses
def _old_row(db, owner=OWNER, acc="0000320193-26-000107"):
    _eight_k(db, acc, DAY + timedelta(days=30), LEAVES)
    db.add(LeadershipWithheld(cik=AAPL, role="cfo", owner_cik=owner, reason="departure_filed",
                              after=DAY, filing_date=DAY + timedelta(days=30),
                              accession_number=acc, source_url=ARCH + "x", built_at=NOW,
                              builder_sha="t"))  # fmt: skip
    db.commit()


def test_f114_a_slot_blank_by_an_empty_line_explains_the_drop(db, monkeypatch):
    from app.services import leadership as L

    _filing(db, OWNER, "PERSON CFO", DAY, title="Chief Financial Officer", n=7)
    _old_row(db)
    monkeypatch.setattr(L, "slot_overrides", lambda: {
        (AAPL, "cfo"): {"action": "empty", "confirmed_by": f"QA {TODAY}"}})  # fmt: skip
    out = W.refresh(db, NOW, TODAY)
    db.commit()
    assert out["applied"], out.get("refused")
    why = {(d["cik"], d["role"]): d["why"] for d in out["explained_drops"]}
    assert why[(AAPL, "cfo")] == "blank_empty_line"
    assert db.get(LeadershipWithheld, (AAPL, "cfo", OWNER)) is None


def test_f114_a_slot_blank_by_the_entity_guard_explains_the_drop(db):
    _filing(db, OWNER, "PERSON CAPITAL LLC", DAY, title="Chief Financial Officer", n=7)
    _old_row(db)
    out = W.refresh(db, NOW, TODAY)
    db.commit()
    assert out["applied"], out.get("refused")
    assert [d["why"] for d in out["explained_drops"] if d["role"] == "cfo"] == [
        "blank_not_a_person"
    ]


def test_f114_the_same_slot_still_withheld_under_another_holder_explains_the_drop(db, monkeypatch):
    # F-087 put the CFO in place of the deputy the old row named; the 8-K still withholds the slot
    _filing(db, OWNER, "PERSON CFO", DAY, title="Chief Financial Officer", n=7)
    _old_row(db, owner="0000009402")
    row = {"cik": AAPL, "role": "cfo", "owner_cik": OWNER, "reason": "departure_filed",
           "after": DAY.isoformat(), "filing_date": (DAY + timedelta(days=30)).isoformat(),
           "accession_number": "0000320193-26-000107", "source_url": ARCH + "x"}  # fmt: skip
    monkeypatch.setattr(W, "build_rows", lambda db, today: ([row], {
        "companies": 1, "slots": 1, "withheld": 1, "8-Ks": 1, "no text": 0, "blocked": [],
        "examined": {}}))  # fmt: skip
    out = W.refresh(db, NOW, TODAY)
    db.commit()
    assert out["applied"], out.get("refused")
    assert [(d["why"], d["now_owner_cik"]) for d in out["explained_drops"]] == [
        ("still_withheld", OWNER)
    ]


def test_f114_a_shown_slot_whose_text_still_gives_the_reason_still_refuses(db, monkeypatch):
    _filing(db, OWNER, "PERSON CFO", DAY, title="Chief Financial Officer", n=7)
    _old_row(db)
    monkeypatch.setattr(W, "build_rows", lambda db, today: ([], {
        "companies": 1, "slots": 1, "withheld": 0, "8-Ks": 1, "no text": 0, "blocked": [],
        "examined": {}}))  # fmt: skip
    out = W.refresh(db, NOW, TODAY)
    db.rollback()
    assert not out["applied"] and out["unexplained"] == [[AAPL, "cfo", OWNER]]
    assert out["explained_drops"] == []


def test_f114_a_read_no_change_line_on_the_rows_own_8k_explains_the_drop(db, overrides_file):
    # QA's F-109 lines lift a slot whose 8-K text reads as a departure (Boreta's shape)
    _filing(db, OWNER, "PERSON CFO", DAY, title="Chief Financial Officer", n=7)
    _old_row(db)
    overrides_file([("0000320193-26-000107", "cfo", OWNER)])
    out = W.refresh(db, NOW, TODAY)
    db.commit()
    assert out["applied"], out.get("refused")
    assert [d["why"] for d in out["explained_drops"]] == ["read_no_change_line"]


def test_f114_a_line_on_another_8k_or_person_does_not_explain_it(db, overrides_file, monkeypatch):
    _filing(db, OWNER, "PERSON CFO", DAY, title="Chief Financial Officer", n=7)
    _old_row(db)
    overrides_file([("0000320193-26-000199", "cfo", OWNER), ("0000320193-26-000107", "cfo",
                                                             "0000009999")])  # fmt: skip
    monkeypatch.setattr(W, "build_rows", lambda db, today: ([], {
        "companies": 1, "slots": 1, "withheld": 0, "8-Ks": 1, "no text": 0, "blocked": [],
        "examined": {}}))  # fmt: skip
    out = W.refresh(db, NOW, TODAY)
    db.rollback()
    assert not out["applied"] and out["unexplained"] == [[AAPL, "cfo", OWNER]]
