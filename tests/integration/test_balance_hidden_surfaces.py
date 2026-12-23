"""F-124: a listed set (app/data/balance_hidden.csv) is blank on /facts, /statements, the screen
and the marts, with as_of too (QA: the statement as of 200 days after the period end), while the
other period class at the same date still shows."""

from __future__ import annotations

from datetime import date
from decimal import Decimal

from tests.integration.test_balance_identity_surfaces import _screen, _store
from tests.unit.test_balance_hidden import HCA, HCA_10K, TB_10Q, TRUEBLUE, A, E, L, facts

TB_END = date(2011, 4, 1)
TB_AS_OF = "2011-10-18"  # 200 days after the period end; the 10-Q was filed 4 May 2011


def _trueblue(db):
    rows = [*facts(TRUEBLUE, TB_10Q, "2011-05-04", {A: "549969", L: "234159", E: "315810"},
                   "quarterly", TB_END, "10-Q"),
            # the next 10-Q's own set (another date, not listed) still shows
            *facts(TRUEBLUE, "0000768899-11-000020", "2011-08-03",
                   {A: "561000000", L: "240000000", E: "321000000"}, "quarterly",
                   date(2011, 7, 1), "10-Q")]  # fmt: skip
    _store(db, TRUEBLUE, "TrueBlue, Inc.", rows, fye="1231")


def test_a_listed_set_is_blank_on_facts_and_statements_with_and_without_as_of(db, client, auth):
    from app.services import balance_identity as bi

    _trueblue(db)
    for extra in ("", f"&as_of={TB_AS_OF}"):
        for m in (A, L, E):
            body = client.get(f"/v1/companies/{TRUEBLUE}/facts?metric={m}&period=quarterly"
                              f"{extra}", headers=auth).json()  # fmt: skip
            ends = {x["period_end"] for x in body["data"]}
            assert "2011-04-01" not in ends, (m, extra)
            assert bi.NOTE in body["notes"]
        st = client.get(f"/v1/companies/{TRUEBLUE}/statements/balance?period=quarterly{extra}",
                        headers=auth).json()  # fmt: skip
        cells = [c for r in st["rows"] if r["metric"] in (A, L, E) for c in r["cells"] if c]
        assert "2011-04-01" not in {c["period_end"] for c in cells}, extra
    later = client.get(f"/v1/companies/{TRUEBLUE}/facts?metric={A}&period=quarterly",
                       headers=auth).json()["data"]  # fmt: skip
    assert [Decimal(str(x["value"])) for x in later] == [Decimal("561000000")]


def test_a_listed_set_is_off_the_as_of_screen_and_the_marts(db, client, auth):
    from sqlalchemy import select

    from app.db.models import MartFinancial
    from app.services import marts

    _trueblue(db)
    q = {"period": "quarterly", "quarter": 2}
    assert TRUEBLUE not in _screen(client, auth, E, 2011, as_of=TB_AS_OF, **q)
    marts.build_financial_marts(db, [TRUEBLUE])
    mf = MartFinancial
    shown = db.scalars(select(mf.period_end).where(mf.cik == TRUEBLUE, mf.metric.in_((A, L, E))))
    assert set(shown) == {date(2011, 7, 1)}


def test_hca_annual_is_blank_and_its_quarterly_set_shows(db, client, auth):
    end = date(2010, 12, 31)
    rows = [*facts(HCA, HCA_10K, "2012-02-28", {A: "23852000000", E: "11926000000"}, "annual",
                   end, "10-K"),
            *facts(HCA, "0001193125-11-124000", "2011-05-10",
                   {A: "23852000000", E: "-11926000000"}, "quarterly", end, "10-Q")]  # fmt: skip
    _store(db, HCA, "HCA Healthcare, Inc.", rows, fye="1231")
    for extra in ("", "&as_of=2012-09-14"):  # 200 days after the 10-K was filed
        annual = client.get(f"/v1/companies/{HCA}/facts?metric={E}&period=annual{extra}",
                            headers=auth).json()["data"]  # fmt: skip
        assert annual == [], extra
        quarterly = client.get(f"/v1/companies/{HCA}/facts?metric={E}&period=quarterly{extra}",
                               headers=auth).json()["data"]  # fmt: skip
        assert [Decimal(str(x["value"])) for x in quarterly] == [Decimal("-11926000000")]
