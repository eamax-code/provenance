"""P-01b: share classes read from the filing's own cover report (cover_share_classes)."""

from __future__ import annotations

import json
from datetime import UTC, date, datetime
from decimal import Decimal

from app.db.models import Company, CoverShareClasses, Filing, Holding13F, IssuerCusip
from app.services import cover_classes as C
from app.services import valuation_inputs as V
from tests.integration.test_valuation_inputs import _f

NOW = datetime.now(UTC)


def _row(ref: str, label: str, value: str | None = None) -> str:
    cell = (
        f'<td class="nump">{value}<span></span></td>' if value else '<td class="text">&#160;</td>'
    )
    return (f'<tr class="re"><td class="pl"><a onclick="Show.showAR( this, \'defref_{ref}\', '
            f'window );">{label}</a></td><td class="text">&#160;</td>{cell}</tr>')  # fmt: skip


def _report(title: str, rows: list[str]) -> str:
    return (f'<table class="report"><tr><th class="tl"><div>{title}</div></th>'
            f'<th class="th">9 Months Ended</th></tr>{"".join(rows)}</table>')  # fmt: skip


SHARES = "dei_EntityCommonStockSharesOutstanding"
AXIS = "us-gaap_StatementClassOfStockAxis="
ELITE = _report("Document and Entity Information - shares", [
    _row("dei_DocumentType", "Document Type"),
    _row(SHARES, "Entity Common Stock, Shares Outstanding", "48,716,672"),  # a total beside them
    _row(AXIS + "us-gaap_CommonClassAMember", "Class A common stock"),
    _row(SHARES, "Entity Common Stock, Shares Outstanding", "44,550,005"),
    _row(AXIS + "us-gaap_CommonClassBMember", "Class B common stock"),
    _row(SHARES, "Entity Common Stock, Shares Outstanding", "4,166,667"),
])  # fmt: skip
LOANDEPOT = _report("Cover - shares", [
    _row(AXIS + "us-gaap_CommonClassAMember", "Class A"), _row(SHARES, "Shares", "234,459,586"),
    _row(AXIS + "us-gaap_CommonClassBMember", "Class B"), _row(SHARES, "Shares", "104,182,166"),
    _row(AXIS + "us-gaap_CommonClassCMember", "Class C"), _row(SHARES, "Shares", "0"),
    _row(AXIS + "ldi_CommonClassDMember", "Class D"), _row(SHARES, "Shares", "0"),
])  # fmt: skip
SINGLE = _report("Cover - shares", [_row(SHARES, "Shares", "9,004,628")])
STIFEL = _report("Cover - shares", [  # common stock, then preferred, depositary shares and notes
    _row(AXIS + "us-gaap_CommonStockMember", "Common stock"), _row(SHARES, "Shares", "149,236,808"),
    _row(AXIS + "us-gaap_SeriesAPreferredStockMember", "Series A"), _row(SHARES, "Shares", "6,400"),
    _row(AXIS + "sf_DepositorySharesSeriesBMember", "Depositary"), _row(SHARES, "Shares", "9,000"),
    _row(AXIS + "sf_SeniorNotes520Due2047Member", "Notes"), _row(SHARES, "Shares", "225,000,000"),
])  # fmt: skip
CO_REGISTRANT = _report("Cover - shares", [  # the subsidiary's count is not a second class
    _row(SHARES, "Shares", "71,000,000"),
    _row("dei_LegalEntityAxis=cnl_ClecoPowerMember", "Cleco Power | Common Stock [Member]"),
    _row(SHARES, "Shares", "100"),
])  # fmt: skip

