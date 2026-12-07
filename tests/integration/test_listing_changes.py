"""UX P1-12: a delisting and a new listing of one issuer a few days apart read as one change,
"ISIN changed" or "Moved venue", on both listing-event endpoints (app/services/markets/pairs.py)."""

from __future__ import annotations

import hashlib
import uuid
from datetime import UTC, date, datetime, timedelta

from app.db.models import ListedInstrument, ListingEvent, Market
from app.services import public as public_service

DAY = date(2026, 11, 20)  # a Friday


def _markets(db):
    for mic, region in (("XLON", "uk"), ("ALXP", "europe"), ("EXGM", "europe"),
                        ("MTAA", "europe"), ("XETA", "europe"), ("FRAA", "europe")):  # fmt: skip
        db.add(Market(mic=mic, name=mic, country="XX", region=region, source="esma_firds",
                      source_url="https://x"))  # fmt: skip
    db.flush()


def _event(db, isin, mic, name, kind, day, lei=None, itype="share"):
    now = datetime.now(UTC)
    key = f"{isin}{mic}{kind}{day}"
    inst = ListedInstrument(isin=isin, listing_key=f"{isin}-{mic}", mic=mic, issuer_name=name,
                            issuer_lei=lei, instrument_type=itype,
                            status="delisted" if kind == "delisting" else "listed",
                            source="esma_firds", source_url="https://x",
                            source_record_hash=hashlib.sha256(key.encode()).hexdigest(),
                            first_detected_at=now, last_seen_at=now, processed_at=now)  # fmt: skip
    same = db.query(ListedInstrument).filter_by(listing_key=inst.listing_key, mic=mic).first()
    if same is not None:  # the same line delisted and relisted: one instrument
        inst = same
    else:
        db.add(inst)
        db.flush()
    db.add(ListingEvent(id=uuid.uuid4(), instrument_id=inst.id, isin=isin,
                        listing_key=inst.listing_key, mic=mic, issuer_name=name,
                        event_type=kind, event_date=day,
                        event_key=hashlib.sha256(key.encode()).hexdigest(), source="esma_firds",
                        source_url="https://x", detected_at=now))  # fmt: skip


D, L = "delisting", "new_listing"
ROWS = [  # isin, mic, name, kind, days after DAY, LEI, instrument type
    # a share consolidation: new ISIN, same LEI, same venue (Friday out, Monday in)
    ("FR0010641449", "ALXP", "AGROGENERATION", D, 0, "969500RP2RIE", "share"),
    ("FR001401BA75", "ALXP", "AGROGENERATION", L, 3, "969500RP2RIE", "share"),
    # a venue move: the same ISIN on another market
    ("IT0005337818", "EXGM", "INTRED S.P.A.", D, 0, "815600CE74DA", "share"),
    ("IT0005337818", "MTAA", "INTRED S.P.A.", L, 3, "815600CE74DA", "share"),
    # a new holding company: a new LEI, the same name; the new line listed first
    ("JE00C08DXT95", "XLON", "IG GROUP HOLDINGS PLC", L, -1, "2138007ULK8T", "share"),
    ("GB00B06QFB75", "XLON", "IG GROUP HOLDINGS PLC", D, 0, "2138003A5Q1M", "share"),
    # one issuer on two venues: each venue's lines pair with each other, once
    ("DE000WNDL300", "XETA", "NAKIKI SE", D, 0, "529900WNDL", "share"),
    ("DE000A41YG13", "XETA", "NAKIKI SE", L, 1, "529900WNDL", "share"),
    ("DE000WNDL300", "FRAA", "NAKIKI SE", D, 0, "529900WNDL", "share"),
    ("DE000A41YG13", "FRAA", "NAKIKI SE", L, 1, "529900WNDL", "share"),
    # not changes: a takeover exit, a different class, too far apart, the same line relisted
    ("GB00BYZJ7G42", "XLON", "HARWORTH GROUP PLC", D, 0, "213800R8JSSG", "share"),
    ("GB00PREF0001", "XLON", "SPLIT CO PLC", D, 0, "2138SPLIT", "preferred_share"),
    ("GB00ORD00001", "XLON", "SPLIT CO PLC", L, 0, "2138SPLIT", "share"),
    ("GB00SLOW0001", "XLON", "SLOW PLC", D, 0, "2138SLOW", "share"),
    ("GB00SLOW0002", "XLON", "SLOW PLC", L, 9, "2138SLOW", "share"),
    ("GB00SAME0001", "XLON", "SAME PLC", D, 0, "2138SAME", "share"),
    ("GB00SAME0001", "XLON", "SAME PLC", L, 2, "2138SAME", "share"),
]


def _seed(db):
    _markets(db)
    for isin, mic, name, kind, days, lei, itype in ROWS:
        _event(db, isin, mic, name, kind, DAY + timedelta(days=days), lei, itype)
    db.commit()


def _by_isin(rows):
    return {(r["isin"], r["mic"], r["event_type"]): r.get("change") for r in rows}


def test_pairs_on_the_keyed_events_with_their_partner_off_the_page(client, auth, db):
    _seed(db)
    r = client.get("/v1/markets/events", params={"since": "2026-11-01", "limit": 200}, headers=auth)
    assert r.status_code == 200, r.text
    ch = _by_isin(r.json()["data"])
    agro = ch[("FR0010641449", "ALXP", "delisting")]
    assert agro == ch[("FR001401BA75", "ALXP", "new_listing")]  # both rows, one change
    assert agro == {
        "kind": "isin_changed", "match": "lei", "derived": True,
        "from": {"isin": "FR0010641449", "mic": "ALXP", "event_date": "2026-11-20"},
        "to": {"isin": "FR001401BA75", "mic": "ALXP", "event_date": "2026-11-23"},
    }  # fmt: skip
    intred = ch[("IT0005337818", "EXGM", "delisting")]
    assert intred["kind"] == "moved_venue" and intred["to"]["mic"] == "MTAA"
    ig = ch[("GB00B06QFB75", "XLON", "delisting")]
    assert ig["kind"] == "isin_changed" and ig["match"] == "name"  # listed the day before
    for mic in ("XETA", "FRAA"):  # each venue with its own new line, never across
        n = ch[("DE000WNDL300", mic, "delisting")]
        assert n["to"] == {"isin": "DE000A41YG13", "mic": mic, "event_date": "2026-11-21"}
    for key in (("GB00BYZJ7G42", "XLON", "delisting"), ("GB00PREF0001", "XLON", "delisting"),
                ("GB00SLOW0001", "XLON", "delisting"), ("GB00SAME0001", "XLON", "delisting"),
                ("GB00SAME0001", "XLON", "new_listing")):  # fmt: skip
        assert ch[key] is None, key
    # the partner off the page: one row only, still paired
    one = client.get("/v1/markets/events", params={"isin": "FR001401BA75"}, headers=auth).json()
    assert one["data"][0]["change"]["from"]["isin"] == "FR0010641449"


def test_pairs_on_the_public_listing_events(client, db):
    _seed(db)
    public_service.reset_cache()
    rows = client.get("/v1/public/listings/events").json()["data"]
    ch = _by_isin(rows)
    assert ch[("IT0005337818", "MTAA", "new_listing")]["kind"] == "moved_venue"
    assert ch[("GB00BYZJ7G42", "XLON", "delisting")] is None
