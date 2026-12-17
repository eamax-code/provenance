import pytest

from app.services import public as public_service
from tests.integration.test_section_search import stored_s1  # noqa: F401


def _pin_clock(monkeypatch, limiter, at: float = 1_800_000_030.0) -> None:
    """Every request lands in one fixed window: a minute boundary between two requests would
    otherwise reset the count and let one more through (once in a few hundred runs)."""
    check = limiter.check
    monkeypatch.setattr(limiter, "check", lambda key, limit, now=None: check(key, limit, now=at))


def _reset():
    from app.api import routes_public

    public_service.reset_cache()
    routes_public.ip_limiter.reset()


def test_plans_are_public_and_match_config(client):
    _reset()
    r = client.get("/v1/public/plans")
    assert r.status_code == 200, r.text
    body = r.json()
    names = [p["name"] for p in body["data"]]
    # internal and legacy pilot are hidden (G-01: one source, app/core/plans.py)
    assert names == ["free", "analyst", "builder", "team", "enterprise"]
    builder = next(p for p in body["data"] if p["name"] == "builder")
    assert builder["featured"] is True and builder["rate_limit_per_minute"] == 300
    assert builder["monthly_request_quota"] == 500_000 and builder["max_watches"] == 100
    assert builder["price_usd_per_month"] == 159 and builder["annual_price_usd_per_month"] == 127
    # pricing of 13 Dec 2026, additive fields: the launch price and what yearly billing saves
    assert (builder["launch_price_usd_per_month"], builder["launch_discount_pct"],
            builder["yearly_total_usd"], builder["yearly_saving_usd"],
            builder["yearly_saving_pct"]) == (95, 40, 1524, 384, 20)  # fmt: skip
    assert builder["launch_saving_usd"] == 384
    assert (body["launch_months"], body["launch_signup_window_months"],
            body["launch_starts"]) == (6, 3, None)  # fmt: skip
    assert builder["commercial_use"] is True and builder["keys"] == 5 and builder["features"]
    ent = body["data"][-1]
    assert ent["price_usd_per_month"] is None and ent["price_display"] == "From $3,000"
    assert ent["launch_price_usd_per_month"] is None and ent["launch_discount_pct"] is None
    assert "overage" not in r.text.lower() and "with_billing" not in r.text
    assert body["max_export_rows"] == 1000 and "not affiliated" in body["disclaimer"]
    assert r.headers["Cache-Control"].startswith("public, max-age=")
    free = body["data"][0]
    limits = ("max_watchlists", "max_watchlist_companies", "max_watchlist_columns")
    assert [free[k] for k in limits] == [3, 50, 8] and builder["max_watchlists"] == 25


def test_showcase_list_default_is_recent_ingested_companies(
    client, db, sec_client, tickers_payload, fake_sec
):
    from app.services.ingestion import import_ticker_mapping, ingest_company

    _reset()
    import_ticker_mapping(db, tickers_payload)  # known but not ingested companies must not appear
    ingest_company(db, sec_client, "320193")
    ingest_company(db, sec_client, "789019")
    db.commit()
    calls_before = len(fake_sec.calls)
    r = client.get("/v1/public/companies")
    assert r.status_code == 200, r.text
    data = r.json()["data"]
    assert [c["cik"] for c in data] == [
        "0000320193",
        "0000789019",
    ]  # AAPL filed 2024-11, MSFT 2024-07
    aapl = data[0]
    assert aapl["legal_name"] == "Apple Inc." and aapl["ticker"] == "AAPL"
    assert (
        aapl["latest_filing"]["form_type"] == "10-K"
        and aapl["latest_filing"]["filing_date"] == "2024-11-01"
    )
    rev = aapl["latest_annual_revenue"]
    assert (
        rev["value"] == 391035000000 and rev["unit"] == "USD" and rev["period_end"] == "2024-09-28"
    )
    assert rev["source_url"].startswith("https://www.sec.gov/") and rev["accession_number"]
    assert data[1]["latest_annual_revenue"] is None  # MSFT revenue is ambiguous in the fixture
    assert len(fake_sec.calls) == calls_before  # no SEC call from public endpoints
    assert r.json()["meta"]["showcase_source"] == "recent"


