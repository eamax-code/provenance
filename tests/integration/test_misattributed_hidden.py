"""D-08: a fact soft-retracted as another registrant's figure ("misattributed") is never shown,
by any reader of financial_facts or dividend_facts, even where its period has nothing else."""

from __future__ import annotations

import json
from datetime import UTC, date, datetime
from decimal import Decimal

from sqlalchemy import update

from app.db.models import DividendFact, FinancialFact
from app.db.retraction import MISATTRIBUTED

SENTINEL = 777777777
NOW = datetime.now(UTC)


def _retract_fy2024_revenue(db):
    """Every FY2024 revenue row (all tags) becomes a misattributed row with a sentinel value."""
    q = update(FinancialFact).where(FinancialFact.cik == "0000320193",
                                    FinancialFact.metric == "revenue",
                                    FinancialFact.period_class == "annual",
                                    FinancialFact.period_end == date(2024, 9, 28))  # fmt: skip
    n = db.execute(q.values(quality_status=MISATTRIBUTED, value=Decimal(SENTINEL) * 1000)).rowcount
    db.add(DividendFact(
        cik="0000320193", metric="dividends_per_share", value=Decimal("7.77777"),
        unit="USD/shares", currency="USD", period_start=date(2023, 10, 1),
        period_end=date(2024, 9, 28), period_type="duration", period_class="annual",
        fiscal_year=2024, fiscal_period="FY", form_type="10-K", filed_date=date(2024, 11, 1),
        accession_number="0000320193-24-000123", source_tag="CommonStockDividendsPerShareDeclared",
        source_taxonomy="us-gaap", source_url="https://www.sec.gov/Archives/edgar/data/320193/x",
        mapping_version="1.6.0", quality_status=MISATTRIBUTED, derived=False,
        observation_key="d08-misattributed-dps", first_detected_at=NOW, processed_at=NOW,
        created_at=NOW))  # fmt: skip
    db.commit()
    return n


def _rpc_figures(client):
    body = {"jsonrpc": "2.0", "id": 1, "method": "tools/call",
            "params": {"name": "get_figures", "arguments": {"cik": "320193", "metric": "revenue"}}}
    r = client.post("/mcp", json=body)
    assert r.status_code == 200, r.text
    return r.text


def test_misattributed_facts_are_hidden_everywhere(app, client, auth, db, ingested_aapl):
    assert _retract_fy2024_revenue(db) > 0
    reads = {
        "facts": client.get("/v1/companies/320193/facts?metric=revenue&limit=100", headers=auth),
        "statement": client.get("/v1/companies/320193/statements/income", headers=auth),
        "overview": client.get("/v1/companies/320193/overview", headers=auth),
        "dividends": client.get("/v1/companies/320193/dividends", headers=auth),
        "valuation": client.get("/v1/companies/320193/valuation-inputs", headers=auth),
        "screen": client.get("/v1/facts/screen?metric=revenue&year=2024", headers=auth),
        "export": client.get("/v1/exports/facts?metric=revenue&ciks=320193&format=json",
                             headers=auth),
        "chat": client.post("/v1/chat", json={"message": "revenue", "cik": "320193"},
                            headers=auth),
    }  # fmt: skip
    texts = {k: (r.status_code, r.text) for k, r in reads.items()}
    texts["mcp"] = (200, _rpc_figures(client))
    for name, (status, text) in texts.items():
        assert status == 200, (name, status, text[:300])
        assert str(SENTINEL) not in text.replace(",", ""), name
        assert "7.77777" not in text, name
    # the readers do return Apple's other figures: FY2023 revenue as restated in the FY2024 10-K
    facts = json.loads(texts["facts"][1])["data"]
    assert facts and not any(f["period_end"] == "2024-09-28" and f["period_type"] == "duration"
                             and f["fiscal_period"] == "FY" for f in facts)  # fmt: skip


def test_a_reingest_keeps_misattributed(db, sec_client, ingested_aapl):
    """The loader sees retracted rows (it must not insert their key again) and keeps them."""
    from app.services.ingestion import ingest_company

    n = _retract_fy2024_revenue(db)
    ingest_company(db, sec_client, "320193")
    db.commit()
    kept = (db.query(FinancialFact).execution_options(include_misattributed=True)
            .filter(FinancialFact.quality_status == MISATTRIBUTED).count())  # fmt: skip
    assert kept == n
