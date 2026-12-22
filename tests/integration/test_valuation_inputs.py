"""P-01b: filed figures for a price the reader types (docs/contracts/valuation-inputs.md)."""

from __future__ import annotations

import hashlib
import json
import logging
from datetime import UTC, date, datetime
from decimal import Decimal

import pytest

from app.db.models import Company, DividendFact, Filing, FinancialFact, Holding13F, IssuerCusip
from app.services import valuation_inputs as V

CIK = "0000000950"
NOW = datetime.now(UTC)
Q = [(date(2025, 10, 1), date(2025, 12, 31)), (date(2026, 1, 1), date(2026, 3, 31)),
     (date(2026, 4, 1), date(2026, 6, 30)), (date(2026, 7, 1), date(2026, 9, 30))]  # fmt: skip


def _f(cik, metric, value, unit, start, end, cls, acc, filed, tag="t", model=FinancialFact,
       taxonomy="us-gaap", fy=None):  # fmt: skip
    return model(cik=cik, metric=metric, value=Decimal(str(value)), unit=unit,
                 currency=None if unit == "shares" else unit.split("/")[0],
                 period_start=start, period_end=end,
                 period_type="instant" if start is None else "duration", period_class=cls,
                 fiscal_year=fy or end.year, fiscal_period="FY" if cls == "annual" else "Q",
                 form_type="10-K" if cls == "annual" else "10-Q", filed_date=filed,
                 accession_number=acc, source_tag=tag, source_taxonomy=taxonomy,
                 source_url=f"https://www.sec.gov/Archives/edgar/data/950/{acc}",
                 mapping_version="1.6.0", quality_status="ok", derived=False,
                 first_detected_at=NOW, processed_at=NOW,
                 observation_key=hashlib.sha256(f"{cik}{metric}{acc}{start}{end}{unit}".encode())
                 .hexdigest())  # fmt: skip


def _company(db, cik=CIK, name="VALUE CO", sic="3571"):
    db.add(Company(cik=cik, legal_name=name, sic_code=sic, source_url="https://www.sec.gov/",
                   first_detected_at=NOW, last_processed_at=NOW, quality_status="ok"))  # fmt: skip


def _acc(i):
    return f"0000000950-26-{i:06d}"


@pytest.fixture
def value_co(db):
    _company(db)
    rows = []
    for i, (s, e) in enumerate(Q):
        acc, filed = _acc(i + 1), date(e.year + (e.month == 12), (e.month % 12) + 1, 28)
        rows += [_f(CIK, "revenue", 100 + 10 * i, "USD", s, e, "quarterly", acc, filed, "Revenues"),
                 _f(CIK, "operating_income", 20, "USD", s, e, "quarterly", acc, filed,
                    "OperatingIncomeLoss"),
                 _f(CIK, "d_and_a", 5, "USD", s, e, "quarterly", acc, filed,
                    "DepreciationDepletionAndAmortization"),
                 _f(CIK, "operating_cash_flow", 30, "USD", s, e, "quarterly", acc, filed,
                    "NetCashProvidedByUsedInOperatingActivities"),
                 _f(CIK, "capex", 8, "USD", s, e, "quarterly", acc, filed,
                    "PaymentsToAcquirePropertyPlantAndEquipment")]  # fmt: skip
        if i != 2:  # net income: one quarter not reported
            rows.append(_f(CIK, "net_income", 15, "USD", s, e, "quarterly", acc, filed,
                           "NetIncomeLoss"))  # fmt: skip
    k10 = _acc(1)  # the FY2025 10-K
    rows += [_f(CIK, "eps_diluted", 2.5, "USD/shares", date(2025, 1, 1), date(2025, 12, 31),
                "annual", k10, date(2026, 1, 28), "EarningsPerShareDiluted", fy=2025),
             _f(CIK, "dividends_per_share", 1.0, "USD/shares", date(2025, 1, 1),
                date(2025, 12, 31), "annual", k10, date(2026, 1, 28),
                "CommonStockDividendsPerShareDeclared", model=DividendFact, fy=2025),
             _f(CIK, "shares_outstanding", 1000, "shares", None, date(2026, 10, 25), "other",
                _acc(4), date(2026, 10, 28), "EntityCommonStockSharesOutstanding",
                taxonomy="dei"),
             _f(CIK, "stockholders_equity", 500, "USD", None, Q[3][1], "other", _acc(4),
                date(2026, 10, 28), "StockholdersEquity"),
             _f(CIK, "cash_and_equivalents", 50, "USD", None, Q[3][1], "other", _acc(4),
                date(2026, 10, 28), "CashAndCashEquivalentsAtCarryingValue"),
             _f(CIK, "long_term_debt", 300, "USD", None, Q[3][1], "other", _acc(4),
                date(2026, 10, 28), "LongTermDebtNoncurrent"),
             _f(CIK, "long_term_debt_current", 20, "USD", None, Q[3][1], "other", _acc(4),
                date(2026, 10, 28), "LongTermDebtCurrent")]  # fmt: skip
    db.add_all(rows)
    db.commit()