def test_showcase_configured_list_and_cap(client, db, sec_client, settings, monkeypatch):
    from app.services.ingestion import ingest_company

    _reset()
    ingest_company(db, sec_client, "320193")
    ingest_company(db, sec_client, "789019")
    db.commit()
    monkeypatch.setattr(settings, "public_showcase_ciks", "789019")
    body = client.get("/v1/public/companies").json()
    assert [c["cik"] for c in body["data"]] == ["0000789019"] and body["meta"][
        "showcase_source"
    ] == "configured"
    assert client.get("/v1/public/companies/320193").status_code == 404  # outside the showcase
    _reset()
    monkeypatch.setattr(settings, "public_showcase_ciks", "")
    monkeypatch.setattr(settings, "public_showcase_limit", 1)
    assert [c["cik"] for c in client.get("/v1/public/companies").json()["data"]] == ["0000320193"]


def test_company_bundle(client, ingested_aapl, fake_sec):
    _reset()
    calls_before = len(fake_sec.calls)
    r = client.get("/v1/public/companies/320193")
    assert r.status_code == 200, r.text
    b = r.json()
    assert b["company"]["cik"] == "0000320193" and "source_url" not in b["company"]
    assert "data.sec.gov" not in r.text and "first_detected_at" not in r.text
    assert len(b["filings"]) == 6 and b["filings"][0]["accession_number"] == "0000320193-24-000123"
    assert (
        b["filings"][0]["accepted_at"] == "2024-11-01T06:01:36Z"
        and b["filings"][0]["source_published_at"] is None
    )
    metrics = {m["metric"]: m for m in b["metrics"]}
    assert set(metrics) == {
        "revenue",
        "operating_income",
        "net_income",
        "total_assets",
        "operating_cash_flow",
    }
    rev = metrics["revenue"]["facts"]
    assert [f["period_end"] for f in rev] == ["2024-09-28", "2023-09-30"]
    assert (
        rev[0]["value"] == 391035000000
        and rev[0]["mapping_version"] == "1.6.1"
        and rev[0]["quality_status"] == "ok"
    )
    assert rev[0]["source_tag"] and rev[0]["source_url"].startswith("https://www.sec.gov/")
    assert metrics["total_assets"]["facts"][0]["period_type"] == "instant"
    # cover page (D-02): the latest cover figure with its filing
    so = b["cover"]["shares_outstanding"]
    assert so["unit"] == "shares" and so["value"] > 0 and so["form_type"] in ("10-K", "10-Q")
    assert so["source_url"].startswith("https://www.sec.gov/") and "fiscal_year_end" in b["cover"]
    assert (
        b["freshness"]["status"] == "ok"
        and b["freshness"]["latest_filing"]["publication_to_detection_seconds"] is None
    )
    assert any("not affiliated" in n for n in b["notes"]) and "mapping_version" in b
    assert len(fake_sec.calls) == calls_before
    text = r.text.lower()
    for forbidden in ("api_key", "key_hash", "pepper", "owner_email", "watch"):
        assert forbidden not in text


def test_company_bundle_reports_absent_metrics(client, db, sec_client):
    from app.services.ingestion import ingest_company

    _reset()
    ingest_company(
        db, sec_client, "789019"
    )  # MSFT fixture lacks net income and operating cash flow
    db.commit()
    b = client.get("/v1/public/companies/789019").json()
    metrics = {m["metric"]: m for m in b["metrics"]}
    assert metrics["net_income"]["facts"] == [] and metrics["net_income"]["status"] == "unavailable"
    assert metrics["revenue"]["status"] == "ambiguous_mapping" and metrics["revenue"]["facts"] == []
    assert metrics["total_assets"]["status"] == "ok"


def test_public_404s_do_not_trigger_ingestion(client, fake_sec, db, tickers_payload):
    from app.services.ingestion import import_ticker_mapping

    _reset()
    import_ticker_mapping(db, tickers_payload)
    db.commit()
    before = len(fake_sec.calls)
    r = client.get("/v1/public/companies/1318605")  # known from tickers, never ingested
    assert r.status_code == 404 and r.json()["error"]["code"] == "company_not_found"
    assert client.get("/v1/public/companies/ab!c").status_code == 422
    assert len(fake_sec.calls) == before


