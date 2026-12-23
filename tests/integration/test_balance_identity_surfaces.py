"""F-014: every surface shows the balance identity's choice (overview statements, /facts,
/statements, the marts and the screens), on the real figures QA found. Moved from
tests/unit/test_balance_identity.py at landing: these use the app client, a key and the database."""

from __future__ import annotations

import hashlib
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal

from app.services import balance_identity as bi
from tests.unit.test_balance_identity import (  # noqa: F401
    AI_ERA,
    AMEX,
    GRINDR,
    KOPIN,
    NI,
    SU,
    SU24,
    SU_AMENDED,
    TARGET,
    YADKIN,
    A,
    E,
    L,
    _at,
    fact,
    filing,
    su_fy2022,
)

# --- every surface shows the same choice: overview statements, /facts, /statements, marts ---


def _store(db, cik, name, facts, fye="0930"):
    from app.db.models import Company, FinancialFact

    now = datetime.now(UTC)
    db.add(
        Company(
            cik=cik,
            legal_name=name,
            fiscal_year_end=fye,
            first_detected_at=now,
            source_url=f"https://www.sec.gov/cgi-bin/browse-edgar?CIK={cik}",
        )
    )
    for f in facts:
        okey = f"{f.accession_number}{f.metric}{f.unit}{f.period_end}"
        okey = hashlib.sha256(okey.encode()).hexdigest()
        db.add(FinancialFact(
            cik=cik, metric=f.metric, value=f.value, unit=f.unit, currency=f.unit,
            period_end=f.period_end, period_type="duration" if f.metric == NI else "instant",
            period_start=(f.period_end - timedelta(days=364 if f.period_class == "annual" else 90)
                          if f.metric == NI else None),
            period_class=f.period_class, fiscal_year=f.filed_date.year - 1,
            fiscal_period="FY" if f.period_class == "annual" else "Q2",
            form_type=f.form_type, filed_date=f.filed_date, accession_number=f.accession_number,
            source_tag={A: "Assets", L: "Liabilities", E: "StockholdersEquity",
                        NI: "NetIncomeLoss"}.get(f.metric, "Other"),
            source_url=f"https://www.sec.gov/Archives/edgar/data/{int(cik)}/x-index.htm",
            mapping_version="1.6.1", quality_status="ok", derived=False, observation_key=okey,
            first_detected_at=now, processed_at=now,
        ))  # fmt: skip
    db.commit()


def test_every_surface_blanks_su_group_fy2022(db, client, auth):
    from sqlalchemy import select

    from app.db.models import Company, MartCompanyPeriod, MartFinancial
    from app.services import marts, statements

    end = date(2022, 9, 30)
    facts = [f for f in su_fy2022(fact(SU, E, "56424541", SU_AMENDED, "2026-11-02", "20-F/A",
                                       "HKD")) if f.metric != "d_and_a"]  # fmt: skip
    for f in facts:
        f.period_end = end
    fy2023 = fact(SU, E, "56424541", SU24, "2024-01-31", "20-F", "HKD", end=date(2023, 9, 30))
    _store(db, SU, "SU Group Holdings Ltd", [*facts, fy2023])

    company = db.scalar(select(Company).where(Company.cik == SU))
    cells, _, _ = statements.annual_cells(db, company)
    assert all("FY2022" not in cells.get(m, {}) for m in (A, L, E))

    body = client.get(f"/v1/companies/{SU}/facts?metric={E}&period=annual", headers=auth).json()
    assert "2022-09-30" not in {x["period_end"] for x in body["data"]}
    assert bi.NOTE in body["notes"]

    st = client.get(f"/v1/companies/{SU}/statements/balance", headers=auth).json()
    for row in st["rows"]:
        if row["metric"] in (A, L, E):
            assert all(c is None or c["period_end"] != "2022-09-30" for c in row["cells"])

    marts.build_financial_marts(db, [SU])
    mf, mp = MartFinancial, MartCompanyPeriod
    assert db.scalar(select(mf).where(mf.cik == SU, mf.metric.in_((A, L, E)),
                                      mf.period_end == end)) is None  # fmt: skip
    assert db.scalar(select(mp.total_assets).where(mp.cik == SU, mp.period_end == end)) is None