def _not_echoed(refused, value: str) -> bool:
    """The refused value is not repeated back: checked on the error's message and param, not the
    whole body, whose random request id can contain the digits (PM, 22 Dec: req_1241c3... failed
    the gate once)."""
    err = refused.json()["error"]
    return value not in err["message"] and err.get("param") == "price"


def test_inputs_are_filed_figures_with_concepts_periods_and_filings(client, auth, value_co):
    # a price is never taken: refused like any parameter the endpoint does not have (AV-2),
    # and the value is not repeated back
    refused = client.get(f"/v1/companies/{CIK}/valuation-inputs?price=123", headers=auth)
    assert refused.status_code == 422 and refused.json()["error"]["code"] == "unknown_parameter"
    assert _not_echoed(refused, "123")
    r = client.get(f"/v1/companies/{CIK}/valuation-inputs", headers=auth)
    body = r.json()
    assert r.status_code == 200 and "price" not in json.dumps(body).replace("price ", "")
    assert (body["currency"], body["share_basis"], body["sector_basis"]) == ("USD", "single", None)
    i = body["inputs"]
    assert list(i) == V.ORDER
    rev = i["revenue_ttm"]
    assert (rev["value"], rev["unit"], rev["derived"], rev["period"]["label"]) == (
        460.0, "USD", True, "TTM to 2026-09-30")  # fmt: skip
    assert rev["concept"] == "us-gaap:Revenues" and len(rev["inputs"]) == 4
    assert rev["filing"]["source_url"].startswith("https://www.sec.gov/Archives/edgar/data/950/")
    assert i["net_income_ttm"]["value"] is None
    assert i["net_income_ttm"]["reason"] == "quarter_missing"  # never estimated
    eps = i["eps_diluted"]
    assert (eps["value"], eps["unit"], eps["period"]["label"], eps["derived"]) == (
        2.5, "USD/share", "FY2025", False)  # fmt: skip
    assert i["dividends_per_share"]["value"] == 1.0
    assert i["shares_outstanding"]["value"] == 1000.0
    assert i["shares_outstanding"]["concept"] == "dei:EntityCommonStockSharesOutstanding"
    assert i["capex_ttm"]["value"] == 32.0  # positive as filed
    assert (i["ebitda_ttm"]["value"], i["ebitda_ttm"]["derived"]) == (100.0, True)
    assert i["total_debt"]["value"] == 320.0 and len(i["total_debt"]["inputs"]) == 2
    assert (i["total_equity"]["value"], i["cash"]["value"]) == (500.0, 50.0)
    text = json.dumps(body)
    for banned in ("data.sec.gov", "fetched_at", "first_detected_at", "multiple", '"pe"'):
        assert banned not in text, banned
    reader = [d["text"] for d in body["notes_detail"] if d["audience"] == "reader"]
    assert any(t.startswith("Debt here is long-term debt") for t in reader)