def test_public_cache_and_rate_limit(client, ingested_aapl, monkeypatch):
    from app.api import routes_public

    _reset()
    first = client.get("/v1/public/companies").json()["generated_at"]
    assert client.get("/v1/public/companies").json()["generated_at"] == first
    monkeypatch.setattr(routes_public, "PUBLIC_RATE_LIMIT_PER_MINUTE", 3)
    _pin_clock(monkeypatch, routes_public.ip_limiter)
    routes_public.ip_limiter.reset()
    for _ in range(3):
        assert client.get("/v1/public/plans").status_code == 200
    r = client.get("/v1/public/plans")
    assert r.status_code == 429 and "Retry-After" in r.headers
    routes_public.ip_limiter.reset()


def test_public_endpoints_not_metered_and_in_openapi(client, auth, ingested_aapl):
    _reset()
    client.get("/v1/public/plans")
    client.get("/v1/public/companies")
    usage = client.get("/v1/developer/usage", headers=auth).json()
    assert not any(route.startswith("/v1/public") for route in usage["requests_by_route"])
    spec = client.get("/openapi.json").json()
    for path in ("/v1/public/plans", "/v1/public/companies", "/v1/public/companies/{cik}"):
        assert spec["paths"][path]["get"]["security"] == []
    assert "/v1/public/companies" in client.get("/llms.txt").text


def test_public_pages_are_served(client, site_companies):
    for path in ("/companies/", "/status/", "/companies/0000320193"):
        r = client.get(path)
        assert r.status_code == 200 and r.headers["content-type"].startswith("text/html"), path
        script = "/companies/page/page.js" if path[-1].isdigit() else "/public.js"
        assert "not affiliated" in r.text.lower() and script in r.text, path
    assert "/v1/public/companies" in client.get("/public.js").text
    html = client.get("/").text
    assert "/v1/public/companies" in html and 'id="live-data"' in html and "/home-live.js" in html
    # pricing reads the static copy of the plan table; the live strip reads the public endpoints
    live = client.get("/home-live.js").text
    assert "/plans.json" in live and "/v1/public/ipos" in live and "/v1/public/events" in live


def test_public_listing_events_and_page(client, db):
    from datetime import UTC, datetime, timedelta

    from app.services.markets import ingest
    from app.services.markets.records import ListingRecord

    _reset()
    ingest.ensure_market(
        db,
        "XPAR",
        "Euronext Paris",
        "FR",
        "europe",
        "esma_firds",
        "https://registers.esma.europa.eu/",
    )
    db.commit()
    now = datetime.now(UTC)
    ingest.ingest_records(
        db,
        [
            ListingRecord(
                isin="FR001400AJ45",
                mic="XPAR",
                issuer_name="Exosens",
                issuer_lei="969500ABCDEFGHIJ1234",
                source="esma_firds",
                source_url="https://firds.esma.europa.eu/firds/DLTINS.zip",
                first_trade_date=now.date() - timedelta(days=2),
            )
        ],
        "esma_firds",
        now=now,
    )
    r = client.get("/v1/public/listings/events")
    assert r.status_code == 200, r.text
    body = r.json()
    assert (
        body["data"][0]["event_type"] == "new_listing" and body["data"][0]["isin"] == "FR001400AJ45"
    )
    assert (
        body["venues"]["XPAR"]["region"] == "europe"
        and "not an IPO determination" in body["disclaimer"]
    )
    assert "X-API-Key" not in r.request.headers
    spec = client.get("/openapi.json").json()
    assert spec["paths"]["/v1/public/listings/events"]["get"]["security"] == []
    page = client.get("/listings/")
    assert page.status_code == 200 and "/v1/public/listings/events" in client.get("/public.js").text
    assert "not affiliated" in page.text.lower() and 'id="listings-table"' in page.text