IFRS = "ifrs-full_ClassesOfShareCapitalAxis="
JBS = _report("Cover - shares", [  # IFRS classes, after notes listed on another axis
    _row("dei_EntityListingsExchangeAxis=jbsay_A2", "2.500% Senior Notes due 2027"),
    _row(IFRS + "jbsay_ClassACommonStockMember", "Class A Common Stock"),
    _row(SHARES, "Shares", "777,017,145,000"),
    _row(IFRS + "jbsay_ClassBCommonStockMember", "Class B Common Stock"),
    _row(SHARES, "Shares", "294,842,267,000"),
])  # fmt: skip
OWN = "srt_OwnershipAxis=ee_ExcelerateEnergyIncMember"
EXCELERATE = _report("Cover - shares", [  # the class is only in the label, beside the owner
    _row(OWN, "Excelerate Energy, Inc [Member] | Common Class A [Member]"),
    _row(SHARES, "Shares", "30,799,405"),
    _row(OWN, "Excelerate Energy, Inc [Member] | Common Class B [Member]"),
    _row(SHARES, "Shares", "82,021,389"),
])  # fmt: skip
EQ = "us-gaap_StatementEquityComponentsAxis=us-gaap_CommonStockMember"
TWO_ON_ONE_MEMBER = _report("Cover - shares", [  # one defref member, two classes in the labels
    _row(EQ, "Common Stock [Member]"), _row(SHARES, "Shares", "60,000,000"),
    _row(EQ, "Common Stock [Member] | Non-voting Common Stock [Member]"),
    _row(SHARES, "Shares", "4,000,000"),
])  # fmt: skip
UNITS = "us-gaap_CapitalUnitsByClassAxis=aic_CapitalUnitsClass"
APOLLO = _report("Cover - shares", [  # unit classes, each in two series: two classes, not four
    _row(UNITS + "VMember", "Class V Shares [Member] | Series I [Member]"), _row(SHARES, "S", "4"),
    _row(UNITS + "VMember", "Class V Shares [Member] | Series II [Member]"), _row(SHARES, "S", "4"),
    _row(UNITS + "AIIMember", "Class A-II Shares [Member] | Series I [Member]"),
    _row(SHARES, "Shares", "15,485,870"),
])  # fmt: skip


def test_classes_on_other_axes_and_in_labels():
    assert C.classes_of(C.parse(JBS)) == 2
    assert C.classes_of(C.parse(EXCELERATE)) == 2
    assert C.classes_of(C.parse(TWO_ON_ONE_MEMBER)) == 2
    aligos = _report("Cover - shares", [  # the bare member is the total of the two beneath it
        _row(EQ, "Common Stock [Member]"), _row(SHARES, "Shares", "6,248,478"),
        _row(EQ, "Common Stock [Member] | Voting Common Stock [Member]"),
        _row(SHARES, "Shares", "5,448,478"),
        _row(EQ, "Common Stock [Member] | Non-voting Common Stock [Member]"),
        _row(SHARES, "Shares", "800,000"),
    ])  # fmt: skip
    assert C.classes_of(C.parse(aligos)) == 2
    assert C.classes_of(C.parse(APOLLO)) == 2
    plain = _report("Cover - shares", [  # the axis alone says these are classes
        _row(IFRS + "x_AMember", "A shares"), _row(SHARES, "Shares", "10"),
        _row(IFRS + "x_BMember", "B shares"), _row(SHARES, "Shares", "20"),
    ])  # fmt: skip
    assert C.classes_of(C.parse(plain)) == 2


def test_cover_reports_count_non_zero_classes():
    elite = C.parse(ELITE)
    assert C.classes_of(elite) == 2 and elite["undimensioned"] == Decimal("48716672")
    assert C.classes_of(C.parse(LOANDEPOT)) == 2  # Class C and D at zero do not count
    assert C.classes_of(C.parse(SINGLE)) == 1
    assert C.classes_of(C.parse(STIFEL)) == 1  # preferred, depositary shares, notes: not common
    co = C.parse(CO_REGISTRANT)
    assert (C.classes_of(co), co["undimensioned"], co["members"]) == (1, Decimal("71000000"), {})
    assert C.common_member("x_SubordinateVotingSharesMember")  # a Canadian common class
    assert C.common_member("x_CommonStockAndPreferredStockPurchaseRightsMember")
    assert not C.common_member("dei_AdrMember")  # Quoin: ADRs of the common stock beside it
    assert C.parse(_report("Consolidated Balance Sheets", [_row(SHARES, "Shares", "5")])) is None