def test_point_in_time_split_currency_and_parts(db, value_co, monkeypatch):
    company = db.query(Company).filter_by(cik=CIK).one()
    early = V.build(db, company, as_of=date(2026, 8, 1))
    assert early["inputs"]["revenue_ttm"]["reason"] == "quarter_missing"  # Q3 not yet filed
    assert early["inputs"]["shares_outstanding"]["value"] is None
    from app.services import statements

    monkeypatch.setattr(
        statements,
        "dated_splits",
        lambda: {CIK: [{"first": date(2026, 6, 1), "last": date(2026, 6, 1)}]},
    )
    split = V.build(db, company)
    assert split["inputs"]["eps_diluted"]["reason"] == "split_since_period"
    assert split["inputs"]["dividends_per_share"]["reason"] == "split_since_period"
    monkeypatch.undo()
    db.add(_f(CIK, "cash_and_equivalents", 60, "EUR", None, date(2026, 10, 15), "other",
              _acc(9), date(2026, 10, 29), "CashAndCashEquivalentsAtCarryingValue"))  # fmt: skip
    db.query(FinancialFact).filter_by(metric="long_term_debt_current").delete()
    db.commit()
    out = V.build(db, company)
    assert out["inputs"]["cash"]["reason"] == "mixed_currency"  # never converted
    assert out["inputs"]["total_debt"]["reason"] == "parts_missing"


def test_share_basis_and_sector_basis(db, value_co):
    assert V.sector_basis("6021") == "financial" and V.sector_basis("6311") == "financial"
    assert V.sector_basis("6798") is None and V.sector_basis("3571") is None
    assert V.sector_basis("6500") == "financial" and V.sector_basis(None) is None
    company = db.query(Company).filter_by(cik=CIK).one()

    # two common classes held on the latest 13F quarter: multi_class, shares blank per class
    from app.db.models import Filing13F, utcnow

    filed: set[int] = set()

    def hold(cusip, filers):
        for n in filers:
            if n not in filed:  # each holding sits on its filing, as every 13F load stores it
                filed.add(n)
                db.add(Filing13F(accession_number=f"0000{n:06d}-26-000001",
                                 filer_cik=f"{n:010d}", filer_name="M",
                                 report_period=date(2026, 9, 30),
                                 filing_date=date(2026, 11, 14), form_type="13F-HR",
                                 source="test", created_at=utcnow()))  # fmt: skip
            db.add(Holding13F(accession_number=f"0000{n:06d}-26-000001", cusip=cusip,
                              filer_cik=f"{n:010d}", report_period=date(2026, 9, 30),
                              filing_date=date(2026, 11, 14), shares=Decimal(10),
                              value_usd=Decimal(100)))  # fmt: skip

    for c, title in (("950001101", "CL A"), ("950001200", "CL C")):
        db.add(IssuerCusip(cusip=c, cik=CIK, class_title=title, method="schedule_13dg"))
    hold("950001101", range(1, 41))  # both classes followed, as GOOGL and GOOG
    hold("950001200", range(101, 141))
    db.commit()
    out = V.build(db, company)
    assert out["share_basis"] == "multi_class"
    assert out["inputs"]["shares_outstanding"]["reason"] == "per_class"
    db.query(Holding13F).filter_by(cusip="950001200").delete()
    hold("950001200", range(101, 107))  # 6 of 40: at least max(5, 10%) as BRK-A beside BRK-B
    db.commit()
    assert V.build(db, company)["share_basis"] == "multi_class"
    db.query(Holding13F).filter_by(cusip="950001200").delete()  # no longer held: not a class
    db.commit()
    assert V.build(db, company)["share_basis"] == "single"
    hold("950001200", range(201, 204))  # 3 stale holders of an old CUSIP after a reverse split
    db.commit()
    assert V.build(db, company)["share_basis"] == "single"
    # a foreign issuer's latest annual report is a 20-F
    db.add(Filing(cik=CIK, accession_number=_acc(20), form_type="20-F",
                  filing_date=date(2026, 4, 30), source_url="https://www.sec.gov/Archives/x",
                  first_detected_at=NOW, quality_status="ok"))  # fmt: skip
    db.commit()
    assert V.build(db, company)["share_basis"] == "foreign_issuer"
    # a 20-F without a cover count: blank, never an error
    db.query(FinancialFact).filter_by(metric="shares_outstanding").delete()
    db.commit()
    out = V.build(db, company)
    assert out["inputs"]["shares_outstanding"]["reason"] == "not_reported"


