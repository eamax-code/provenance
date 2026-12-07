"""Keyless "Live from EDGAR" lists: stored data only, at most five rows, filing links only."""

from __future__ import annotations

import uuid
from datetime import date, timedelta

from app.db.models import Company, Filing, OfficerChange, utcnow
from app.services import live
from app.services import public as public_service

TODAY = date.today()


def _company(db, cik, name, ticker=None, sic=None):
    db.add(Company(cik=cik, legal_name=name, ticker=ticker, sic_code=sic, quality_status="ok",
                   source_url="https://www.sec.gov/", first_detected_at=utcnow()))  # fmt: skip


def _filing(db, cik, accn, form, days_ago, items=None):
    db.add(
        Filing(
            id=uuid.uuid4(), cik=cik, accession_number=accn, form_type=form, items=items,
            first_detected_at=utcnow(), quality_status="ok",
            filing_date=TODAY - timedelta(days=days_ago),
            source_url=f"https://www.sec.gov/Archives/edgar/data/{int(cik)}/{accn}-index.htm",
        )
    )  # fmt: skip


def test_public_ipos_and_events(client, db, fake_sec):
    public_service.reset_cache()
    _company(db, "0002130357", "Anthropic, PBC", "ANT")
    _company(db, "0000000001", "Quiet Co")  # no ticker yet
    _company(db, "0000000002", "Troubled Corp", "TRBL")
    _filing(db, "0002130357", "0002130357-26-000001", "S-1", 20)
    _filing(db, "0002130357", "0002130357-26-000002", "8-A12B", 4)
    _filing(db, "0002130357", "0002130357-26-000003", "424B4", 3)
    _filing(db, "0000000001", "0000000001-26-000001", "S-1", 2)
    _filing(db, "0000000002", "0000000002-26-000001", "8-K", 1, items="2.02,4.02,9.01")
    _filing(db, "0000000002", "0000000002-26-000002", "8-K", 2, items="2.02")
    _filing(db, "0000000002", "0000000002-26-000003", "10-Q", 1)  # not an event
    _filing(db, "0000000002", "0000000002-26-000009", "8-K", 40, items="1.03")  # too old
    db.add(
        OfficerChange(
            cik="0000000002", accession_number="0000000002-26-000004", seq=1,
            filing_date=TODAY - timedelta(days=1), person="Jane Roe",
            role="Executive Vice President and Chief Financial Officer",
            change_type="departure", source_url="https://www.sec.gov/Archives/x-index.htm",
            extractor_version="test",
        )
    )  # fmt: skip
    db.commit()

    calls = len(fake_sec.calls)
    r = client.get("/v1/public/ipos")
    assert r.status_code == 200 and r.headers["cache-control"].startswith("public")
    ipos = r.json()["data"]
    # newest milestone first: Quiet Co's S-1 (2 days ago), then Anthropic's 424B4 (3 days ago)
    assert [i["company_name"] for i in ipos] == ["Quiet Co", "Anthropic, PBC"]
    ant = ipos[1]
    assert ant["stage"] == "priced" and ant["form_type"] == "424B4" and ant["ticker"] == "ANT"
    assert ant["filing_url"].startswith("https://www.sec.gov/Archives/")
    assert ipos[0]["ticker"] is None and ipos[0]["stage"] == "filed"
    assert "not that shares trade" in r.json()["notes"][0]

    events = client.get("/v1/public/events").json()["data"]
    # newest first; on the same day the restatement outranks the officer change
    assert [(e["type"], e["short_label"]) for e in events] == [
        ("sec.restatement", "Restatement"),
        ("sec.officer_change", "CFO departs"),
        ("sec.results", "Results"),
    ]
    assert all(len(e["short_label"]) <= live.SHORT_MAX for e in events)
    assert all(e["filing_url"].startswith("https://www.sec.gov/") for e in events)
    assert len(fake_sec.calls) == calls  # never asks the SEC

    assert len(client.get("/v1/public/events?limit=1").json()["data"]) == 1
    assert client.get("/v1/public/events?limit=6").status_code == 422