def test_annual_report_is_preferred_over_a_proxy_statement(client, db, ingested_aapl):
    """A DEF 14A repeats net income in its pay-versus-performance table, filed after the 10-K;
    the figure must still cite the annual report."""
    from datetime import date

    from sqlalchemy import select

    from app.db.models import FinancialFact
    from app.services import public

    ten_k = db.scalars(
        select(FinancialFact).where(
            FinancialFact.cik == "0000320193",
            FinancialFact.metric == "net_income",
            FinancialFact.period_class == "annual",
            FinancialFact.form_type == "10-K",
        )
    ).first()
    proxy = FinancialFact(
        **{
            c.name: getattr(ten_k, c.name)
            for c in FinancialFact.__table__.columns
            if c.name
            not in ("id", "form_type", "filed_date", "accession_number", "observation_key")
        },
        form_type="DEF 14A",
        filed_date=date(2099, 1, 1),
        accession_number="0000320193-99-000001",
        observation_key="proxy-repeat",
    )
    db.add(proxy)
    db.commit()
    public.reset_cache()
    series = public._annual_series(db, "0000320193", "net_income", 5)
    match = [f for f in series if f.period_end == ten_k.period_end]
    assert match and match[0].form_type == "10-K"


def test_theme_and_gamification_prototypes_are_served(client):
    pages = {"/poc/themes/": "?compare=1", "/poc/gamification/": "/poc/gamification/game.js"}
    for path, hook in pages.items():
        r = client.get(path)
        assert r.status_code == 200 and hook in r.text, path
        assert 'name="robots" content="noindex"' in r.text, path
    css = client.get("/poc/poc.css").text
    for theme in ("archive-dark", "ledger", "terminal"):
        assert f'[data-theme="{theme}"]' in css
    game = client.get("/poc/gamification/game.js").text
    # the real public API; progress stays in the browser
    assert "/v1/public/" in game and "localStorage" in game


def test_public_company_search(client, ingested_aapl, fake_sec):
    _reset()
    calls = len(fake_sec.calls)
    r = client.get("/v1/public/companies/search?q=aapl")
    assert r.status_code == 200 and r.headers["cache-control"].startswith("public")
    top = r.json()["data"][0]
    assert top["cik"] == "0000320193" and top["ticker"] == "AAPL"
    assert set(top) == {"cik", "display_name", "ticker", "exchange", "matched_former_name",
                        "match_type", "is_public_page"}  # fmt: skip
    assert client.get("/v1/public/companies/search?q=320193").json()["data"][0]["cik"] == (
        "0000320193"
    )
    assert client.get("/v1/public/companies/search?q=").status_code == 422
    assert len(fake_sec.calls) == calls  # never asks the SEC


def test_coverage_ignores_impossible_periods(client, db, ingested_aapl, settings):
    from datetime import date

    from sqlalchemy import select

    from app.db.models import FinancialFact
    from app.services import coverage

    f = db.scalar(select(FinancialFact).where(FinancialFact.metric == "revenue").limit(1))
    f.period_end, f.quality_status = date(1927, 12, 31), "ok"  # a filer typo in a date context
    db.commit()
    body = coverage.refresh(db, settings)
    rev = next(m for m in body["metrics"] if m["metric"] == "revenue")
    assert rev["earliest_year"] >= 1993 and body["suspicious_periods"] >= 1
    assert body["history"]["earliest_fact_year"] >= 1993
    assert "read on demand" in body["forms"][-1]["basis"]


def test_coverage_leads_with_periods_that_have_an_ok_figure(db, settings, ingested_aapl):
    """What a user meets first: for each company and period, is there an ok figure; the row %
    (alternate tags kept for audit) beside it."""
    from app.services import coverage

    data = coverage.compute(db, settings)
    rev = next(m for m in data["metrics"] if m["metric"] == "revenue")
    assert list(rev)[4] == "periods_ok_pct" and 0 < rev["periods_ok_pct"] <= 100
    assert rev["periods_ok_pct"] >= rev["ok_pct"]
    assert "never deleted" in data["metrics_note"]
    # what a metric leaves out is said beside it (IFRS banks' total operating income, 1.4.1)
    assert "IFRS banks" in rev["note"]
    assert next(m for m in data["metrics"] if m["metric"] == "total_assets")["note"] is None


