"""AV-3: format=csv (or Accept: text/csv) on any API table: the same rows as the JSON, citation
columns kept, statements one row per cell, the demo cap held, never a CUSIP or detection time,
and 422 where there is no table (never JSON in place of the CSV asked for)."""

from __future__ import annotations

import csv
import io

from app.api import csv_format
from tests.integration.test_strict_parameters import _routes, _url

DEMO = {"X-API-Key": "demo"}


def _rows(text: str) -> list[dict]:
    return list(csv.DictReader(io.StringIO(text)))


def test_every_table_comes_as_csv_with_the_same_rows(client, auth, ingested_aapl, items_aapl):
    checked = 0
    for route in _routes(client.app):
        url = _url(route.path)
        j = client.get(url, headers=auth)
        if j.status_code != 200 or not j.headers["content-type"].startswith("application/json"):
            continue
        body = j.json()
        want = csv_format.table(body) if isinstance(body, dict) else None
        c = client.get(url, params={"format": "csv"}, headers=auth)
        if c.status_code == 429:  # a route with its own tight per-minute limit
            continue
        if want is None:
            assert c.status_code == 422 and c.json()["error"]["code"] == "csv_not_available", url
            continue
        assert c.status_code == 200 and c.headers["content-type"].startswith("text/csv"), url
        assert c.headers["content-disposition"].startswith("attachment; filename="), url
        rows = _rows(c.text)
        assert len(rows) == len(want), url
        head = c.text.split("\r\n", 1)[0].split(",")
        assert not {h.rsplit("__", 1)[-1] for h in head} & csv_format.NEVER_SERVED, url
        for r in rows:
            for k, v in r.items():
                if k.endswith("source_url") and v:
                    assert v.startswith("https://www.sec.gov/"), (url, k, v)
        checked += want != []
    assert checked >= 6  # tables with rows in the fixtures (8 when written)


def test_a_statement_is_one_row_per_cell(client, auth, ingested_aapl):
    j = client.get("/v1/companies/320193/statements/income", headers=auth).json()
    cells = sum(1 for r in j["rows"] for c in r["cells"] if c is not None)
    c = client.get("/v1/companies/320193/statements/income", params={"format": "csv"},
                   headers=auth)  # fmt: skip
    rows = _rows(c.text)
    assert len(rows) == cells and cells > 0
    assert {"metric", "label", "period_label", "value", "accession_number", "source_url"} <= set(
        rows[0])  # fmt: skip
    filed = [r for r in rows if r["derived"] != "true"]  # a derived cell cites its inputs
    assert filed and all(r["source_url"].startswith("https://www.sec.gov/Archives/") for r in filed)


def test_demo_cap_accept_header_bad_format_and_exports(client, auth, ingested_aapl, settings):
    settings.public_showcase_ciks = "320193"
    c = client.get("/v1/companies/320193/filings", params={"limit": 50, "format": "csv"},
                   headers=DEMO)  # fmt: skip
    assert c.status_code == 200 and 0 < len(_rows(c.text)) <= settings.demo_max_limit
    a = client.get("/v1/companies/320193/filings", headers={**auth, "Accept": "text/csv"})
    assert a.headers["content-type"].startswith("text/csv")
    x = client.get("/v1/companies/320193/filings", params={"format": "xml"}, headers=auth)
    assert x.status_code == 422 and x.json()["error"] == {
        **x.json()["error"], "code": "invalid_parameter", "param": "format"}  # fmt: skip
    e = client.get("/v1/exports/facts", params={"metric": "revenue", "ciks": "320193",
                                                "format": "csv"}, headers=auth)  # fmt: skip
    assert e.status_code == 200 and e.headers["content-type"].startswith("text/csv")


def test_never_served_columns_are_dropped_and_nesting_flattens():
    rows = csv_format.table({"data": [{
        "cik": "0000320193", "cusip": "037833100", "first_detected_at": "x",
        "filing": {"source_url": "https://www.sec.gov/Archives/x", "fetched_at": "y"},
        "tags": ["a", "b"], "flag": True}]})  # fmt: skip
    assert rows == [{"cik": "0000320193", "filing__source_url": "https://www.sec.gov/Archives/x",
                     "tags": "a; b", "flag": True}]  # fmt: skip
    assert csv_format.render(rows).decode().splitlines()[1].endswith(",a; b,true")