def test_every_surface_leaves_grindrs_unproven_fy2021_blank(db, client, auth):
    from sqlalchemy import select

    from app.db.models import Company, MartFinancial
    from app.services import marts, statements

    f22, f23 = "0001140361-22-010575", "0001820144-23-000005"
    facts = [
        *filing(GRINDR, f22, "2022-03-22", {A: "284521025", L: "36447246", E: "-36206221",
                                            NI: "23194905"}),
        *filing(GRINDR, f23, "2023-03-17", {A: "449726000", L: "186489000", NI: "5064000"}),
    ]  # fmt: skip
    for f in facts:
        f.period_end = date(2021, 12, 31)
    _store(db, GRINDR, "Grindr Inc.", facts, fye="1231")

    company = db.scalar(select(Company).where(Company.cik == GRINDR))
    cells, _, _ = statements.annual_cells(db, company)
    assert all("FY2021" not in cells.get(m, {}) for m in (A, L, E))  # round 4, 3d

    body = client.get(f"/v1/companies/{GRINDR}/facts?metric={E}&period=annual",
                      headers=auth).json()  # fmt: skip
    assert body["data"] == []
    ratio = client.get(f"/v1/companies/{GRINDR}/facts?metric=debt_to_equity&period=annual",
                       headers=auth).json()  # fmt: skip
    assert ratio["data"] == []  # never computed from a mix

    marts.build_financial_marts(db, [GRINDR])
    rows = {m.metric: m.value for m in db.scalars(
        select(MartFinancial).where(MartFinancial.cik == GRINDR))}  # fmt: skip
    assert not {A, L, E} & set(rows) and rows[NI] == Decimal("5064000")


def test_as_of_before_the_later_filing_gives_the_old_set(db, client, auth):
    f22, f23 = "0001140361-22-010575", "0001820144-23-000005"
    facts = [
        *filing(GRINDR, f22, "2022-03-22", {A: "284521025", L: "36447246", E: "-36206221",
                                            NI: "23194905"}),
        *filing(GRINDR, f23, "2023-03-17", {A: "449726000", L: "186489000", NI: "5064000"}),
    ]  # fmt: skip
    for f in facts:
        f.period_end = date(2021, 12, 31)
    _store(db, GRINDR, "Grindr Inc.", facts, fye="1231")
    body = client.get(f"/v1/companies/{GRINDR}/facts?metric={E}&period=annual&as_of=2022-06-30",
                      headers=auth).json()  # fmt: skip
    assert [Decimal(str(x["value"])) for x in body["data"]] == [Decimal("-36206221")]


def _screen(client, auth, metric, year, **extra):
    params = {"metric": metric, "year": year, "include_inactive": "true", **extra}
    q = "&".join(f"{k}={v}" for k, v in params.items())
    body = client.get(f"/v1/facts/screen?{q}", headers=auth).json()
    return {r["cik"]: r for r in body["data"]}


def _facts(client, auth, cik, metric, **extra):
    q = "&".join(f"{k}={v}" for k, v in {"metric": metric, "period": "annual", **extra}.items())
    body = client.get(f"/v1/companies/{cik}/facts?{q}", headers=auth).json()
    assert "data" in body, body
    return body["data"]