def _company(db, cik="0000000960"):
    db.add(Company(cik=cik, legal_name="TWO CLASS CO", sic_code="3571",
                   source_url="https://www.sec.gov/", first_detected_at=NOW,
                   last_processed_at=NOW, quality_status="ok"))  # fmt: skip
    db.commit()
    return db.query(Company).filter_by(cik=cik).one()


def _cover(db, cik, classes, filed=date(2026, 11, 9), counts=None):
    db.merge(CoverShareClasses(cik=cik, accession_number="0000000960-26-000009", form_type="10-Q",
                               filing_date=filed, classes=classes,
                               class_counts=json.dumps(counts or {}),
                               undimensioned=None, read_at=NOW))  # fmt: skip
    db.commit()


def test_the_cover_decides_share_basis_even_beside_an_undimensioned_total(db):
    company = _company(db)
    db.add(_f("0000000960", "shares_outstanding", 48716672, "shares", None, date(2026, 10, 13),
              "other", "0000000960-26-000009", date(2026, 11, 9),
              "EntityCommonStockSharesOutstanding", taxonomy="dei"))  # fmt: skip
    db.commit()
    assert V.build(db, company)["share_basis"] == "single"  # as Elite came out before
    _cover(db, "0000000960", 2)
    out = V.build(db, company)
    assert (out["share_basis"], out["share_basis_reason"]) == (
        "multi_class",
        "the cover lists 2 classes",
    )
    assert out["inputs"]["shares_outstanding"]["reason"] == "per_class"
    # no look-ahead: before that cover was filed, the earlier rules apply
    assert V.build(db, company, as_of=date(2026, 11, 1))["share_basis"] == "single"


def test_a_one_class_cover_outranks_a_stale_13f_class(db):
    from app.db.models import Filing13F, utcnow

    company = _company(db)
    for n in range(1, 21):  # each holding sits on its filing, as every 13F load stores it
        db.add(Filing13F(accession_number=f"0000{n:06d}-26-000002", filer_cik=f"{n:010d}",
                         filer_name="M", report_period=date(2026, 9, 30),
                         filing_date=date(2026, 11, 14), form_type="13F-HR", source="test",
                         created_at=utcnow()))  # fmt: skip
    for c in ("960000101", "960000200"):
        db.add(IssuerCusip(cusip=c, cik="0000000960", class_title="COM", method="schedule_13dg"))
        for n in range(1, 21):
            db.add(Holding13F(accession_number=f"0000{n:06d}-26-000002", cusip=c,
                              filer_cik=f"{n:010d}", report_period=date(2026, 9, 30),
                              filing_date=date(2026, 11, 14), shares=Decimal(1),
                              value_usd=Decimal(1)))  # fmt: skip
    db.commit()
    assert V.build(db, company)["share_basis"] == "multi_class"  # 13F alone
    _cover(db, "0000000960", 1, counts={"us-gaap_CommonStockMember": "9004628"})
    out = V.build(db, company)
    assert (out["share_basis"], out["inputs"]["shares_outstanding"]["reason"]) == (
        "single", "no_cover_count")  # fmt: skip


