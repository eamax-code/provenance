from __future__ import annotations

import json
import os
from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

FIXTURES = Path(__file__).parent / "fixtures"

TEST_ENV = {
    "APP_ENV": "test",
    # T-01: no background statistics refresher, even in a test that sets app_env to production;
    # a refresh landing on a dropped test database logged "stats refresh failed"
    "STATS_REFRESH_SECONDS": "0",
    "SEC_USER_AGENT": "Provenance-tests/0.1 contact=tests@provenance.test",
    "API_KEY_PEPPER": "test-pepper-0123456789abcdef",
    "WEBHOOK_SIGNING_SECRET": "test-webhook-master-0123456789abcdef",
    "ADMIN_TOKEN": "test-admin-token-0123456789",
    "SEC_MIN_REQUEST_INTERVAL_SECONDS": "0",
    "SEC_MAX_REQUESTS_PER_SECOND": "0",
    "SEC_MAX_RETRIES": "2",
    "LOG_JSON": "false",
    "LOG_LEVEL": "WARNING",
    "WEBHOOK_RETRY_BASE_SECONDS": "1",
    "WEBHOOK_MAX_ATTEMPTS": "3",
    "FRESHNESS_STALE_AFTER_SECONDS": "86400",
    "NEWS_ENABLED": "false",  # no live news requests; forecast tests use a fake provider
}


def pytest_addoption(parser):
    parser.addoption(
        "--clock",
        default=None,
        help="Run the suite with the clock moved to this date (e.g. 2030-06-01), to catch "
        "tests that only pass in the month they were written.",
    )


_clock = None


def pytest_configure(config):
    global _clock
    when = config.getoption("--clock")
    if when:
        import time_machine

        _clock = time_machine.travel(when, tick=True)
        _clock.start()


def pytest_unconfigure(config):
    if _clock is not None:
        _clock.stop()


@pytest.fixture(scope="session", autouse=True)
def _env():
    for k, v in TEST_ENV.items():
        os.environ[k] = v
    yield


@pytest.fixture(scope="session", autouse=True)
def _one_suite_per_postgres_test_db():
    """The suite drops and recreates every table, so two runs against one PostgreSQL test
    database would destroy each other's data: the second run waits for the first (a session-wide
    advisory lock). SQLite runs use a database per test and need nothing."""
    url = os.environ.get("TEST_DATABASE_URL", "")
    if not url.startswith("postgresql"):
        yield
        return
    from sqlalchemy import create_engine, text

    eng = create_engine(url)
    conn = eng.connect()
    if not conn.execute(text("SELECT pg_try_advisory_lock(7310421)")).scalar():
        print("\nanother test run holds the PostgreSQL test database; waiting for it", flush=True)
        conn.execute(text("SELECT pg_advisory_lock(7310421)"))
    try:
        yield
    finally:
        conn.execute(text("SELECT pg_advisory_unlock(7310421)"))
        conn.close()
        eng.dispose()


@pytest.fixture(autouse=True)
def _fresh_process_caches():
    """Each test has its own database, so the in-process caches (the stats snapshot, public
    responses) must not carry counts from the test before."""
    from app.services import (
        filing_search,
        fund_managers,
        market_calendar,
        marts,
        public,
        response_cache,
        stats,
        thirteenf,
    )

    response_cache.reset_all()
    marts.reset_newest_cache()  # F-042a: kept per database for 60 s
    stats.reset_cache()
    public.reset_cache()
    thirteenf.clear_cache()
    filing_search.reset_section_map()
    fund_managers.reset_cache()
    market_calendar.reset_cache()  # its inputs are kept per day (11 Dec)
    yield
    response_cache.reset_all()
    marts.reset_newest_cache()  # F-042a: kept per database for 60 s
    stats.reset_cache()
    public.reset_cache()
    thirteenf.clear_cache()
    filing_search.reset_section_map()
    fund_managers.reset_cache()
    market_calendar.reset_cache()  # its inputs are kept per day (11 Dec)


@pytest.fixture
def settings(tmp_path, monkeypatch):
    from app.core.config import Settings

    # production's SEC state directory must be a mounted volume (P1): the test's own directory
    # stands in for it, for this test only
    real_ismount = os.path.ismount
    monkeypatch.setattr(
        os.path, "ismount", lambda p: Path(p).resolve() == tmp_path.resolve() or real_ismount(p)
    )

    # Set TEST_DATABASE_URL=postgresql+psycopg://... to run the suite against PostgreSQL.
    database_url = os.environ.get("TEST_DATABASE_URL") or f"sqlite:///{tmp_path / 'test.sqlite3'}"
    if not database_url.startswith("sqlite") and "test" not in database_url.rsplit("/", 1)[-1]:
        raise RuntimeError(
            "The suite drops and recreates every table; TEST_DATABASE_URL must point at a "
            "database whose name contains 'test'."
        )
    return Settings(
        database_url=database_url,
        # every lock, cache and rate file under the test's own directory: two suites running in
        # one checkout at once never share state
        sec_cache_dir=str(tmp_path / "sec_cache"),
        news_cache_dir=str(tmp_path / "news_cache"),
        markets_cache_dir=str(tmp_path / "markets_cache"),
        sec_bulk_dir=str(tmp_path / "sec_bulk"),
        sec_rate_file=str(tmp_path / "sec-rate"),
        sec_state_dir=str(tmp_path),
        poll_lock_file=str(tmp_path / "poll.lock"),
        markets_lock_file=str(tmp_path / "markets.lock"),
        tracker_lock_file=str(tmp_path / "tracker.lock"),
        **{k.lower(): v for k, v in TEST_ENV.items()},
    )