def test_public_ip_limit_can_be_raised_by_settings(client, app, settings):
    from app.api import routes_public

    routes_public.ip_limiter.reset()
    settings.public_rate_limit_per_minute = 2
    assert client.get("/v1/public/plans").status_code == 200
    assert client.get("/v1/public/plans").status_code == 200
    assert client.get("/v1/public/plans").status_code == 429
    settings.public_rate_limit_per_minute = 0  # the built-in 60 again
    routes_public.ip_limiter.reset()
    assert client.get("/v1/public/plans").status_code == 200


def test_public_search_says_how_each_result_matched(client, db, ingested_aapl):
    from app.db.models import CompanyAlias

    db.add(CompanyAlias(cik="0000320193", alias="APPL", kind="former_ticker"))
    db.commit()
    by = lambda q: client.get(f"/v1/public/companies/search?q={q}").json()["data"][0]  # noqa: E731
    assert by("AAPL")["match_type"] == "ticker"
    assert by("320193")["match_type"] == "cik"
    assert by("Apple")["match_type"] == "name"
    assert by("APPL")["match_type"] == "former_ticker"


def test_filtering_endpoints_refuse_unknown_parameters(client, auth, ingested_aapl):
    """?type= is not ?event_type=: a typo must fail loudly, never return the whole feed."""
    r = client.get("/v1/events?type=sec.auditor_change", headers=auth)
    assert r.status_code == 422 and r.json()["error"]["code"] == "unknown_parameter"
    assert "types" in r.json()["error"]["message"]  # the closest real names are suggested
    r = client.get("/v1/companies/320193/facts?metrc=revenue", headers=auth)
    assert r.status_code == 422 and "metric" in r.json()["error"]["message"]
    r = client.get("/v1/facts/screen?metric=revenue&year=2024&lmit=5", headers=auth)
    assert r.status_code == 422
    assert client.get("/v1/events?event_type=sec.results", headers=auth).status_code == 200


# A filtered feed containing only the asked type is covered by
# test_filing_events.py::test_feed_carries_event_types_and_filters_by_them.


def test_identical_keyless_answers_are_computed_once(client, monkeypatch):
    """P1-11: /v1/public/events (about 3 s) is the same for every visitor: a second call within
    the cache window does not run the query again; other parameters are their own entry."""
    from app.api import routes_public
    from app.services import live

    calls = []
    real = live.public_events
    monkeypatch.setattr(live, "public_events",
                        lambda db, limit: calls.append(limit) or real(db, limit))  # fmt: skip
    routes_public.reset_public_cache()
    a = client.get("/v1/public/events", params={"limit": 5})
    b = client.get("/v1/public/events", params={"limit": 5})
    assert a.status_code == b.status_code == 200 and a.json() == b.json()
    assert calls == [5]
    client.get("/v1/public/events", params={"limit": 3})
    assert calls == [5, 3]
    assert a.headers["Cache-Control"].startswith("public, max-age=")
    routes_public.reset_public_cache()


def test_coverage_says_what_filing_search_can_find(client, stored_s1):  # noqa: F811
    """P1-5: the search page says what is searchable before anyone searches."""
    from app.api import routes_public
    from app.services import filing_search

    filing_search.reset_section_map()
    routes_public.reset_public_cache()
    body = client.get("/v1/public/coverage").json()
    secs = body["search_sections"]
    assert secs and {"section", "items", "forms", "sections", "companies"} <= set(secs[0])
    assert sum(s["companies"] for s in secs) >= 1
    filing_search.reset_section_map()


def test_showcase_cards_carry_the_trend_with_filings(client, ingested_aapl):
    """PM 6 Dec: the Explorer cards' YoY, margin and sparkline, filed figures only."""
    _reset()
    (c,) = client.get("/v1/public/companies").json()["data"]
    assert c["latest_filing"]["form_label"]  # the overview's own plain name
    hist = c["revenue_history"]
    assert 1 <= len(hist) <= 5
    assert [h["period_end"] for h in hist] == sorted(h["period_end"] for h in hist)
    assert all(h["source_url"].startswith("https://www.sec.gov/Archives/") for h in hist)
    latest = hist[-1]
    assert latest["value"] == float(c["latest_annual_revenue"]["value"])  # the same year
    prior = c["revenue_prior_year"]
    assert prior == hist[-2]
    assert c["revenue_yoy_pct"] == round((latest["value"] - prior["value"]) / prior["value"] * 100,
                                         1)  # fmt: skip
    m = c["operating_margin"]
    assert m["formula"] == "Operating income / Revenue" and m["inputs"] and m["unit"] == "%"
    assert m["fiscal_year"] == latest["fiscal_year"]