def test_refresh_reads_covers_of_new_periodic_filings_once(db):
    _company(db)
    db.add(Filing(cik="0000000960", accession_number="0000000960-26-000009", form_type="10-Q",
                  filing_date=date(2026, 11, 9), source_url="https://www.sec.gov/Archives/z",
                  first_detected_at=NOW, quality_status="ok"))  # fmt: skip
    db.commit()

    class FakeSec:
        calls: list[str] = []

        def get_text(self, url):
            self.calls.append(url)
            return type("R", (), {"data": ELITE})()

    sec = FakeSec()
    got = C.refresh(db, sec, today=date(2026, 12, 1))
    assert (got["stored"], got["unreadable"]) == (1, 0)
    assert db.get(CoverShareClasses, "0000000960").classes == 2
    assert sec.calls == ["https://www.sec.gov/Archives/edgar/data/960/000000096026000009/R1.htm"]
    assert C.refresh(db, sec, today=date(2026, 12, 1))["to_read"] == 0  # read once


def test_a_one_class_cover_must_show_it_is_one_class(db):
    """Hartman vREIT XXI tags one total (Class A, S, I and T printed); Longeveron tags Class B
    alone (Class A printed beside it): the cover does not decide single, the earlier rules do."""
    company = _company(db)
    db.add(Filing(cik="0000000960", accession_number="0000000960-26-000009", form_type="10-Q",
                  filing_date=date(2026, 11, 9), source_url="https://www.sec.gov/Archives/z",
                  first_detected_at=NOW, quality_status="ok"))
    db.add(_f("0000000960", "revenue", 5, "USD", date(2026, 7, 1), date(2026, 9, 30),
              "quarterly", "0000000960-26-000009", date(2026, 11, 9), "Revenues"))  # fmt: skip
    db.commit()
    for counts in ({}, {"us-gaap_CommonClassBMember": "138405"}):
        _cover(db, "0000000960", 1, counts=counts)
        assert V.build(db, company)["share_basis"] == "multi_class", counts
    for counts in ({"us-gaap_CommonStockMember": "5"},
                   {"us-gaap_CommonClassAMember": "5", "us-gaap_CommonClassBMember": "0"}):
        _cover(db, "0000000960", 1, counts=counts)
        assert V.build(db, company)["share_basis"] == "single", counts  # fmt: skip


def test_a_share_count_older_than_a_read_cover_is_stale(db):
    """Quoin: the November 10-Q tags its count on CommonStockMember only, so the company facts
    keep the August count; showing it would understate market capitalisation."""
    company = _company(db)
    db.add(_f("0000000960", "shares_outstanding", 70294615, "shares", None, date(2026, 8, 12),
              "other", "0000000960-26-000005", date(2026, 8, 14),
              "EntityCommonStockSharesOutstanding", taxonomy="dei"))  # fmt: skip
    db.commit()
    _cover(db, "0000000960", 1, counts={"us-gaap_CommonStockMember": "168145655"})  # filed 11-09
    shares = V.build(db, company)["inputs"]["shares_outstanding"]
    assert (shares["value"], shares["reason"]) == (None, "stale")
    assert (shares["filing"]["form"], shares["filing"]["filed_date"]) == ("10-Q", "2026-11-09")
    assert shares["filing"]["source_url"].startswith("https://www.sec.gov/Archives/edgar/data/960/")
    # before that cover was filed, the count stands
    before = V.build(db, company, as_of=date(2026, 11, 1))["inputs"]["shares_outstanding"]
    assert before["value"] == 70294615
    # a cover filed the same day as the count's filing is not newer
    _cover(db, "0000000960", 1, filed=date(2026, 8, 14),
           counts={"us-gaap_CommonStockMember": "70294615"})  # fmt: skip
    assert V.build(db, company)["inputs"]["shares_outstanding"]["value"] == 70294615
    # a newer cover with no count in its XBRL: the count may have changed (Syndax, Central
    # Plains printed new ones), so the older figure is not shown
    _cover(db, "0000000960", 0, counts={})
    assert V.build(db, company)["inputs"]["shares_outstanding"]["reason"] == "stale"
    # a newer cover whose own count equals the stored one: the figure is current (Compass)
    _cover(db, "0000000960", 1, counts={"us-gaap_CommonStockMember": "70294615"})  # 11-09
    assert V.build(db, company)["inputs"]["shares_outstanding"]["value"] == 70294615