@pytest.fixture
def engine(settings):
    from sqlalchemy import text

    from app.api.routes_screen import reset_periods_cache
    from app.db.models import Base
    from app.db.session import make_engine, set_engine

    def drop_unmapped():
        # tables outside the models that a test creates (the schema guard's alembic_version):
        # drop_all never sees them, and a PostgreSQL test database outlives the test (11 Dec)
        with eng.begin() as c:
            c.execute(text("DROP TABLE IF EXISTS alembic_version"))

    reset_periods_cache()
    eng = make_engine(settings.database_url)
    Base.metadata.drop_all(eng)
    drop_unmapped()
    Base.metadata.create_all(eng)
    set_engine(eng)
    yield eng
    Base.metadata.drop_all(eng)
    drop_unmapped()
    eng.dispose()


@pytest.fixture
def db(engine) -> Session:
    from app.db.session import session_factory

    session = session_factory()()
    yield session
    session.close()


def load_fixture(name: str) -> dict:
    return json.loads((FIXTURES / name).read_text("utf-8"))


@pytest.fixture
def submissions_aapl():
    return load_fixture("submissions_0000320193.json")


@pytest.fixture
def facts_aapl():
    return load_fixture("companyfacts_0000320193.json")


@pytest.fixture
def submissions_msft():
    return load_fixture("submissions_0000789019.json")


@pytest.fixture
def facts_msft():
    return load_fixture("companyfacts_0000789019.json")


@pytest.fixture
def tickers_payload():
    return load_fixture("company_tickers_exchange.json")


