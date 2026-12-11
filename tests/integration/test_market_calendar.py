"""AV-9 and UX P2-3: /v1/calendar/market (docs/contracts/market-calendar.md): earnings filed and
expected, deadlines by filer status, late notices, IPOs and splits across every company, as JSON,
CSV and iCalendar."""

from __future__ import annotations

import json
from datetime import UTC, date, datetime, timedelta

from app.db.models import Company, Filing, IpoTerms
from app.services import market_calendar as mc

TODAY = date(2026, 12, 1)


def _co(db, cik, name, category="Large accelerated filer"):
    now = datetime.now(UTC)
    db.add(Company(cik=cik, legal_name=name, ticker=None, filer_category=category,
                   fiscal_year_end="1231", source_url="https://www.sec.gov/",
                   first_detected_at=now, quality_status="ok"))  # fmt: skip


def _f(db, cik, acc, form, filed, items=None, report=None):
    now = datetime.now(UTC)
    db.add(Filing(cik=cik, accession_number=acc, form_type=form, filing_date=filed,
                  report_date=report, items=items, source_url="https://www.sec.gov/x",
                  accepted_at=datetime(filed.year, filed.month, filed.day, 21, 5, tzinfo=UTC),
                  first_detected_at=now, quality_status="ok"))  # fmt: skip


def _seed(db):
    # A: last year's Q4 release on 2025-12-08 and a Q3 release on 2026-09-08 (still reporting)
    _co(db, "0000999101", "ALPHA CORP")
    _f(db, "0000999101", "0000999101-25-000001", "8-K", date(2025, 12, 8), "2.02,9.01")
    _f(db, "0000999101", "0000999101-26-000002", "8-K", date(2026, 9, 8), "2.02,9.01")
    # B: released last year, and this quarter's release is already filed (no expected date)
    _co(db, "0000999102", "BETA INC")
    _f(db, "0000999102", "0000999102-25-000001", "8-K", date(2025, 12, 10), "2.02")
    _f(db, "0000999102", "0000999102-26-000002", "8-K", date(2026, 9, 9), "2.02")
    _f(db, "0000999102", "0000999102-26-000003", "8-K", date(2026, 11, 30), "2.02,9.01")
    _f(db, "0000999102", "0000999102-26-000004", "8-K/A", date(2026, 12, 2), "2.02")  # same one
    # C: last year's release but nothing since (stopped reporting quarterly): no expected date
    _co(db, "0000999103", "GAMMA LTD")
    _f(db, "0000999103", "0000999103-25-000001", "8-K", date(2025, 12, 9), "2.02")
    # F: its expected date (2025-11-20 + 52 weeks = 2026-11-19) is before TODAY: never shown
    _co(db, "0000999106", "PHI CORP")
    _f(db, "0000999106", "0000999106-25-000001", "8-K", date(2025, 11, 20), "2.02")
    _f(db, "0000999106", "0000999106-26-000002", "8-K", date(2026, 8, 20), "2.02")
    # D: a large accelerated filer's quarter (10-Q due 40 days on) and a late notice
    _co(db, "0000999104", "DELTA CO")
    _f(
        db,
        "0000999104",
        "0000999104-26-000001",
        "10-K",
        date(2026, 2, 20),
        report=date(2025, 12, 31),
    )
    _f(db, "0000999104", "0000999104-26-000002", "10-Q", date(2026, 8, 5), report=date(2026, 6, 30))
    _f(db, "0000999104", "0000999104-26-000003", "NT 10-Q", date(2026, 12, 3))
    # E: an IPO priced in the range, with a 180-day lock-up
    _co(db, "0000999105", "EPSILON BIO", category="Emerging growth company")
    db.add(IpoTerms(cik="0000999105", accession_number="0000999105-26-000001", form_type="424B4",
                    filing_date=date(2026, 12, 4), source_url="https://www.sec.gov/ipo",
                    extractor_version="test",
                    terms=json.dumps({"lockup_expiry": {"value": "2027-06-02"},
                                      "lockup_days": {"value": 180}})))  # fmt: skip
    db.commit()