def test_no_cover_count_is_per_class_only_when_recent_figures_exist(db):
    _company(db, "0000000951", "LATE CO")
    db.add(Filing(cik="0000000951", accession_number="0000000951-26-000001", form_type="10-Q",
                  filing_date=date(2026, 11, 10), source_url="https://www.sec.gov/Archives/y",
                  first_detected_at=NOW, quality_status="ok"))  # fmt: skip
    db.commit()
    late = db.query(Company).filter_by(cik="0000000951").one()
    out = V.build(db, late)
    assert (out["share_basis"], out["inputs"]["shares_outstanding"]["reason"]) == (
        "single", "no_cover_count")  # fmt: skip
    db.add(_f("0000000951", "revenue", 1, "USD", Q[3][0], Q[3][1], "quarterly",
              "0000000951-26-000001", date(2026, 11, 10)))  # fmt: skip
    db.commit()
    out = V.build(db, late)
    assert (out["share_basis"], out["inputs"]["shares_outstanding"]["reason"]) == (
        "multi_class", "per_class")  # fmt: skip


def test_a_price_in_the_query_never_reaches_the_access_log():
    from app.core.logging import DropPrivateQuery, configure_logging

    configure_logging("INFO", json_output=False)
    access = logging.getLogger("uvicorn.access")
    assert not access.isEnabledFor(logging.INFO)  # request lines go to app.http, without queries
    assert any(isinstance(f, DropPrivateQuery) for f in access.filters)
    rec = logging.LogRecord("uvicorn.access", logging.WARNING, __file__, 1,
                            '%s - "%s %s HTTP/%s" %d', ("1.2.3.4:5", "GET",
                            "/v1/companies/320193/valuation-inputs?as_of=2026-01-01&PRICE=123&"
                            "pr%69ce=9", "1.1", 200), None)  # fmt: skip
    assert DropPrivateQuery().filter(rec)
    line = rec.getMessage()
    assert "123" not in line and "=9" not in line and "as_of=2026-01-01" in line


def test_none_declared_names_the_fiscal_year(db, value_co):
    """No dividends in the year whose EPS is shown: blank, with that year's period so the page can
    say "No dividends declared in FY2025"."""
    db.query(DividendFact).delete()
    db.commit()
    company = db.query(Company).filter_by(cik=CIK).one()
    dps = V.build(db, company)["inputs"]["dividends_per_share"]
    assert (dps["value"], dps["reason"]) == (None, "none_declared")
    assert (dps["period"]["label"], dps["period"]["end"]) == ("FY2025", "2025-12-31")


def test_fiscal_year_labels_follow_the_period_not_the_dei_year(db, value_co):
    """Federal Realty's FY2025 10-K tags DocumentFiscalYearFocus 2024: the label is the one the
    statements give the year ending 2025-12-31."""
    db.query(FinancialFact).filter_by(metric="eps_diluted").update({"fiscal_year": 2024})
    db.commit()
    company = db.query(Company).filter_by(cik=CIK).one()
    assert V.build(db, company)["inputs"]["eps_diluted"]["period"]["label"] == "FY2025"


