"""F-051 (QA, 23 Dec): a 20-F filed whose figures SEC's data feed does not carry yet (Toyota's
of 10 Jun 2026 had only its cover facts) is named on the overview, with its link, and the note no
longer says missing values mean no mappable figure was filed."""

from __future__ import annotations

from datetime import UTC, date, datetime
from decimal import Decimal

from app.db.models import Company, Filing, utcnow
from app.services import annual_gap, company_overview
from app.services.fact_normalizer import NormalizedFact
from app.services.ingestion import upsert_facts

CIK = "0000000951"
ARCH = "https://www.sec.gov/Archives/edgar/data/951/"


def _fact(metric, value, end, acc, filed):
    return NormalizedFact(metric=metric, value=Decimal(value), unit="JPY", currency="JPY",
                          period_start=date(end.year - 1, end.month, end.day + 1 if end.day < 28
                                            else 1) if metric != "total_assets" else None,
                          period_end=end,
                          period_type="instant" if metric == "total_assets" else "duration",
                          period_class="annual", fiscal_year=end.year, fiscal_period="FY",
                          form_type="20-F", filed_date=filed, accession_number=acc,
                          source_tag="Revenue", source_taxonomy="ifrs-full",
                          source_url=ARCH + acc, mapping_version="1.6.1",
                          quality_status="ok")  # fmt: skip


def _setup(db, latest_has_figures: bool):
    now = datetime.now(UTC)
    db.add(Company(cik=CIK, legal_name="MOTOR CORP", fiscal_year_end="0331",
                   source_url="https://www.sec.gov/", first_detected_at=now,
                   last_processed_at=now, quality_status="ok"))  # fmt: skip
    for acc, end, filed in (
        ("0000000951-25-000001", date(2025, 3, 31), date(2025, 6, 18)),
        ("0000000951-26-000001", date(2026, 3, 31), date(2026, 6, 10)),
    ):
        db.add(Filing(cik=CIK, accession_number=acc, form_type="20-F", filing_date=filed,
                      report_date=end, source_url=ARCH + acc + "-index.htm",
                      first_detected_at=utcnow(), quality_status="ok"))  # fmt: skip
    db.flush()
    facts = [_fact("revenue", "48036704000000", date(2025, 3, 31), "0000000951-25-000001",
                   date(2025, 6, 18))]  # fmt: skip
    if latest_has_figures:
        facts.append(_fact("revenue", "49000000000000", date(2026, 3, 31),
                           "0000000951-26-000001", date(2026, 6, 10)))  # fmt: skip
    upsert_facts(db, CIK, facts, now)
    db.commit()


def test_a_filed_annual_report_without_figures_in_the_feed_is_named(db):
    _setup(db, latest_has_figures=False)
    gap = annual_gap.latest_annual_not_in_feed(db, CIK)
    assert gap == {"form": "20-F", "period_end": "2026-03-31", "filed_at": "2026-06-10",
                   "archives_url": ARCH + "0000000951-26-000001-index.htm"}  # fmt: skip
    out = company_overview.build(db, CIK)
    assert out["latest_annual_not_in_feed"] == gap
    assert out["notes"][0] == annual_gap.NOTE and "not yet in SEC's data feed" in out["notes"][0]
    assert "_" not in out["notes"][0]  # a reader's sentence: no field names (ui, 23 Dec)
    # as known before the report was filed, there was nothing missing
    assert annual_gap.latest_annual_not_in_feed(db, CIK, as_of=date(2026, 1, 1)) is None


def test_no_notice_once_the_reports_figures_are_held(db):
    _setup(db, latest_has_figures=True)
    out = company_overview.build(db, CIK)
    assert out["latest_annual_not_in_feed"] is None
    assert "no mappable figure was filed" in out["notes"][0]


def test_a_10k_filer_is_not_covered_at_launch(db, monkeypatch):
    _setup(db, latest_has_figures=False)
    from sqlalchemy import update

    from app.db.models import Filing as F

    db.execute(update(F).where(F.cik == CIK).values(form_type="10-K"))
    db.commit()
    assert annual_gap.latest_annual_not_in_feed(db, CIK) is None