def test_exchanges_and_form_10s_stay_off_the_strip(client, db):
    public_service.reset_cache()
    _company(db, "0001354457", "Nasdaq Stock Market LLC")
    _company(db, "0000000003", "Delisted Inc", "DLST")
    _company(db, "0000000004", "Some Fund LP")
    for n in range(live.EXCHANGE_FORM_25_MIN):
        _filing(db, "0001354457", f"0001354457-26-{n:06d}", "25-NSE", 1)
    _filing(db, "0000000003", "0001354457-26-000000", "25-NSE", 1)  # the same filing, issuer's row
    _filing(db, "0000000004", "0000000004-26-000001", "10-12G", 1)
    db.commit()
    events = client.get("/v1/public/events").json()["data"]
    assert [(e["company_name"], e["type"]) for e in events] == [("Delisted Inc", "sec.delisting")]
    assert client.get("/v1/public/ipos").json()["data"] == []  # a Form 10 is not an IPO


def test_deal_terms_reach_the_ipo_list_and_the_strip(client, db, auth):
    import json

    from app.db.models import IpoTerms

    public_service.reset_cache()
    _company(db, "0002130357", "Anthropic, PBC", "ANT")
    _filing(db, "0002130357", "0002130357-26-000001", "S-1", 20)
    _filing(db, "0002130357", "0002130357-26-000003", "424B4", 3)
    ev = "The initial public offering price per share is $83.00."
    db.add(IpoTerms(
        cik="0002130357", accession_number="0002130357-26-000003", form_type="424B4",
        filing_date=TODAY - timedelta(days=3), source_url="https://www.sec.gov/Archives/x.htm",
        extractor_version="ipo-terms-1",
        terms=json.dumps({"price_final": {"value": 83.0, "evidence": ev, "derived": False},
                          "currency": {"value": "USD", "evidence": ev, "derived": False}}),
    ))  # fmt: skip
    db.commit()
    row = client.get("/v1/public/ipos").json()["data"][0]
    assert row["price_final"] == 83.0 and row["currency"] == "USD" and row["price_low"] is None
    ipo = client.get("/v1/ipos?days=30", headers=auth).json()["data"][0]
    t = ipo["terms"]["price_final"]
    assert t["value"] == 83.0 and t["evidence"] == ev and t["form_type"] == "424B4"
    assert t["source_url"].startswith("https://www.sec.gov/")


def test_ipo_priced_is_the_first_424b4_after_registration_only(client, db):
    from app.services import filing_events, ipo_pipeline

    public_service.reset_cache()
    _company(db, "0002130357", "Anthropic, PBC", "ANT")
    _company(db, "0000000005", "Seasoned Co", "SEAS")
    _filing(db, "0002130357", "0002130357-26-000001", "S-1", 20)
    _filing(db, "0002130357", "0002130357-26-000003", "424B4", 3)
    _filing(db, "0000000005", "0000000005-24-000001", "10-K", 400)  # already reporting
    _filing(db, "0000000005", "0000000005-26-000001", "424B4", 2)  # a follow-on offering
    db.commit()
    assert ipo_pipeline.tag_all_priced(db) == 1
    assert ipo_pipeline.tag_all_priced(db) == 0  # idempotent
    assert filing_events.types_for("424B4", None, "sec.ipo_priced") == ["sec.ipo_priced"]
    assert filing_events.types_for("424B4", None, None) == []
    events = client.get("/v1/public/events").json()["data"]
    assert [(e["company_name"], e["short_label"]) for e in events] == [
        ("Anthropic, PBC", "IPO priced")
    ]