def test_earnings_filed_and_expected_with_their_rules(db):
    _seed(db)
    b = mc.build(db, date(2026, 11, 25), date(2026, 12, 31), ("earnings",), TODAY)
    items = [(i["company"]["name"], i["date"], i["expected"]) for i in b["data"]]
    assert ("Alpha Corp", "2026-12-07", True) in items  # 2025-12-08 + 52 weeks
    assert ("Beta Inc", "2026-11-30", False) in items  # filed, once (the 8-K/A is the same one)
    assert not [x for x in items if x[0] == "Beta Inc" and x[2]]  # already filed: none expected
    assert [x for x in items if x[0] == "Beta Inc"] == [("Beta Inc", "2026-11-30", False)]
    assert not [x for x in items if x[0] == "Gamma Ltd"]  # stopped reporting: none
    alpha = next(i for i in b["data"] if i["company"]["cik"] == "0000999101")
    assert alpha["derived"] is True and "52 weeks after the release of 2025-12-08" in alpha["basis"]
    assert alpha["source"]["source_url"].startswith("https://www.sec.gov/Archives/")
    beta = next(i for i in b["data"] if i["company"]["cik"] == "0000999102")
    assert beta["time_of_day"] == "post-market"  # 21:05 UTC is 16:05 in New York
    # an expected date is never shown for a past day
    past = mc.build(db, date(2026, 11, 1), date(2026, 11, 29), ("earnings",), TODAY)
    assert all(not i["expected"] for i in past["data"])
    assert not [i for i in past["data"] if i["company"]["name"] == "Phi Corp"]


def test_deadlines_by_status_late_notices_ipos_and_splits(db):
    _seed(db)
    b = mc.build(db, date(2026, 11, 1), date(2026, 12, 31), mc.KINDS, TODAY)
    d = [i for i in b["data"] if i["kind"] == "filing_deadline"]
    q3 = next(i for i in d if i["period_end"] == "2026-09-30" and i["form"] == "10-Q")
    assert q3["date"] == "2026-11-09" and q3["filer_status"] == "large accelerated"
    assert q3["companies"] >= 1 and "40 days after the quarter end" in q3["basis"]
    assert q3["title"].startswith("10-Q due: ") and "company" not in q3
    late = [i for i in b["data"] if i["kind"] == "late_notice"]
    assert [(i["title"], i["company"]["name"]) for i in late] == [("NT 10-Q filed", "Delta Co")]
    ipo = [i for i in b["data"] if i["kind"] == "ipo"]
    assert [(i["date"], i["derived"]) for i in ipo] == [("2026-12-04", False)]
    later = mc.build(db, date(2027, 5, 1), date(2027, 6, 30), ("ipo",), TODAY)
    assert [(i["title"], i["date"]) for i in later["data"]] == [("IPO lock-up ends", "2027-06-02")]
    splits = mc.build(db, date(2024, 6, 1), date(2024, 6, 30), ("split",), TODAY)["data"]
    nv = next(i for i in splits if i["ratio"] == "10:1")  # NVIDIA, 7 June 2024
    assert nv["date"] == "2024-06-07" and nv["source"]["source_url"].startswith("https://www.")
    assert b["counts"] == {k: sum(1 for i in b["data"] if i["kind"] == k) for k in mc.KINDS}


def test_route_pages_csv_ics_and_limits(client, auth, db):
    _seed(db)
    mc.reset_cache()
    params = {"from": "2026-11-01", "to": "2026-12-31", "limit": 2}
    r = client.get("/v1/calendar/market", params=params, headers=auth)
    assert r.status_code == 200, r.text
    b = r.json()
    assert len(b["data"]) == 2 and b["meta"]["has_more"] and b["meta"]["total"] > 2
    assert sum(b["counts"].values()) == b["meta"]["total"]
    csv = client.get("/v1/calendar/market", params={**params, "format": "csv"}, headers=auth)
    assert csv.headers["content-type"].startswith("text/csv")
    header = set(csv.text.splitlines()[0].split(","))
    assert {"date", "kind", "title", "derived", "company__name", "source__source_url"} <= header
    for bad, param in (({"from": "2026-01-01", "to": "2026-12-31"}, "to"),
                       ({"from": "2026-12-31", "to": "2026-12-01"}, "from"),
                       ({"kinds": "earnings,weather"}, "kinds")):  # fmt: skip
        e = client.get("/v1/calendar/market", params=bad, headers=auth)
        assert e.status_code == 422 and e.json()["error"]["param"] == param, bad