class FakeSEC:
    """httpx MockTransport serving fixture payloads for SEC URLs with ETag support."""

    def __init__(self):
        self.routes: dict[str, tuple[int, dict | str | None]] = {}
        self.calls: list[str] = []
        self.fail_statuses: list[int] = []

    def add(self, url: str, payload: dict | str | None, status: int = 200):
        self.routes[url] = (status, payload)

    def handler(self, request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        self.calls.append(url)
        if self.fail_statuses:
            status = self.fail_statuses.pop(0)
            return httpx.Response(status, headers={"Retry-After": "0"})
        if url not in self.routes:
            return httpx.Response(404)
        status, payload = self.routes[url]
        if status != 200:  # a text payload is the error's body (SEC's 403 pages)
            body = payload.encode() if isinstance(payload, str) else b""
            return httpx.Response(status, content=body)
        text = isinstance(payload, str)  # an EDGAR document rather than JSON
        body = payload.encode() if text else json.dumps(payload).encode()
        etag = '"' + str(hash(body)) + '"'
        if request.headers.get("If-None-Match") == etag:
            return httpx.Response(304)
        return httpx.Response(
            200,
            content=body,
            headers={
                "ETag": etag,
                "Last-Modified": "Fri, 01 Nov 2024 06:05:00 GMT",
                "Content-Type": "text/html" if text else "application/json",
            },
        )

    def client(self) -> httpx.Client:
        return httpx.Client(transport=httpx.MockTransport(self.handler))


@pytest.fixture
def fake_sec(submissions_aapl, facts_aapl, submissions_msft, facts_msft, tickers_payload):
    f = FakeSEC()
    f.add("https://data.sec.gov/submissions/CIK0000320193.json", submissions_aapl)
    f.add("https://data.sec.gov/api/xbrl/companyfacts/CIK0000320193.json", facts_aapl)
    f.add("https://data.sec.gov/submissions/CIK0000789019.json", submissions_msft)
    f.add("https://data.sec.gov/api/xbrl/companyfacts/CIK0000789019.json", facts_msft)
    f.add("https://www.sec.gov/files/company_tickers_exchange.json", tickers_payload)
    return f


@pytest.fixture
def sec_client(settings, fake_sec):
    from app.services.sec_client import SecClient

    return SecClient(settings, http=fake_sec.client(), sleep=lambda s: None)


@pytest.fixture
def app(settings, engine, sec_client):
    from app.api.dependencies import rate_limiter
    from app.api.routes_account import email_limiter, ip_limiter
    from app.api.routes_chat import chat_day_limiter, chat_limiter
    from app.main import create_app

    rate_limiter.reset()
    chat_limiter.reset()
    chat_day_limiter.reset()
    ip_limiter.reset()
    email_limiter.reset()
    from app.api.dependencies import (
        admin_fail_limiter,
        demo_all_limiter,
        demo_day_limiter,
        demo_minute_limiter,
    )

    admin_fail_limiter.reset()
    from app.api.routes_public import reset_public_cache

    reset_public_cache()  # P1-11: keyless answers cached for 90 s, never across tests
    from app.services import showcase_cache

    for demo_limiter in (demo_all_limiter, demo_minute_limiter, demo_day_limiter):
        demo_limiter.reset()  # counters persist in memory across tests on SQLite
    showcase_cache.clear()
    from app.services import activists

    activists._CACHE.clear()  # keyed by row stamps, which repeat across fresh test databases
    application = create_app(settings)
    application.state.sec_client_factory = lambda: sec_client
    return application


@pytest.fixture
def client(app):
    with TestClient(app) as c:
        yield c


@pytest.fixture
def api_key(db, settings):
    from app.services.api_keys import create_key_record

    key, raw = create_key_record(db, settings, "dev@example.com", "free", "test", actor="test")
    db.commit()
    return raw


@pytest.fixture
def auth(api_key):
    return {"X-API-Key": api_key}


@pytest.fixture
def ingested_aapl(db, sec_client):
    from app.services.ingestion import ingest_company

    return ingest_company(db, sec_client, "320193")


# FY2023 revenue as first filed (10-K 2023-11-03) and as restated in the FY2024 10-K (2024-11-01).
REVENUE_ORIGINAL = 383_285_000_000
REVENUE_RESTATED = 383_000_000_000
REVENUE_TAG = "RevenueFromContractWithCustomerExcludingAssessedTax"


@pytest.fixture
def restated_aapl(db, sec_client, fake_sec, facts_aapl):
    """AAPL ingested with FY2023 revenue restated in the FY2024 10-K."""
    import copy

    from app.services.ingestion import ingest_company

    payload = copy.deepcopy(facts_aapl)
    for tag in (REVENUE_TAG, "Revenues"):  # both revenue tags, or the mapping turns ambiguous
        for obs in payload["facts"]["us-gaap"][tag]["units"]["USD"]:
            if obs["end"] == "2023-09-30" and obs["accn"] == "0000320193-24-000123":
                obs["val"] = REVENUE_RESTATED
    fake_sec.add("https://data.sec.gov/api/xbrl/companyfacts/CIK0000320193.json", payload)
    return ingest_company(db, sec_client, "320193")


@pytest.fixture
def add_listings(db):
    """Ingest new listings (one listing event each) for symbols on a venue, today."""
    from datetime import date

    from app.services.markets import ingest as markets_ingest
    from app.services.markets.records import ListingRecord

    def _add(symbols, mic="XPAR"):
        markets_ingest.ensure_market(
            db,
            mic,
            "Venue " + mic,
            "FR",
            "europe",
            "esma_firds",
            "https://registers.esma.europa.eu/",
        )
        db.commit()
        records = [
            ListingRecord(
                isin=None,
                symbol=s,
                mic=mic,
                issuer_name=f"{s} SA",
                source="esma_firds",
                source_url="https://registers.esma.europa.eu/x",
                first_trade_date=date.today(),
            )
            for s in symbols
        ]
        markets_ingest.ingest_records(db, records, "esma_firds")

    return _add


@pytest.fixture
def items_aapl(db, sec_client, fake_sec, submissions_aapl):
    """AAPL with 8-K item codes, including an officer change (item 5.02)."""
    recent = {k: list(v) for k, v in submissions_aapl["filings"]["recent"].items()}
    recent["items"] = ["" for _ in recent["accessionNumber"]]
    for i, form in enumerate(recent["form"]):
        if form == "8-K":
            recent["items"][i] = "5.02,9.01"
            break
    fake_sec.add(
        "https://data.sec.gov/submissions/CIK0000320193.json",
        {**submissions_aapl, "filings": {"recent": recent}},
    )
    from app.services.ingestion import ingest_company

    return ingest_company(db, sec_client, "320193")


@pytest.fixture
def site_companies(db):
    """Apple and Microsoft as stored companies, for page tests that open /companies/{cik}: a CIK
    no company has is a 404 page (UXA-1)."""
    from datetime import UTC, datetime

    from app.db.models import Company

    now = datetime.now(UTC)
    for cik, name, ticker in (("0000320193", "Apple Inc.", "AAPL"),
                              ("0000789019", "MICROSOFT CORP", "MSFT")):  # fmt: skip
        if not db.query(Company).filter_by(cik=cik).first():
            db.add(Company(cik=cik, legal_name=name, ticker=ticker,
                           source_url="https://www.sec.gov/", first_detected_at=now,
                           last_processed_at=now, quality_status="ok"))  # fmt: skip
    db.commit()
