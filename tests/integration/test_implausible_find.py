"""F-001 + F-010 round 2 (22 Dec): implausible.find judges a figure only against the same filing's
figures in its own currency. Round 1 compared a filing's CNY gross profit with its USD revenue and
flagged five right figures (Infosys INR/USD, four CNY/USD filers)."""

from __future__ import annotations

from datetime import UTC, date, datetime
from decimal import Decimal

from app.db.models import Company
from app.services import implausible
from app.services.fact_normalizer import NormalizedFact
from app.services.ingestion import upsert_facts

CIK = "0000000904"
ACC = "0000000904-24-000001"
Y23 = (date(2023, 1, 1), date(2023, 12, 31))


def _nf(metric, value, unit, tag, period=Y23, ptype="duration", pclass="annual"):
    return NormalizedFact(metric=metric, value=Decimal(str(value)), unit=unit,
                          currency=unit.split("/")[0] if unit != "shares" else None,
                          period_start=period[0] if ptype == "duration" else None,
                          period_end=period[1], period_type=ptype, period_class=pclass,
                          fiscal_year=2023, fiscal_period="FY", form_type="20-F",
                          filed_date=date(2024, 4, 1), accession_number=ACC, source_tag=tag,
                          source_taxonomy="us-gaap",
                          source_url=f"https://www.sec.gov/Archives/edgar/data/904/{ACC}",
                          mapping_version="1.6.1", quality_status="ok")  # fmt: skip


def _setup(db, facts):
    now = datetime.now(UTC)
    db.add(Company(cik=CIK, legal_name="TWO CURRENCIES LTD", fiscal_year_end="1231",
                   source_url="https://www.sec.gov/", first_detected_at=now,
                   last_processed_at=now, quality_status="ok"))  # fmt: skip
    db.flush()
    upsert_facts(db, CIK, facts, now)
    db.commit()
    return implausible.find(db, [CIK])


def test_a_figure_in_one_currency_is_not_judged_against_another(db):
    # gross profit 2,659 CNY beside revenue 7,796 CNY (right), and revenue 1,131 USD
    flags = _setup(db, [
        _nf("gross_profit", 2_659_000, "CNY", "GrossProfit"),
        _nf("revenue", 7_796_000, "CNY", "Revenues"),
        _nf("cost_of_revenue", 5_137_000, "CNY", "CostOfRevenue"),
        _nf("gross_profit", 386_000, "USD", "GrossProfit"),
        _nf("revenue", 1_131_000, "USD", "Revenues"),
        _nf("cost_of_revenue", 745_000, "USD", "CostOfRevenue"),
    ])  # fmt: skip
    assert flags == []


def test_a_share_count_is_judged_against_eps_and_net_income_in_one_currency(db):
    flags = _setup(db, [
        _nf("shares_diluted_weighted", 24_385, "shares", "WeightedAverageNumberOfDilutedShares"),
        _nf("eps_diluted", -0.40, "USD/shares", "EarningsPerShareDiluted"),
        _nf("net_income", -10_208_000, "USD", "NetIncomeLoss"),
        _nf("eps_diluted", -2.88, "CNY/shares", "EarningsPerShareDiluted"),
        _nf("net_income", -70_000_000, "CNY", "NetIncomeLoss"),
        _nf("shares_outstanding", 24_661_470, "shares", "EntityCommonStockSharesOutstanding",
            ptype="instant"),
    ])  # fmt: skip
    assert [(f["metric"], f["rule"]) for f in flags] == [("shares_diluted_weighted", "S")]


def test_apply_flags_the_count_and_the_statements_note_finds_it_again(db):
    from sqlalchemy import select

    from app.db.models import FinancialFact

    flags = _setup(db, [
        _nf("shares_diluted_weighted", 716.4, "shares", "WeightedAverageNumberOfDilutedShares"),
        _nf("eps_diluted", 11.95, "USD/shares", "EarningsPerShareDiluted"),
        _nf("net_income", 8_563_000_000, "USD", "NetIncomeLoss"),
        _nf("shares_outstanding", 710_398_642, "shares", "EntityCommonStockSharesOutstanding",
            ptype="instant"),
    ])  # fmt: skip
    assert implausible.apply(db, found=flags) == 1
    db.commit()
    status = db.scalar(select(FinancialFact.quality_status).where(
        FinancialFact.cik == CIK, FinancialFact.metric == "shares_diluted_weighted"))  # fmt: skip
    assert status == "unit_doubtful"
    assert implausible.find(db, [CIK]) == []  # an ok/partial reading no longer sees it
    again = implausible.find(db, [CIK], flagged=True)
    assert [(f["metric"], f["was"]) for f in again] == [
        ("shares_diluted_weighted", "unit_doubtful")
    ]


def test_a_quarters_count_is_judged_against_its_10q_cover_and_the_quarters_eps(db):
    # S-Q (PM, 23 Dec): McDonald's quarterly diluted count read 708.3
    q3 = (date(2023, 7, 1), date(2023, 9, 30))
    flags = _setup(db, [
        _nf("shares_diluted_weighted", 708.3, "shares", "WeightedAverageNumberOfDilutedShares",
            period=q3, pclass="quarterly"),
        _nf("eps_diluted", 3.17, "USD/shares", "EarningsPerShareDiluted", period=q3,
            pclass="quarterly"),
        _nf("net_income", 2_317_000_000, "USD", "NetIncomeLoss", period=q3, pclass="quarterly"),
        _nf("shares_outstanding", 723_500_000, "shares", "EntityCommonStockSharesOutstanding",
            ptype="instant", pclass="quarterly"),
    ])  # fmt: skip
    assert [(f["metric"], f["period_class"], f["rule"]) for f in flags] == [
        ("shares_diluted_weighted", "quarterly", "SQ")
    ]


def test_a_wrong_count_repeated_in_another_filing_is_flagged_in_both(db):
    # F-001 (QA, 23 Dec): ConocoPhillips FY2019 basic shares 1,117,260 in two filings; flagging
    # one left the other's ok row on the site with the same wrong value
    from sqlalchemy import select

    from app.db.models import FinancialFact

    later = "0000000904-25-000001"
    flags = _setup(db, [
        _nf("shares_diluted_weighted", 716.4, "shares", "WeightedAverageNumberOfDilutedShares"),
        _nf("eps_diluted", 11.95, "USD/shares", "EarningsPerShareDiluted"),
        _nf("net_income", 8_563_000_000, "USD", "NetIncomeLoss"),
        _nf("shares_outstanding", 710_398_642, "shares", "EntityCommonStockSharesOutstanding",
            ptype="instant"),
    ])  # fmt: skip
    assert len(flags) == 1
    # the next year's filing repeats the year as a comparative, without the cover to judge it by
    import dataclasses

    again = _nf("shares_diluted_weighted", 716.4, "shares", "WeightedAverageNumberOfDilutedShares")
    again = dataclasses.replace(
        again,
        accession_number=later,
        filed_date=date(2025, 3, 1),
        quality_status="ambiguous_mapping",
    )  # any status (QA, 23 Dec)
    upsert_facts(db, CIK, [again], datetime.now(UTC))
    db.commit()
    assert implausible.apply(db, [CIK]) == 2
    db.commit()
    f = FinancialFact
    rows = db.execute(select(f.accession_number, f.quality_status).where(
        f.cik == CIK, f.metric == "shares_diluted_weighted")).all()  # fmt: skip
    assert sorted(rows) == [(ACC, "unit_doubtful"), (later, "unit_doubtful")]
    # a right count of the same period in another filing is left alone
    assert implausible.candidates(db, [CIK]) == []