def test_ics_escapes_and_folds():
    long = "x" * 200
    body = {"data": [{"date": "2026-12-07", "kind": "earnings", "title": f"A; B, C\\D {long}",
                      "company": None, "source": None}]}  # fmt: skip
    text = mc.to_ics(body, "20261206T000000Z")
    unfolded = text.replace("\r\n ", "")
    assert "SUMMARY:A\\; B\\, C\\\\D " + long in unfolded
    assert all(len(line.encode()) <= 75 for line in text.split("\r\n"))
    assert (date(2026, 12, 7) + timedelta(days=1)).strftime("DTEND;VALUE=DATE:%Y%m%d") in text


def test_a_20f_deadline_is_grouped_as_a_foreign_private_issuer():
    """A 20-F's due date does not depend on filer status (the gate found an accelerated 20-F
    filer listed as "1 accelerated filer")."""
    from types import SimpleNamespace

    acc = SimpleNamespace(filer_category="Accelerated filer")
    assert mc.status_of(acc, "20-F") == "foreign private issuer"
    assert mc.status_of(acc, "10-Q") == "accelerated"
    assert mc.status_of(SimpleNamespace(filer_category="Large accelerated filer"), "10-K") == (
        "large accelerated")  # fmt: skip


def test_the_ics_feed_is_keyless_and_refuses_a_key_in_its_url(client, auth, db, settings):
    """PM 6 Dec: a calendar app stores, syncs and logs the subscription URL, so the feed needs no
    key and refuses one in its query (the demo key aside); the per-address limit applies."""
    from app.api import routes_public

    today = date.today()
    _co(db, "0000999201", "LATE CO")
    _f(db, "0000999201", "0000999201-26-000001", "NT 10-Q", today - timedelta(days=2))
    db.commit()
    mc.reset_cache()
    routes_public.ip_limiter.reset()
    r = client.get("/v1/calendar/market.ics")  # no key at all
    assert r.status_code == 200 and r.headers["content-type"].startswith("text/calendar")
    text = r.text
    assert text.startswith("BEGIN:VCALENDAR\r\n") and text.endswith("END:VCALENDAR\r\n")
    assert "SUMMARY:Late Co: NT 10-Q filed" in text
    assert "X-WR-CALDESC:Dated items come from the filings" in text  # the reader notes
    assert all(len(line.encode()) <= 75 for line in text.split("\r\n"))
    key = auth["X-API-Key"]
    bad = client.get("/v1/calendar/market.ics", params={"api_key": key})
    assert bad.status_code == 422 and bad.json()["error"]["param"] == "api_key"
    assert "never go in URLs" in bad.json()["error"]["message"]
    assert client.get("/v1/calendar/market.ics", params={"api_key": "demo"}).status_code == 200
    far = client.get("/v1/calendar/market.ics",
                     params={"to": (today + timedelta(days=60)).isoformat()})  # fmt: skip
    assert far.status_code == 422 and far.json()["error"]["param"] == "to"
    routes_public.ip_limiter.reset()
    from app.api import routes_calendar

    old = routes_calendar.ICS_LIMIT_PER_MINUTE
    routes_calendar.ICS_LIMIT_PER_MINUTE = 2
    try:
        codes = [client.get("/v1/calendar/market.ics").status_code for _ in range(3)]
        assert codes == [200, 200, 429]
    finally:
        routes_calendar.ICS_LIMIT_PER_MINUTE = old
        routes_public.ip_limiter.reset()


def test_the_public_twin_is_the_keyed_calendar_inside_the_keyless_window(client, auth, db,
                                                                          settings):  # fmt: skip
    """ui and PM 6 Dec: /v1/public/calendar/market serves signed-out readers the same items,
    counts and notes as the keyed JSON, for the .ics window only, without the demo cap."""
    from app.api import routes_public

    today = date.today()
    _co(db, "0000999201", "LATE CO")
    for i in range(12):  # more than the demo key's 10 rows
        _f(db, "0000999201", f"0000999201-26-0000{i:02d}", "NT 10-Q", today - timedelta(days=2))
    db.commit()
    mc.reset_cache()
    routes_public.ip_limiter.reset()
    r = client.get("/v1/public/calendar/market", params={"limit": 1000})
    assert r.status_code == 200, r.text
    assert r.headers["cache-control"] == "public, max-age=600"
    pub = r.json()
    keyed = client.get("/v1/calendar/market", params={"limit": 1000}, headers=auth).json()
    assert pub["data"] == keyed["data"] and pub["counts"] == keyed["counts"]
    assert pub["notes"] == keyed["notes"] and pub["meta"] == keyed["meta"]
    assert pub["meta"]["total"] >= 12 and len(pub["data"]) == pub["meta"]["total"]
    for bad, param in (({"to": (today + timedelta(days=31)).isoformat()}, "to"),
                       ({"from": (today - timedelta(days=8)).isoformat()}, "from"),
                       ({"kinds": "weather"}, "kinds"), ({"limit": 1001}, "limit")):  # fmt: skip
        e = client.get("/v1/public/calendar/market", params=bad)
        assert e.status_code == 422, bad
        if param != "limit":
            assert e.json()["error"]["param"] == param, bad
    csv = client.get("/v1/public/calendar/market", params={"format": "csv"})
    assert csv.status_code == 422 and csv.json()["error"]["param"] == "format"  # CSV stays keyed
    routes_public.ip_limiter.reset()
    settings.public_rate_limit_per_minute = 2
    try:
        codes = [client.get("/v1/public/calendar/market").status_code for _ in range(3)]
        assert codes == [200, 200, 429]
    finally:
        settings.public_rate_limit_per_minute = 0
        routes_public.ip_limiter.reset()


