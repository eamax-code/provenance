"""AV-1: a ticker, ISIN or LEI works wherever a company CIK is taken, resolved before routing
and before the demo-scope check; an ambiguous ticker is 409 with candidates, an unknown one 404
with suggestions, and nothing is picked silently."""

from __future__ import annotations

import re
from datetime import UTC, date, datetime

import pytest

from app.db.models import (
    Company,
    CompanyAlias,
    CompanyLei,
    IssuerCusip,
    ListedInstrument,
    Market,
)
from app.services.identifiers import Unresolved, resolve

DEMO = {"X-API-Key": "demo"}
APPLE, BRK, GOOG, META, SAP = "0000320193", "0001067983", "0001652044", "0001326801", "0001000184"


@pytest.fixture
def ids(db):
    now = datetime.now(UTC)
    rows = ((APPLE, "Apple Inc.", "AAPL", '["AAPL"]'),
            (BRK, "BERKSHIRE HATHAWAY INC", "BRK-B", '["BRK-B", "BRK-A"]'),
            (GOOG, "Alphabet Inc.", "GOOGL", '["GOOGL", "GOOG"]'),
            (META, "Meta Platforms, Inc.", "META", '["META"]'),
            (SAP, "SAP SE", "SAP", '["SAP"]'),
            ("0002999801", "TWIN ONE CORP", "TWIN", '["TWIN"]'),
            ("0002999802", "TWIN TWO CORP", "TWIN", '["TWIN"]'))  # fmt: skip
    for cik, name, ticker, tickers in rows:
        if not db.query(Company).filter_by(cik=cik).first():
            db.add(Company(cik=cik, legal_name=name, ticker=ticker, tickers=tickers,
                           source_url="https://www.sec.gov/", first_detected_at=now,
                           last_processed_at=now, quality_status="ok"))  # fmt: skip
    db.add(CompanyAlias(cik=META, alias="FB", kind="former_ticker", valid_to=date(2022, 6, 8)))
    db.add(CompanyLei(cik=APPLE, lei="HWUPKR0MPOU8FGXBT394", match_method="sec",
                      confidence="high", evidence="test"))  # fmt: skip
    db.add(CompanyLei(cik=SAP, lei="529900D6BF99LW9R2E68", match_method="sec",
                      confidence="high", evidence="test"))  # fmt: skip
    db.add(IssuerCusip(cusip="037833100", cik=APPLE, class_title="COM", method="test"))
    if not db.query(Market).filter_by(mic="XETR").first():
        db.add(Market(mic="XETR", name="Xetra", country="DE", region="europe", source="test",
                      source_url="https://example.test/"))  # fmt: skip
        db.flush()
    db.add(ListedInstrument(isin="DE0007164600", listing_key="DE0007164600", mic="XETR",
                            issuer_name="SAP SE", issuer_lei="529900D6BF99LW9R2E68",
                            status="listed", source="test", source_url="https://example.test/",
                            source_record_hash="0" * 64, first_detected_at=now, last_seen_at=now,
                            processed_at=now))  # fmt: skip
    db.commit()


@pytest.mark.parametrize("text,cik,how", [
    ("320193", APPLE, "cik"), ("0000320193", APPLE, "cik"), ("CIK320193", APPLE, "cik"),
    ("AAPL", APPLE, "ticker"), ("aapl", APPLE, "ticker"),
    ("BRK.B", BRK, "ticker"), ("BRK-B", BRK, "ticker"), ("brk/a", BRK, "ticker"),
    ("GOOG", GOOG, "ticker"), ("GOOGL", GOOG, "ticker"),
    ("FB", META, "former_ticker"),
    ("HWUPKR0MPOU8FGXBT394", APPLE, "lei"), ("529900D6BF99LW9R2E68", SAP, "lei"),
    ("DE0007164600", SAP, "isin"), ("US0378331005", APPLE, "isin"),
])  # fmt: skip
def test_each_identifier_resolves_to_its_company(db, ids, text, cik, how):
    r = resolve(db, text)
    assert (r.cik, r.matched_by) == (cik, how), text
    # an ISIN that embeds a US or Canadian security identifier is never echoed back
    assert r.input == (None if text.startswith("US") else text)