def test_public_pipeline_company_and_lockups(client, db, auth):
    import json

    from app.db.models import IpoTerms

    public_service.reset_cache()
    _company(db, "0002130357", "Anthropic, PBC", "ANT")
    _company(db, "0000000001", "Quiet Co")
    _filing(db, "0002130357", "0002130357-26-000001", "S-1", 20)
    _filing(db, "0002130357", "0002130357-26-000003", "424B4", 3)
    _filing(db, "0000000001", "0000000001-26-000001", "S-1", 2)
    soon = (TODAY + timedelta(days=60)).isoformat()
    db.add(IpoTerms(
        cik="0002130357", accession_number="0002130357-26-000003", form_type="424B4",
        filing_date=TODAY - timedelta(days=3), source_url="https://www.sec.gov/Archives/x.htm",
        extractor_version="ipo-terms-1",
        terms=json.dumps({
            "price_final": {"value": 83.0, "evidence": "The price is $83.00.", "derived": False},
            "lockup_expiry": {"value": soon, "evidence": "Derived: ...", "derived": True},
        }),
    ))  # fmt: skip
    db.commit()
    # the clock around the request, not TODAY (taken at import): a run that crosses midnight
    # must not fail on the window's from date
    before = date.today()
    body = client.get("/v1/public/ipos/pipeline").json()
    after = date.today()
    assert body["counts"]["priced"] == 1 and body["counts"]["filed"] == 1
    ant = next(r for r in body["data"] if r["cik"] == "0002130357")
    assert ant["terms"]["price_final"] == 83.0 and ant["derived_terms"] == ["lockup_expiry"]
    assert "evidence" not in json.dumps(ant)
    one = client.get("/v1/public/ipos/2130357").json()
    assert one["terms"]["price_final"]["evidence"] == "The price is $83.00."
    assert one["milestones"]["priced"]["form_type"] == "424B4"
    assert client.get("/v1/public/ipos/320193").status_code == 404
    assert body["window"]["activity_days"] == 120
    froms = {(d - timedelta(days=120)).isoformat() for d in (before, after)}
    assert body["window"]["from"] in froms
    assert set(body["window"]) == {"activity_days", "from"}
    assert client.get("/v1/public/ipos/pipeline?days=365").status_code == 422  # active only
    assert client.get("/v1/public/ipos/pipeline?lockup_within_days=365").status_code == 422
    soon_list = client.get("/v1/public/ipos/pipeline?lockup_within_days=90").json()["data"]
    assert [r["cik"] for r in soon_list] == ["0002130357"]
    keyed = client.get("/v1/ipos?lockup_expiry_within_days=30", headers=auth).json()["data"]
    assert keyed == []  # 60 days away


def test_older_ipos_need_a_key(client, db, auth):
    public_service.reset_cache()
    _company(db, "0000000007", "Old Listing Inc", "OLD")
    _filing(db, "0000000007", "0000000007-26-000001", "S-1", 300)
    _filing(db, "0000000007", "0000000007-26-000002", "424B4", 200)
    db.commit()
    r = client.get("/v1/public/ipos/7")
    assert r.status_code == 403 and r.json()["error"]["code"] == "key_required"
    assert client.get("/v1/ipos?days=365", headers=auth).json()["data"][0]["cik"] == "0000000007"


def test_funds_and_form_10s_are_not_company_ipos(client, db):
    from app.services import ipo_pipeline

    public_service.reset_cache()
    _company(db, "0000000011", "Bitwise Dogecoin ETF", sic="6221")
    _company(db, "0000000012", "Canary PEPE Trust")  # fund-like name, no revenue
    _company(db, "0000000013", "Pacaso Inc.")
    for cik in ("0000000011", "0000000012"):
        _filing(db, cik, f"{cik}-26-000001", "S-1", 10)
        _filing(db, cik, f"{cik}-26-000002", "424B4", 2)
    _filing(db, "0000000013", "0000000013-26-000001", "DRS", 30)
    _filing(db, "0000000013", "0000000013-26-000002", "10-12G", 2)
    db.commit()
    assert ipo_pipeline.tag_all_priced(db) == 0  # no fund pricing is an IPO pricing
    rows = client.get("/v1/public/ipos/pipeline").json()["data"]
    assert [(r["name"], r["stage"]) for r in rows] == [("Pacaso Inc.", "confidential")]