def test_ratio_and_as_of_screens_match_facts_for_american_express_q2_2015(db, client, auth):
    """Screens read stored facts themselves (ratios always, every metric with as_of) or the
    marts: each takes the same set as /facts. Today the 2016 10-Q's rounded 22.0B equity is
    shown beside the 2015 10-Q's liabilities; the 10-Q's exact 21,885M is shown instead."""
    end = date(2015, 6, 30)
    f15 = "0001193125-15-267714"
    facts = _at([
        *filing(AMEX, f15, "2015-07-29", {A: "157152000000", L: "135267000000",
                                          E: "21885000000", NI: "1473000000"}, "10-Q"),
        *filing(AMEX, "0001193125-16-657869", "2016-07-26", {A: "157000000000",
                                                             E: "22000000000"}, "10-Q"),
    ], end, "quarterly")  # fmt: skip
    _store(db, AMEX, "American Express Co", facts, fye="1231")
    q = {"period": "quarterly", "quarter": 2}
    (roe,) = [x for x in _facts(client, auth, AMEX, "return_on_equity", period="quarterly")
              if x["period_end"] == "2015-06-30"]  # fmt: skip
    then = _screen(client, auth, "return_on_equity", 2015, as_of="2026-12-01", **q)[AMEX]
    eq = _screen(client, auth, E, 2015, as_of="2026-12-01", **q)[AMEX]
    assert Decimal(str(eq["value"])) == Decimal("21885000000")

    from app.services import marts

    marts.build_financial_marts(db, [AMEX])
    now = _screen(client, auth, "return_on_equity", 2015, **q)[AMEX]
    assert float(now["value"]) == float(then["value"]) == float(roe["value"]) == 6.7
    assert Decimal(now["derivation"]["inputs"][1]["value"]) == Decimal("21885000000")


def test_ratio_and_as_of_screens_match_facts_for_grindr(db, client, auth):
    f22, f23 = "0001140361-22-010575", "0001820144-23-000005"
    facts = [
        *filing(GRINDR, f22, "2022-03-22", {A: "284521025", L: "36447246", E: "-36206221",
                                            NI: "23194905"}),
        *filing(GRINDR, f23, "2023-03-17", {A: "449726000", L: "186489000", NI: "5064000"}),
    ]  # fmt: skip
    for f in facts:
        f.period_end = date(2021, 12, 31)
    _store(db, GRINDR, "Grindr Inc.", facts, fye="1231")

    # round 4 (3d): the three are blank for FY2021, so no ratio uses them on any path
    assert _facts(client, auth, GRINDR, "return_on_assets") == []
    assert _facts(client, auth, GRINDR, "return_on_equity") == []
    later = {"as_of": "2026-12-01"}
    for metric in ("return_on_assets", "return_on_equity", E, A):
        assert GRINDR not in _screen(client, auth, metric, 2021, **later), metric
    early = _screen(client, auth, "return_on_assets", 2021, as_of="2022-06-30")[GRINDR]
    assert float(early["value"]) == 8.2  # before the 2023 10-K: the shell's own set

    from app.services import marts

    marts.build_financial_marts(db, [GRINDR])  # today: from the marts (F-042)
    for metric in ("return_on_assets", "return_on_equity"):
        assert GRINDR not in _screen(client, auth, metric, 2021), metric


def test_every_surface_refuses_yadkins_shifted_2010_column(db, client, auth):
    """Rule 2c reads the database where a surface holds only some periods (annual_cells holds
    annual rows only, a screen one year)."""
    from sqlalchemy import select

    from app.db.models import Company
    from app.services import statements

    f12, f13, f14 = "0001366367-12-000010", "0001366367-13-000009", "0001366367-14-000012"
    y2010 = [
        *filing(YADKIN, f12, "2012-02-29", {A: "2300594000", L: "2153137000", E: "147457000",
                                            NI: "-12000"}),
        *filing(YADKIN, f13, "2013-02-28", {A: "2300594000", E: "147457000", NI: "-12000"}),
        *filing(YADKIN, f14, "2014-02-28", {A: "1993188000", E: "140586000"}),
    ]  # fmt: skip
    y2011 = filing(YADKIN, f12, "2012-02-29", {A: "1993188000", L: "1852602000", E: "140586000"})
    for f in y2010:
        f.period_end = date(2010, 12, 31)
    for f in y2011:
        f.period_end = date(2011, 12, 31)
    _store(db, YADKIN, "Yadkin Financial Corp", y2010 + y2011, fye="1231")

    company = db.scalar(select(Company).where(Company.cik == YADKIN))
    cells, _, _ = statements.annual_cells(db, company)
    assert cells[E]["FY2010"].value == Decimal("147457000")
    shown = {x["period_end"]: Decimal(str(x["value"])) for x in _facts(client, auth, YADKIN, E)}
    assert shown["2010-12-31"] == Decimal("147457000")
    row = _screen(client, auth, E, 2010, as_of="2026-12-01")[YADKIN]
    assert Decimal(str(row["value"])) == Decimal("147457000")


