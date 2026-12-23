"""F-124: balance sheet sets shown as filed but misread (QA, 23 Dec), blank on every surface that
balance_identity.choose() decides: listed by filing and period class in
app/data/balance_hidden.csv."""

from __future__ import annotations

import csv
from datetime import date
from decimal import Decimal
from types import SimpleNamespace

from app.services import balance_identity as bi

A, L, E = "total_assets", "total_liabilities", "stockholders_equity"
TRUEBLUE, TB_10Q = "0000768899", "0000768899-11-000011"  # 1 Apr 2011, 10-Q in thousands as units
HCA, HCA_10K = "0000860730", "0001193125-12-075882"  # 31 Dec 2010 annual: equity's sign turned


def facts(cik, accession, filed, figures, period_class, end, form):
    return [
        SimpleNamespace(
            cik=cik, metric=m, value=Decimal(v), unit="USD", accession_number=accession,
            filed_date=date.fromisoformat(filed), form_type=form, period_end=end,
            period_class=period_class, quality_status="ok", derived=False,
            observation_key=f"{accession}:{m}:{period_class}",
        )
        for m, v in figures.items()
    ]  # fmt: skip


def shown(cik, rows):
    return {k: {m: (f.value, f.accession_number) if f is not None else None
                for m, f in picked.items()}
            for k, picked in bi.choose(rows, cik).items()}  # fmt: skip


def test_the_list_is_qa_s_51_sets():
    with bi.HIDDEN_CSV.open(newline="") as fh:
        rows = list(csv.DictReader(fh))
    assert len(rows) == 51  # f124_hide51.json (sha256 73d483969b65): 40 certain, 10 unclear, HCA
    assert len({r["cik"] for r in rows}) == 36
    assert len(bi.hidden()) == 51  # no duplicate set
    assert {r["reason"] for r in rows} == {"scale", "sign"}
    assert [(r["cik"], r["period_class"]) for r in rows if r["reason"] == "sign"] == [
        (HCA, "annual")
    ]
    assert all(r["period_class"] in bi.CLASSES for r in rows)
    assert {r["unit"] for r in rows} == {"USD", "HKD"}  # Physical Property's 10-Qs are in HKD


def test_a_listed_set_is_blank():
    end = date(2011, 4, 1)
    rows = facts(TRUEBLUE, TB_10Q, "2011-05-04",
                 {A: "549969", L: "234159", E: "315810"}, "quarterly", end, "10-Q")  # fmt: skip
    assert shown(TRUEBLUE, rows) == {("quarterly", "USD", end): {A: None, L: None, E: None}}


def test_the_other_class_at_the_same_date_and_a_later_filing_still_show():
    end = date(2010, 12, 31)
    annual = facts(HCA, HCA_10K, "2012-02-28", {A: "23852000000", E: "11926000000"}, "annual",
                   end, "10-K")  # fmt: skip
    # the quarterly set for the date, even from the same filing, is not listed: shown
    quarterly = facts(HCA, HCA_10K, "2012-02-28", {A: "23852000000", E: "-11926000000"},
                      "quarterly", end, "10-K")  # fmt: skip
    out = shown(HCA, annual + quarterly)
    assert out[("annual", "USD", end)] == {A: None, E: None}
    assert out[("quarterly", "USD", end)] == {
        A: (Decimal("23852000000"), HCA_10K),
        E: (Decimal("-11926000000"), HCA_10K),
    }
    # a later annual filing for the date (another accession) is not on the list: shown
    later = facts(HCA, "0001193125-13-999999", "2013-02-28",
                  {A: "23852000000", E: "-11926000000"}, "annual", end, "10-K")  # fmt: skip
    assert shown(HCA, later)[("annual", "USD", end)] == {
        A: (Decimal("23852000000"), "0001193125-13-999999"),
        E: (Decimal("-11926000000"), "0001193125-13-999999"),
    }