def test_a_convenience_translation_never_displaces_the_reported_currency(db):
    """P-01d, Mango Financial: HKD as reported, a USD translation beside it for the latest year.
    The balance, the TTM and the reporting currency are HKD; nothing blanks as mixed_currency."""
    _company(db)
    rows = []
    for i, (s, e) in enumerate(Q):
        acc, filed = _acc(i + 1), date(e.year + (e.month == 12), (e.month % 12) + 1, 28)
        for unit, rate in (("HKD", 1), ("USD", Decimal("0.128"))):
            rows.append(_f(CIK, "revenue", Decimal(1000) * rate, unit, s, e, "quarterly", acc,
                           filed, "Revenues"))  # fmt: skip
    # the translation comes from a later filing, so "the latest" alone would pick it
    for unit, value, acc, filed in (
        ("HKD", 500, _acc(4), date(2026, 10, 28)),
        ("USD", 64, _acc(5), date(2026, 10, 29)),
    ):
        rows.append(_f(CIK, "stockholders_equity", value, unit, None, Q[3][1], "other", acc,
                       filed, "StockholdersEquity"))  # fmt: skip
    for year, units in ((2024, ("HKD",)), (2025, ("HKD", "USD"))):
        for unit in units:
            rows.append(_f(CIK, "revenue", 4000 if unit == "HKD" else 512, unit,
                           date(year, 1, 1), date(year, 12, 31), "annual", _acc(10 + year - 2024),
                           date(year + 1, 3, 1), "Revenues", fy=year))  # fmt: skip
    db.add_all(rows)
    db.commit()
    company = db.query(Company).filter_by(cik=CIK).one()
    # a domestic filer priced in US dollars: figures in HKD give no multiples (not_usd)
    out = V.build(db, company, today=date(2026, 12, 1))
    assert out["currency"] == "HKD" and out["share_basis"] == "single"
    assert all(v["value"] is None for k, v in out["inputs"].items() if k != "shares_outstanding")
    assert (out["inputs"]["revenue_ttm"]["reason"], out["inputs"]["total_equity"]["reason"]) == (
        "not_usd", "not_usd")  # fmt: skip
    # as a 20-F filer: the figures themselves, in the currency reported
    db.add(Filing(cik=CIK, accession_number="0000000950-26-000099", form_type="20-F",
                  filing_date=date(2026, 4, 20), source_url="https://www.sec.gov/Archives/x",
                  first_detected_at=NOW, quality_status="ok"))  # fmt: skip
    db.commit()
    out = V.build(db, company, today=date(2026, 12, 1))
    eq, rev = out["inputs"]["total_equity"], out["inputs"]["revenue_ttm"]
    assert out["currency"] == "HKD" and out["share_basis"] == "foreign_issuer"
    assert (eq["value"], eq["currency"], eq["reason"]) == (500.0, "HKD", None)
    assert (rev["value"], rev["currency"]) == (4000.0, "HKD")


def test_the_reporting_currency_is_the_one_the_latest_annual_filing_reports_in(db):
    """D-04, P-01d: Vipshop's 20-Fs give each year in CNY (three years each) and the latest year
    also as a USD translation; over six filings USD covers more distinct years than CNY does,
    which made the translation the reporting currency. The latest filing decides: CNY."""
    from app.services.marts import reporting_currencies

    _company(db)
    rows = []
    for n, year in enumerate(range(2020, 2026)):  # one 20-F a year
        acc, filed = _acc(20 + n), date(year + 1, 4, 20)
        rows.append(_f(CIK, "revenue", 7, "USD", date(year, 1, 1), date(year, 12, 31), "annual",
                       acc, filed, "Revenues", fy=year))  # fmt: skip
        for back in range(3 if year >= 2023 else 1):  # CNY history held only from 2021 on
            y = year - back
            if y >= 2021:
                rows.append(_f(CIK, "revenue", 50, "CNY", date(y, 1, 1), date(y, 12, 31),
                               "annual", acc, filed, "Revenues", fy=y))  # fmt: skip
    db.add_all(rows)
    db.commit()
    assert reporting_currencies(db, [CIK]) == {CIK: "CNY"}
    # a later proxy statement's pay-versus-performance table (Canopy Growth tags its net income
    # there in USD, five years) is not an annual report: it does not decide
    for year in range(2021, 2026):
        proxy = _f(CIK, "net_income", 1, "USD", date(year, 1, 1), date(year, 12, 31), "annual",
                   _acc(40), date(2026, 8, 7), "NetIncomeLoss", fy=year)  # fmt: skip
        proxy.form_type = "DEF 14A"
        db.add(proxy)
    db.commit()
    assert reporting_currencies(db, [CIK]) == {CIK: "CNY"}