def test_an_old_years_margin_is_not_on_the_card(client, ingested_aapl, monkeypatch):
    """Berkshire: operating income last reported for FY2012; no margin beside FY2025 revenue."""
    from app.services import key_stats

    real = key_stats.build

    def old(db, company, as_of=None, fields=None):
        out = real(db, company, as_of=as_of, fields=fields)
        for r in out["rows"]:
            r["period_label"] = "FY2012"
        return out

    monkeypatch.setattr(key_stats, "build", old)
    _reset()
    (c,) = client.get("/v1/public/companies").json()["data"]
    assert c["operating_margin"] is None and c["revenue_history"]


def test_coverage_note_in_plain_words_for_readers(client):
    from app.api import routes_public
    from app.services.coverage import METRICS_NOTE_READER

    _reset()
    routes_public.reset_public_cache()
    b = client.get("/v1/public/coverage").json()
    detail = {(d["audience"], d["text"]) for d in b["notes_detail"]}
    assert ("reader", METRICS_NOTE_READER) in detail
    assert ("developer", b["metrics_note"]) in detail  # the field names stay, for developers
    assert "_pct" not in METRICS_NOTE_READER


def test_the_static_plans_file_has_the_api_keys_at_every_level(client):
    # 13 Dec: /plans.json lacked launch_months and the home page printed "first undefined
    # months". Same keys as /v1/public/plans at every level, except generated_at (time-varying,
    # the API's) and source (where the static copy comes from, the file's)
    import json
    from pathlib import Path

    _reset()
    api = client.get("/v1/public/plans").json()
    static = json.loads((Path(__file__).resolve().parents[2] / "site" / "plans.json").read_text())

    def keys(x, path=""):
        if isinstance(x, dict):
            out = set()
            for k, v in x.items():
                out |= {f"{path}/{k}"} | keys(v, f"{path}/{k}")
            return out
        if isinstance(x, list):
            return set().union(*(keys(v, f"{path}[]") for v in x)) if x else set()
        return set()

    assert keys(api) - {"/generated_at"} == keys(static) - {"/source"}
    assert [p["name"] for p in static["data"]] == [p["name"] for p in api["data"]]


@pytest.mark.parametrize("chat", [False, True])
def test_public_plans_follow_the_chat_flag(client, settings, monkeypatch, chat):
    _reset()
    monkeypatch.setattr(settings, "chat_enabled", chat)  # as tests/integration/test_chat_off.py
    plans = client.get("/v1/public/plans").json()["data"]
    analyst = next(p for p in plans if p["name"] == "analyst")
    assert ("Forecasts in chat" in analyst["features"]) is chat
    assert (analyst["chat_questions_per_day"] is None) is (not chat)
    assert (analyst["forecasts"] is None) is (not chat)


def test_the_static_plans_file_is_generated_with_chat_off():
    import json
    from pathlib import Path

    static = json.loads((Path(__file__).resolve().parents[2] / "site" / "plans.json").read_text())
    for p in static["data"]:
        assert p["chat_questions_per_day"] is None and p["forecasts"] is None, p["name"]
        assert not any("chat" in f.lower() for f in p["features"]), p["name"]


def test_the_launch_signup_end_is_served_and_null_before_launch(client, monkeypatch):
    from app.core import plans
    from app.services import public as public_svc

    _reset()
    body = client.get("/v1/public/plans").json()
    assert body["launch_starts"] is None and body["launch_signup_ends"] is None
    monkeypatch.setattr(plans, "LAUNCH_STARTS", "2027-01-31")
    monkeypatch.setattr(public_svc, "LAUNCH_STARTS", "2027-01-31")
    _reset()
    body = client.get("/v1/public/plans").json()
    assert (body["launch_starts"], body["launch_signup_ends"]) == ("2027-01-31", "2027-04-30")
