"""AV-8: /v1/companies/{cik}/overview?view=compact (Key statistics): flat filed values plus one
cited row per field, fields= to choose, a stale figure marked with its year, no market figure."""

from __future__ import annotations

import csv
import io
from datetime import date
from types import SimpleNamespace

URL = "/v1/companies/320193/overview"


def test_compact_values_rows_and_no_market_figures(client, auth, ingested_aapl):
    r = client.get(URL, params={"view": "compact"}, headers=auth)
    assert r.status_code == 200, r.text
    b = r.json()
    assert b["view"] == "compact" and b["cik"] == "0000320193" and b["rows"]
    for row in b["rows"]:
        assert b[row["field"]] == row["value"]  # the flat value is the row's
        assert row["basis"] in ("FY", "TTM", "cover") and row["period_label"]
        if row.get("source_url"):
            assert row["source_url"].startswith("https://www.sec.gov/Archives/")
    assert b["revenue"] == 391035000000 and b["latest_fiscal_year"]["label"]
    for market in ("price", "market_cap", "pe_ratio", "dividend_yield"):
        assert market not in b and market in b["not_provided"]
    margin = next(x for x in b["rows"] if x["field"] == "operating_margin")
    assert margin["derived"] is True and margin["formula"] == "Operating income / Revenue"
    rev = next(x for x in b["rows"] if x["field"] == "revenue")
    assert rev["yoy_pct"] == round((391035000000 - 383285000000) / 383285000000 * 100, 1)


def test_fields_choose_and_unknown_fields_are_refused(client, auth, ingested_aapl):
    b = client.get(URL, params={"view": "compact", "fields": "revenue,net_margin"},
                   headers=auth).json()  # fmt: skip
    assert [x["field"] for x in b["rows"]] == ["revenue", "net_margin"]
    assert "net_income" not in b
    r = client.get(URL, params={"view": "compact", "fields": "revenu"}, headers=auth)
    err = r.json()["error"]
    assert r.status_code == 422 and err["param"] == "fields" and "did you mean revenue" in (
        err["message"])  # fmt: skip
    r = client.get(URL, params={"fields": "revenue"}, headers=auth)  # fields needs compact
    assert r.status_code == 422 and r.json()["error"]["param"] == "fields"


def test_compact_as_csv_has_a_source_per_row(client, auth, ingested_aapl):
    r = client.get(URL, params={"view": "compact", "format": "csv"}, headers=auth)
    rows = list(csv.DictReader(io.StringIO(r.text)))
    assert r.status_code == 200 and rows and "source_url" in rows[0]
    assert {x["field"] for x in rows} >= {"revenue", "net_income", "operating_margin"}


def test_a_figure_from_an_older_year_is_stale(monkeypatch):
    """Berkshire: operating income last reported for FY2012 sits beside FY2025 revenue; it is
    given with its own year and marked stale, never as the current year's."""
    from app.services import key_stats, statements

    def fact(value, end):
        return SimpleNamespace(value=value, cik="0001067983", form_type="10-K", period_end=end,
                               filed_date=date(end.year + 1, 3, 1), metric="x",
                               accession_number=f"0000950170-{end.year % 100:02d}-000001",
                               source_url="https://www.sec.gov/Archives/x")  # fmt: skip

    ends = {"FY2012": date(2012, 12, 31), "FY2024": date(2024, 12, 31),
            "FY2025": date(2025, 12, 31)}  # fmt: skip
    cells = {"revenue": {"FY2024": fact(371433e6, ends["FY2024"]),
                         "FY2025": fact(371444e6, ends["FY2025"])},
             "operating_income": {"FY2012": fact(20079e6, ends["FY2012"])}}  # fmt: skip
    units = {"revenue": "USD", "operating_income": "USD"}
    monkeypatch.setattr(statements, "annual_cells", lambda db, c, as_of=None: (cells, units, ends))
    company = SimpleNamespace(cik="0001067983", ticker="BRK-B", legal_name="BERKSHIRE",
                              registrant_name=None, fiscal_year_end="1231")  # fmt: skip
    b = key_stats.build(None, company, fields=["revenue", "operating_income", "operating_margin"])
    rows = {x["field"]: x for x in b["rows"]}
    assert rows["revenue"]["stale"] is False and rows["revenue"]["period_label"] == "FY2025"
    assert rows["operating_income"]["stale"] is True
    assert rows["operating_income"]["period_label"] == "FY2012"
    assert "operating_margin" not in rows  # no fiscal year has both inputs