def test_the_pipeline_pages_filters_and_carries_its_featured_deal(client, db):
    """P1-13: a page of the active pipeline (top 25 and the rest on demand), counts for the whole
    window, and the opening deal with its evidence in the same response."""
    import json

    from app.db.models import IpoTerms

    public_service.reset_cache()

    def priced(cik, name, gross, sic=None):
        _company(db, cik, name, sic=sic)
        _filing(db, cik, f"{cik}-26-000001", "S-1", 30)
        _filing(db, cik, f"{cik}-26-000002", "424B4", 5)
        db.add(IpoTerms(
            cik=cik, accession_number=f"{cik}-26-000002", form_type="424B4",
            filing_date=TODAY - timedelta(days=5), source_url="https://www.sec.gov/Archives/x.htm",
            extractor_version="ipo-terms-1", terms=json.dumps({
                "price_final": {"value": 20.0, "evidence": f"{name} prices at $20.",
                                "derived": False},
                "gross_proceeds": {"value": gross, "evidence": "Gross proceeds.", "derived": False},
            })))  # fmt: skip

    priced("0000000101", "Big Deal Inc", 500e6)
    priced("0000000102", "Small Deal Inc", 100e6)
    priced("0000000103", "Blank Check Acquisition Corp", 900e6, sic="6770")  # largest, a SPAC
    for i in range(30):
        cik = f"00000002{i:02d}"
        _company(db, cik, f"Filer {i}")
        _filing(db, cik, f"{cik}-26-000001", "S-1", 10 + i)
    db.commit()
    url = "/v1/public/ipos/pipeline"
    full = client.get(url)
    page = client.get(url, params={"limit": 25})
    assert page.status_code == 200, page.text
    b = page.json()
    assert len(b["data"]) == 25 and b["total"] == 33 and sum(b["counts"].values()) == 33
    assert b["meta"] == {"limit": 25, "offset": 0, "has_more": True}
    assert len(page.content) < len(full.content)
    assert b["featured"]["cik"] == "0000000101"  # the largest priced deal, blank checks aside
    assert b["featured"]["terms"]["price_final"]["evidence"] == "Big Deal Inc prices at $20."
    assert b["featured"] == client.get("/v1/public/ipos/101").json()  # as the deal endpoint
    rest = client.get(url, params={"limit": 25, "offset": 25}).json()
    assert len(rest["data"]) == 8 and rest["meta"]["has_more"] is False
    assert "featured" not in rest and rest["counts"] == b["counts"]
    assert {r["cik"] for r in b["data"]} | {r["cik"] for r in rest["data"]} == {
        r["cik"] for r in full.json()["data"]}  # every company reachable  # fmt: skip
    only = client.get(url, params={"stage": "priced", "blank_check": "false"}).json()
    assert sorted(r["cik"] for r in only["data"]) == ["0000000101", "0000000102"]
    assert only["total"] == 2 and only["counts"] == b["counts"]
    assert client.get(url, params={"stage": "priced"}).json()["total"] == 3
    assert client.get(url, params={"limit": 201}).status_code == 422
    assert client.get(url, params={"stage": "rumoured"}).status_code == 422


def test_the_ipo_list_builds_its_pipeline_once_per_window(client, auth, db, monkeypatch):
    """ui 7 Dec: /v1/ipos rebuilt the whole pipeline on every call (about 2 s on the full data).
    It is now kept 60 s per start date and stage, as the public lists are; pages and filters
    reuse it."""
    from app.services import ipo_pipeline

    public_service.reset_cache()
    _company(db, "0002130357", "Anthropic, PBC", "ANT")
    _filing(db, "0002130357", "0002130357-26-000001", "S-1", 20)
    db.commit()
    real, calls = ipo_pipeline.companies, []
    monkeypatch.setattr(ipo_pipeline, "companies",
                        lambda *a, **k: calls.append(1) or real(*a, **k))  # fmt: skip
    for params in ({"limit": 5}, {"limit": 1, "offset": 0}, {"kind": "ipo"}):
        r = client.get("/v1/ipos", params=params, headers=auth)
        assert r.status_code == 200 and r.json()["data"][0]["cik"] == "0002130357", r.text
    assert len(calls) == 1
    client.get("/v1/ipos", params={"stage": "filed"}, headers=auth)  # another stage: its own build
    assert len(calls) == 2