def test_ambiguous_former_unknown(db, ids):
    with pytest.raises(Unresolved) as both:
        resolve(db, "TWIN")
    assert {c["cik"] for c in both.value.candidates} == {"0002999801", "0002999802"}
    assert resolve(db, "FB", as_of=date(2021, 6, 1)).cik == META
    with pytest.raises(Unresolved):
        resolve(db, "FB", as_of=date(2023, 1, 1))  # FB meant nothing here after June 2022
    with pytest.raises(Unresolved) as none:
        resolve(db, "ZZZZ")
    assert none.value.candidates == []
    with pytest.raises(Unresolved):
        resolve(db, "HWUPKR0MPOU8FGXBT395")  # a bad LEI check digit is no LEI (nor a ticker)


def test_the_api_takes_a_ticker_before_the_demo_scope_check(client, auth, settings, ids,
                                                            ingested_aapl):  # fmt: skip
    settings.public_showcase_ciks = "320193"
    r = client.get("/v1/companies/AAPL", headers=DEMO)  # was 403 demo_scope
    assert r.status_code == 200 and r.headers["X-Resolved-CIK"] == APPLE
    assert r.json()["cik"] == APPLE and r.json()["resolved"] == {
        "input": "AAPL",
        "cik": APPLE,
        "name": "Apple Inc.",
        "matched_by": "ticker",
    }
    r = client.get("/v1/companies/ZZZZ", headers=DEMO)
    err = r.json()["error"]
    assert r.status_code == 404 and err["code"] == "company_not_found" and "suggestions" in err
    r = client.get("/v1/companies/TWIN", headers=DEMO)
    err = r.json()["error"]
    assert r.status_code == 409 and err["code"] == "ambiguous_company"
    assert {(c["cik"], c["ticker"], c["active"]) for c in err["candidates"]} == {
        ("0002999801", "TWIN", True), ("0002999802", "TWIN", True)}  # fmt: skip
    assert set(err["candidates"][0]) >= {"cik", "name", "ticker", "exchange", "active"}
    assert client.get("/v1/companies/ab!c", headers=auth).status_code == 422  # not an identifier


def test_query_ciks_take_tickers(client, auth, ids):
    a = client.get("/v1/events", params={"cik": "AAPL"}, headers=auth)
    b = client.get("/v1/events", params={"cik": "320193"}, headers=auth)
    assert a.status_code == b.status_code == 200 and a.json()["data"] == b.json()["data"]
    r = client.get("/v1/events", params={"cik": "TWIN"}, headers=auth)
    assert r.status_code == 409


def test_every_company_route_takes_a_ticker(client, auth, ids, ingested_aapl):
    """Walks the app: each GET route with a company {cik} answers for "AAPL" as for the CIK
    (the resolution happened: X-Resolved-CIK), and no literal route sits where a company goes
    without being excluded from resolution."""
    from app.api.identifier_middleware import _NOT_COMPANY, _PATH

    def walk(routes):
        for r in routes:
            sub = getattr(r, "original_router", None) or getattr(r, "app", None)
            if hasattr(r, "methods") and getattr(r, "path", ""):
                yield r.path, r.methods
            elif sub is not None and hasattr(sub, "routes") and not hasattr(r, "methods"):
                yield from walk(sub.routes)

    company, literals = [], set()
    for path, methods in walk(client.app.routes):
        # every API route taking a company CIK (a manager's CIK and the site's pages are not
        # company identifiers), found without the middleware's own pattern
        if "{cik}" in path and path.startswith("/v1/") and not path.startswith("/v1/managers"):
            if "GET" in methods:
                company.append(path)
        m = _PATH.match(path)
        if m and "{" not in m.group(2):
            literals.add(m.group(2))
    assert literals <= _NOT_COMPANY, literals - _NOT_COMPANY
    assert len(company) >= 25
    for path in company:
        url = re.sub(r"\{statement\}", "income", path).replace("{cik}", "AAPL")
        r = client.get(url, headers=auth)
        assert r.headers.get("X-Resolved-CIK") == APPLE, (path, r.status_code)
        assert r.status_code != 404 or r.json()["error"]["code"] != "company_not_found", path


def test_openapi_says_a_cik_parameter_takes_any_identifier(client):
    spec = client.get("/openapi.json").json()
    params = [p for path, ops in spec["paths"].items() if not path.startswith("/v1/managers")
              for op in ops.values() for p in op.get("parameters", [])
              if p["name"] == "cik"]  # fmt: skip
    assert params and all("ticker" in p["description"] for p in params)