# ---- the keyless window's shared inputs (PM, 11 Dec: an uncached week took 1.7 s) -----------


def _gap_rows(db):
    """Rows inside the window's loads but outside some weeks' own: a report period 505 days
    back, a 2.02 release 530 days back, one filed 20 days ahead, and a report filed months
    before its period (the slack)."""
    _co(db, "0000999120", "GAP CO")
    _f(db, "0000999120", "0000999120-25-000001", "10-Q", TODAY - timedelta(days=480),
       report=TODAY - timedelta(days=505))  # fmt: skip
    _f(db, "0000999120", "0000999120-25-000002", "8-K", TODAY - timedelta(days=530), "2.02")
    _f(db, "0000999120", "0000999120-26-000003", "8-K", TODAY + timedelta(days=20), "2.02")
    _f(db, "0000999120", "0000999120-26-000004", "10-Q", TODAY - timedelta(days=610),
       report=TODAY - timedelta(days=470))  # fmt: skip
    db.commit()


def _accs(rows):
    if isinstance(rows, dict):
        return {cik: [f.accession_number for f in fs] for cik, fs in rows.items()}
    return [f.accession_number for f in rows]


def test_each_keyless_week_reads_exactly_the_rows_of_its_own_load(db):
    from app.services import company_calendar as cc

    _seed(db)
    _gap_rows(db)
    token = mc._today.set(TODAY)
    try:
        for d in range(-mc.KEYLESS_BACK, mc.KEYLESS_AHEAD - 5):
            start = TODAY + timedelta(days=d)
            end = start + timedelta(days=6)
            lo = start - timedelta(days=cc.REPORT_HISTORY_DAYS)
            assert _accs(mc._inputs(db, "reports", lo)) == _accs(
                cc.report_filings(db, None, start)), start  # fmt: skip
            r_lo = min(start, TODAY) - mc.YEAR - timedelta(days=mc.ACTIVE[1] + 40)
            r_hi = max(end, TODAY)
            assert _accs(mc._inputs(db, "releases", r_lo, r_hi)) == _accs(
                mc._release_rows(db, r_lo, r_hi)), start  # fmt: skip
        assert {k[0] for k in mc._inputs_cache} == {"reports", "releases"}  # one load each
    finally:
        mc._today.reset(token)


def test_a_week_built_from_the_shared_inputs_equals_one_built_alone(db, monkeypatch):
    _seed(db)
    _gap_rows(db)
    weeks = [TODAY + timedelta(days=d) for d in range(-mc.KEYLESS_BACK, mc.KEYLESS_AHEAD - 5)]
    shared = [mc.build(db, s, s + timedelta(days=6), mc.KINDS, TODAY) for s in weeks]
    assert mc._inputs_cache  # the window's loads were used
    mc.reset_cache()
    # no shared load covers any range: each week loads its own rows, as before 11 Dec
    monkeypatch.setattr(mc, "_window", lambda kind, today: (date.max, date.min))
    alone = [mc.build(db, s, s + timedelta(days=6), mc.KINDS, TODAY) for s in weeks]
    assert {k[0] for k in mc._inputs_cache} <= {"companies"}
    assert shared == alone
    assert sum(len(b["data"]) for b in shared) > 0


def test_a_range_outside_the_keyless_window_loads_its_own_rows(db):
    _seed(db)
    mc.build(db, date(2026, 11, 1), date(2026, 12, 31), mc.KINDS, TODAY)  # keyed range
    assert {k[0] for k in mc._inputs_cache} <= {"companies"}
