"""D-08: a combined filing's company facts are credited to its default entity (the cover's
undimensioned dei:EntityCentralIndexKey), not to the company-facts file they came in."""

from __future__ import annotations

from datetime import UTC, date, datetime
from decimal import Decimal

from app.db.models import Company, Filing, FilingEntity, FinancialFact
from app.services import filing_entities as FE
from app.services.fact_normalizer import NormalizedFact
from app.services.ingestion import upsert_facts

NOW = datetime.now(UTC)
NEE, FPL = "0000753308", "0000037634"
ACC = "0000753308-26-000081"


def _row(ref: str, label: str, value: str = "") -> str:
    link = f"<a onclick=\"Show.showAR( this, 'defref_{ref}', window );\">{label}</a>"
    return f'<tr class="re"><td class="pl">{link}</td><td class="text">{value}</td></tr>'


COVER = (
    '<table class="report"><tr><th class="tl"><div>Cover - shares</div></th></tr>'
    + _row("dei_EntityRegistrantName", "Entity Registrant Name", "NEXTERA ENERGY, INC.")
    + _row("dei_EntityCentralIndexKey", "Entity Central Index Key", "0000753308")
    + _row("us-gaap_StatementClassOfStockAxis=us-gaap_CommonStockMember", "Common Stock")
    + _row("dei_LegalEntityAxis=nee_FloridaPowerLightCompanyMember", "Florida Power & Light")
    + _row("dei_EntityRegistrantName", "Entity Registrant Name", "FLORIDA POWER & LIGHT COMPANY")
    + _row("dei_EntityCentralIndexKey", "Entity Central Index Key", "0000037634")
    + "</table>"
)


def test_the_default_entity_is_the_key_outside_any_entity_section():
    assert FE.default_cik(COVER) == NEE
    # the subsidiary's own key, after its LegalEntityAxis row, is never the default
    sub_first = COVER.replace(
        _row("dei_EntityCentralIndexKey", "Entity Central Index Key", "0000753308"), ""
    )
    assert FE.default_cik(sub_first) is None
    assert FE.default_cik("<table><tr><th>Consolidated Balance Sheets</th></tr></table>") is None
    # an older report: one column per registrant, the default entity's first (Lamar, 2012)
    columns = ('<table class="report"><tr><th class="tl"><div>Document and Entity '
               'Information</div></th></tr>' + _row("dei_EntityCentralIndexKey",
               "Entity Central Index Key", "0001090425</td><td class=\"text\">0000899045")
               + "</table>")  # fmt: skip
    assert FE.default_cik(columns) == "0001090425"


def _nf(value: str, acc: str = ACC) -> NormalizedFact:
    return NormalizedFact(
        metric="revenue", value=Decimal(value), unit="USD", currency="USD",
        period_start=date(2026, 7, 1), period_end=date(2026, 9, 30), period_type="duration",
        period_class="quarterly", fiscal_year=2026, fiscal_period="Q3", form_type="10-Q",
        filed_date=date(2026, 10, 21), accession_number=acc,
        source_tag="RevenueFromContractWithCustomerIncludingAssessedTax",
        source_taxonomy="us-gaap", source_url="https://www.sec.gov/Archives/edgar/data/753308/x",
        mapping_version="1.6.0", quality_status="ok",
    )  # fmt: skip


def _companies(db):
    for cik, name in ((NEE, "NEXTERA ENERGY INC"), (FPL, "FLORIDA POWER & LIGHT CO")):
        db.add(Company(cik=cik, legal_name=name, source_url="https://www.sec.gov/",
                       first_detected_at=NOW, last_processed_at=NOW, quality_status="ok"))
        db.add(Filing(cik=cik, accession_number=ACC, form_type="10-Q",
                      filing_date=date(2026, 10, 21), source_url="https://www.sec.gov/Archives/x",
                      first_detected_at=NOW, quality_status="ok"))  # fmt: skip
    db.commit()


def _held(db) -> dict:
    return {r.cik: float(r.value) for r in db.query(FinancialFact).all()}


def test_facts_in_a_subsidiarys_file_are_credited_to_the_parent(db):
    """NextEra's 10-Q arrives in Florida Power & Light's company facts: its consolidated
    revenue is stored under NextEra, never under FPL."""
    _companies(db)

    class Sec:
        calls: list[str] = []

        def get_text(self, url):
            self.calls.append(url)
            return type("R", (), {"data": COVER})()

    sec = Sec()
    assert FE.resolve(db, sec, FPL, [ACC]) == {ACC: NEE}
    assert sec.calls == ["https://www.sec.gov/Archives/edgar/data/753308/000075330826000081/R1.htm"]
    upsert_facts(db, FPL, [_nf("8100000000")], NOW)
    db.commit()
    assert _held(db) == {NEE: 8100000000.0}
    assert FE.resolve(db, sec, FPL, [ACC]) == {ACC: NEE} and len(sec.calls) == 1  # read once


def test_an_unread_or_own_filing_stays_where_company_facts_put_it(db):
    _companies(db)
    upsert_facts(db, FPL, [_nf("1")], NOW)  # not resolved: nothing moves
    db.add(FilingEntity(accession_number="0000037634-26-000001", default_cik=FPL, read_cik=FPL,
                        read_at=NOW))  # fmt: skip
    upsert_facts(db, FPL, [_nf("2", acc="0000037634-26-000001")], NOW)
    db.commit()
    assert sorted(r.cik for r in db.query(FinancialFact).all()) == [FPL, FPL]


def test_recredit_moves_retracts_and_rolls_back_exactly(db, tmp_path):
    """The D-08 write: FPL's copy of NextEra's revenue goes to NextEra; FPL's row becomes
    misattributed (its prior status, ambiguous_mapping here, is recorded); the rollback restores
    the status and removes the inserted row."""
    import io
    import sys
    from pathlib import Path

    sys.path.insert(0, str(Path(__file__).parents[2] / "scripts"))
    import d08_recredit_combined as D

    from app.db.retraction import MISATTRIBUTED

    _companies(db)
    upsert_facts(db, FPL, [_nf("8100000000")], NOW)
    db.query(FinancialFact).update({"quality_status": "ambiguous_mapping"})
    db.commit()
    record = io.StringIO()
    stats = D.recredit(db, [{"accession": ACC, "filers": [FPL, NEE], "default": NEE}], record, NOW)
    db.commit()
    assert (stats["financial_facts_moved"], stats["financial_facts_retracted"]) == (1, 1)
    rows = {r.cik: r.quality_status for r in
            db.query(FinancialFact).execution_options(include_misattributed=True)}  # fmt: skip
    assert rows == {NEE: "ambiguous_mapping", FPL: MISATTRIBUTED}
    assert _held(db) == {NEE: 8100000000.0}  # readers see NextEra's only
    assert db.get(FilingEntity, ACC).default_cik == NEE
    path = tmp_path / "record.jsonl"
    path.write_text(record.getvalue())
    D.rollback(db, str(path))
    db.commit()
    rows = {r.cik: r.quality_status for r in
            db.query(FinancialFact).execution_options(include_misattributed=True)}  # fmt: skip
    assert rows == {FPL: "ambiguous_mapping"}
