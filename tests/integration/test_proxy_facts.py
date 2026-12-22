"""F-011 (QA, 22 Dec): a proxy statement's figure (a DEF 14A's pay-versus-performance net income)
never feeds statements, marts or screens, and an "ok" figure is preferred over a "partial" one.
Cheniere's FY2023 net income showed the DEF 14A's 12.059B (partial) over the 10-K's 9.881B (ok)."""

from __future__ import annotations

from datetime import UTC, date, datetime
from decimal import Decimal

from app.db.models import Company, MartCompanyPeriod
from app.services.fact_normalizer import NormalizedFact
from app.services.ingestion import upsert_facts

CIK = "0000000905"
Y23 = (date(2023, 1, 1), date(2023, 12, 31))


def _nf(value, form, filed, acc, status):
    return NormalizedFact(metric="net_income", value=Decimal(str(value)), unit="USD",
                          currency="USD",
                          period_start=Y23[0], period_end=Y23[1], period_type="duration",
                          period_class="annual", fiscal_year=2023, fiscal_period="FY",
                          form_type=form, filed_date=filed, accession_number=acc,
                          source_tag="NetIncomeLoss", source_taxonomy="us-gaap",
                          source_url=f"https://www.sec.gov/Archives/edgar/data/905/{acc}",
                          mapping_version="1.6.1", quality_status=status)  # fmt: skip


def _setup(db):
    now = datetime.now(UTC)
    db.add(Company(cik=CIK, legal_name="LNG EXAMPLE INC", ticker="LNGX", fiscal_year_end="1231",
                   entity_type="operating", source_url="https://www.sec.gov/",
                   first_detected_at=now, last_processed_at=now, quality_status="ok"))  # fmt: skip
    db.flush()
    upsert_facts(db, CIK, [
        _nf(9_881_000_000, "10-K", date(2024, 2, 22), "0000000905-24-000001", "ok"),
        _nf(12_059_000_000, "DEF 14A", date(2026, 4, 7), "0000000905-26-000044", "partial"),
    ], now)  # fmt: skip
    db.commit()


def test_statements_show_the_10k_figure_not_the_proxy_repeat(client, auth, db):
    _setup(db)
    r = client.get(f"/v1/companies/{CIK}/statements/income", headers=auth)
    assert r.status_code == 200, r.text
    ni = next(row for row in r.json()["rows"] if row["metric"] == "net_income")
    cell = [c for c in ni["cells"] if c][-1]
    assert cell["value"] == 9_881_000_000 and cell["form_type"] == "10-K"


def test_marts_take_the_10k_figure(db):
    from app.services.marts import build_financial_marts

    _setup(db)
    build_financial_marts(db, [CIK])
    row = db.query(MartCompanyPeriod).filter(MartCompanyPeriod.cik == CIK).one()
    assert float(row.net_income) == 9_881_000_000


def test_a_proxy_figure_alone_is_left_out_of_the_marts(db):
    from app.services.marts import build_financial_marts

    now = datetime.now(UTC)
    db.add(Company(cik=CIK, legal_name="LNG EXAMPLE INC", fiscal_year_end="1231",
                   source_url="https://www.sec.gov/", first_detected_at=now,
                   last_processed_at=now, quality_status="ok"))  # fmt: skip
    db.flush()
    upsert_facts(db, CIK, [_nf(12_059_000_000, "DEF 14A", date(2026, 4, 7),
                               "0000000905-26-000044", "partial")], now)  # fmt: skip
    db.commit()
    build_financial_marts(db, [CIK])
    assert db.query(MartCompanyPeriod).filter(MartCompanyPeriod.cik == CIK).count() == 0
