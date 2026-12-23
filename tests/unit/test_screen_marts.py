"""F-042: ratio screens without as_of read mart_financials, and give what the point-in-time path
(every stored observation) and /facts give."""

from __future__ import annotations

import hashlib
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal

from sqlalchemy import delete

from app.db.models import Company, FinancialFact
from app.services import marts

CIK = "0000999001"
TAGS = {"net_income": "NetIncomeLoss", "stockholders_equity": "StockholdersEquity",
        "shares_outstanding": "EntityCommonStockSharesOutstanding",
        "revenue": "Revenues"}  # fmt: skip


def _store(db, rows):
    now = datetime.now(UTC)
    db.add(Company(cik=CIK, legal_name="Screen Test Co", fiscal_year_end="1231",
                   first_detected_at=now, source_url="https://www.sec.gov/"))  # fmt: skip
    for metric, value, end, accession, filed in rows:
        duration = metric in ("net_income", "revenue")
        unit = "shares" if metric == "shares_outstanding" else "USD"
        key = hashlib.sha256(f"{accession}{metric}{end}".encode()).hexdigest()
        db.add(FinancialFact(
            cik=CIK, metric=metric, value=Decimal(value), unit=unit,
            currency=None if unit == "shares" else "USD", period_end=end,
            period_start=end - timedelta(days=364) if duration else None,
            period_type="duration" if duration else "instant", period_class="annual",
            fiscal_year=filed.year - 1, fiscal_period="FY", form_type="10-K", filed_date=filed,
            accession_number=accession, source_tag=TAGS[metric],
            source_url=f"https://www.sec.gov/Archives/edgar/data/999001/{accession}-index.htm",
            mapping_version="1.6.1", quality_status="ok", derived=False, observation_key=key,
            first_detected_at=now, processed_at=now,
        ))  # fmt: skip
    db.commit()


def _screen(client, auth, metric, year, **extra):
    params = {"metric": metric, "year": year, "include_inactive": "true", **extra}
    q = "&".join(f"{k}={v}" for k, v in params.items())
    return {r["cik"]: r for r in client.get(f"/v1/facts/screen?{q}", headers=auth).json()["data"]}


def _facts(client, auth, metric):
    body = client.get(f"/v1/companies/{CIK}/facts?metric={metric}&period=annual", headers=auth)
    return {x["period_end"]: x for x in body.json()["data"]}


Y23, Y24 = date(2023, 12, 31), date(2024, 12, 31)
F24, F25 = "0000999001-24-000001", "0000999001-25-000001"
ROWS = [
    ("net_income", "120", Y23, F24, date(2024, 2, 20)),
    ("stockholders_equity", "1000", Y23, F24, date(2024, 2, 20)),
    ("shares_outstanding", "50", date(2024, 2, 10), F24, date(2024, 2, 20)),
    ("net_income", "150", Y24, F25, date(2025, 2, 20)),
    ("stockholders_equity", "1200", Y24, F25, date(2025, 2, 20)),
    ("revenue", "3000", Y24, F25, date(2025, 2, 20)),
    ("shares_outstanding", "60", date(2025, 2, 10), F25, date(2025, 2, 20)),
]


def test_ratio_screens_from_the_marts_match_the_observations_and_facts(db, client, auth):
    _store(db, ROWS)
    later = {"as_of": "2026-12-01"}
    then = {m: _screen(client, auth, m, 2024, **later)[CIK]["value"]
            for m in ("return_on_equity", "net_margin", "book_value_per_share")}  # fmt: skip
    marts.build_financial_marts(db, [CIK])
    # the marts answer alone: with the observations gone, only the mart path can find them
    db.execute(delete(FinancialFact).where(FinancialFact.cik == CIK))
    db.commit()
    now = {m: _screen(client, auth, m, 2024)[CIK] for m in then}
    assert {m: float(r["value"]) for m, r in now.items()} == {m: float(v) for m, v in then.items()}
    assert float(now["return_on_equity"]["value"]) == 12.5  # 150 / 1,200, the 2024 period
    assert float(now["net_margin"]["value"]) == 5.0
    assert float(now["book_value_per_share"]["value"]) == 20.0  # 1,200 / 60, the same filing
    inputs = now["book_value_per_share"]["derivation"]["inputs"]
    assert [x["accession_number"] for x in inputs] == [F25, F25]
    assert now["return_on_equity"]["period_end"] == "2024-12-31"


def test_ratio_screens_from_the_marts_match_facts(db, client, auth):
    _store(db, ROWS)
    marts.build_financial_marts(db, [CIK])
    roe = _facts(client, auth, "return_on_equity")["2024-12-31"]
    assert float(_screen(client, auth, "return_on_equity", 2024)[CIK]["value"]) == float(
        roe["value"]
    )


def test_a_company_without_the_denominator_in_its_latest_period_is_left_out(db, client, auth):
    _store(db, [r for r in ROWS if not (r[0] == "stockholders_equity" and r[2] == Y24)])
    marts.build_financial_marts(db, [CIK])
    assert CIK not in _screen(client, auth, "return_on_equity", 2024)
    assert CIK not in _screen(client, auth, "return_on_equity", 2024, as_of="2026-12-01")