def test_an_annual_row_a_later_10q_restates_is_blank_on_the_overview(db):
    """F-057 the other way, through annual_cells (which reads the quarterly figures at its year
    ends): constructed on Target's January 31, 2015 figures, a 10-K gives assets and equity, a
    later 10-Q restates assets beyond the millions unit: the year's figures are blank."""
    from sqlalchemy import select

    from app.db.models import Company
    from app.services import statements

    end = date(2015, 1, 31)
    facts = [
        *_at(filing(TARGET, "0000027419-15-000012", "2015-03-13",
                    {A: "41404000000", E: "13997000000"}), end),
        *_at(filing(TARGET, "0000027419-15-000018", "2015-05-28",
                    {A: "41172000000", E: "13997000000"}, "10-Q"), end, "quarterly"),
    ]  # fmt: skip
    _store(db, TARGET, "Target Corp", facts, fye="0131")
    company = db.scalar(select(Company).where(Company.cik == TARGET))
    cells, _, _ = statements.annual_cells(db, company)
    assert not any(c.period_end == end for m in (A, E) for c in cells.get(m, {}).values())


def test_an_annual_row_beside_a_later_10q_pair_with_cash_stays_on_the_overview(db):
    """6c F-058 through annual_cells (which reads the quarterly figures and their cash at its
    year ends): constructed on AI Era's August 31, 2015 figures, a later 10-Q gives liabilities
    6,779 and equity -6,779 with cash 5,857, an adjustment column: the year's figures stay."""
    from sqlalchemy import select

    from app.db.models import Company
    from app.services import statements

    end, f15 = date(2015, 8, 31), "0001605331-15-000013"
    facts = [
        *_at(filing(AI_ERA, f15, "2015-10-01", {A: "15627", L: "22406", E: "-6779"}), end),
        *_at(filing(AI_ERA, "0001640334-16-000101", "2016-01-14",
                    {L: "6779", E: "-6779", "cash_and_equivalents": "5857"}, "10-Q"),
             end, "quarterly"),
    ]  # fmt: skip
    _store(db, AI_ERA, "AI Era Corp", facts, fye="0831")
    company = db.scalar(select(Company).where(Company.cik == AI_ERA))
    cells, _, _ = statements.annual_cells(db, company)
    got = {m: c.value for m in (A, L, E) for c in cells.get(m, {}).values() if c.period_end == end}
    assert got == {A: Decimal("15627"), L: Decimal("22406"), E: Decimal("-6779")}


def test_an_annual_row_beside_a_later_10q_total_below_its_own_part_stays_on_the_overview(db):
    """6c (c) through annual_cells (which reads the quarterly figures and their parts at its year
    ends): constructed on Kopin's 2015 year end, a later 10-Q tags total assets of 2.7M beside
    its own current assets of 98M, a slip: the year's figures stay."""
    from sqlalchemy import select

    from app.db.models import Company
    from app.services import statements

    end = date(2015, 12, 26)
    year = {A: "131532000", L: "20101000", E: "111431000"}
    facts = [
        *_at(filing(KOPIN, "0000771266-16-000010", "2016-03-04", year), end),
        *_at(filing(KOPIN, "0000771266-16-000020", "2016-05-10",
                    {A: "2700000", "current_assets": "98000000"}, "10-Q"), end, "quarterly"),
    ]  # fmt: skip
    _store(db, KOPIN, "Kopin Corp", facts, fye="1226")
    company = db.scalar(select(Company).where(Company.cik == KOPIN))
    cells, _, _ = statements.annual_cells(db, company)
    got = {m: c.value for m in (A, L, E) for c in cells.get(m, {}).values() if c.period_end == end}
    assert got == {m: Decimal(v) for m, v in year.items()}