def test_a_ttm_of_two_revenue_lines_is_mixed_unless_they_overlap(db, value_co):
    """R-01: the fixture's quarters are Revenues; one becomes contract revenue. Two lines with no
    period in common are not summed (mixed_concept); a period giving both with one value makes
    them one line renamed, and the TTM is given."""
    company = db.query(Company).filter_by(cik=CIK).one()
    q3 = db.query(FinancialFact).filter_by(metric="revenue", period_end=Q[2][1]).one()
    q3.source_tag = "RevenueFromContractWithCustomerExcludingAssessedTax"
    db.commit()
    assert V.build(db, company)["inputs"]["revenue_ttm"]["reason"] == "mixed_concept"
    # the first quarter's filing gives the same 100 under both tags: one line, renamed
    s, e = Q[0]
    overlap = _f(CIK, "revenue", 100, "USD", s, e, "quarterly", _acc(8), date(2026, 1, 28),
                 "RevenueFromContractWithCustomerExcludingAssessedTax")  # fmt: skip
    overlap.quality_status = "ambiguous_mapping"
    db.add(overlap)
    db.commit()
    assert V.build(db, company)["inputs"]["revenue_ttm"]["value"] == 460.0


def test_the_latest_13f_quarter_is_the_latest_with_holdings_by_the_date(db):
    # O-1: read from the filings' period index; a filing without holdings (13F-NT) never counts
    from app.db.models import Filing13F, utcnow

    assert V.latest_13f_quarter(db, date(2026, 12, 11)) is None
    for i, (period, holds) in enumerate([(date(2026, 3, 31), True), (date(2026, 6, 30), True),
                                         (date(2026, 9, 30), False)]):  # fmt: skip
        acc = f"0000002001-26-{i:06d}"
        db.add(Filing13F(accession_number=acc, filer_cik="0000002001", filer_name="M",
                         report_period=period, filing_date=period, form_type="13F-HR",
                         source="test", created_at=utcnow()))  # fmt: skip
        if holds:
            db.add(Holding13F(accession_number=acc, cusip="037833100", filer_cik="0000002001",
                              report_period=period, filing_date=period, title_of_class="COM",
                              shares=Decimal(1), value_usd=Decimal(1)))  # fmt: skip
    db.commit()
    assert V.latest_13f_quarter(db, date(2026, 12, 11)) == date(2026, 6, 30)  # NT skipped
    assert V.latest_13f_quarter(db, date(2026, 6, 29)) == date(2026, 3, 31)  # by the date
    assert V.latest_13f_quarter(db, date(2026, 6, 30)) == date(2026, 6, 30)  # on the day
    assert V.latest_13f_quarter(db, date(2026, 3, 30)) is None


def test_the_echo_check_does_not_read_the_request_id(client, auth, value_co, monkeypatch):
    # the request id forced to contain the value: a whole-body check fails, the field check holds
    from app import main

    monkeypatch.setattr(main.secrets, "token_hex", lambda n: "1231231231231231")
    refused = client.get(f"/v1/companies/{CIK}/valuation-inputs?price=123", headers=auth)
    assert refused.json()["error"]["request_id"] == "req_1231231231231231"
    assert "123" in refused.text  # the old assertion would have failed here
    assert _not_echoed(refused, "123")
