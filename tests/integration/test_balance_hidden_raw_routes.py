"""F-129 (QA, 24 Dec): a listed balance sheet set (F-124, app/data/balance_hidden.csv) is left out
of the views that list stored observations without balance_identity.choose(): /facts with
include_all_observations or form_type, and the bulk export, in JSON and CSV, counted before the
row limit; an unlisted set of the same company, and the other class at the same date, still show."""

from __future__ import annotations

import csv
import io
from datetime import date

from tests.integration.test_balance_hidden_surfaces import _trueblue
from tests.integration.test_balance_identity_surfaces import _store
from tests.unit.test_balance_hidden import HCA, HCA_10K, TRUEBLUE, A, E, L, facts

LISTED, KEPT = "2011-04-01", "2011-07-01"  # TrueBlue's listed 10-Q set; its next 10-Q's set


def _ends(client, auth, path):
    body = client.get(path, headers=auth).json()
    return body, [(x["metric"], x["period_end"]) for x in body["data"]]


def test_facts_with_all_observations_or_form_type_leave_the_set_out(db, client, auth):
    _trueblue(db)
    base = f"/v1/companies/{TRUEBLUE}/facts?period=quarterly"
    for extra in ("&include_all_observations=true", "&form_type=10-Q",
                  "&form_type=10-q&include_all_observations=true"):  # fmt: skip
        body, ends = _ends(client, auth, base + extra)
        assert {e for _, e in ends} == {KEPT}, extra
        assert sorted(m for m, _ in ends) == sorted([A, E, L]), extra
        # paging counts only what is sent
        body, ends = _ends(client, auth, f"{base}{extra}&metric={A}&limit=1")
        assert ends == [(A, KEPT)] and body["meta"]["has_more"] is False, extra
    text = client.get(base + "&include_all_observations=true&format=csv", headers=auth).text
    rows = list(csv.DictReader(io.StringIO(text)))
    assert rows and {r["period_end"] for r in rows} == {KEPT}


def test_the_export_leaves_the_set_out_before_its_row_limit(db, client, auth):
    _trueblue(db)
    for extra in ("", "&include_ambiguous=true"):
        r = client.get(f"/v1/exports/facts?ciks={TRUEBLUE}&format=json{extra}", headers=auth)
        rows = r.json()["data"]
        assert {x["period_end"] for x in rows} == {KEPT}, extra
        assert len(rows) == int(r.headers["X-Export-Rows"]) == 3
    r = client.get(f"/v1/exports/facts?ciks={TRUEBLUE}&format=json&limit=3", headers=auth)
    assert r.headers["X-Export-Truncated"] == "false"  # all 3 sendable rows, none cut
    assert [x["period_end"] for x in r.json()["data"]] == [KEPT] * 3
    r = client.get(f"/v1/exports/facts?ciks={TRUEBLUE}&format=csv", headers=auth)
    rows = list(csv.DictReader(io.StringIO(r.text)))
    assert len(rows) == 3 and {x["period_end"] for x in rows} == {KEPT}


def test_hca_annual_is_left_out_and_its_quarterly_set_stays(db, client, auth):
    end = date(2010, 12, 31)
    rows = [*facts(HCA, HCA_10K, "2012-02-28", {A: "23852000000", E: "11926000000"}, "annual",
                   end, "10-K"),
            *facts(HCA, "0001193125-11-124000", "2011-05-10",
                   {A: "23852000000", E: "-11926000000"}, "quarterly", end, "10-Q")]  # fmt: skip
    _store(db, HCA, "HCA Healthcare, Inc.", rows, fye="1231")
    r = client.get(f"/v1/exports/facts?ciks={HCA}&format=json", headers=auth)
    assert {(x["metric"], x["period_class"]) for x in r.json()["data"]} == {
        (A, "quarterly"), (E, "quarterly")}  # fmt: skip
    _, ends = _ends(client, auth, f"/v1/companies/{HCA}/facts?period=all&form_type=10-K")
    assert ends == []
    _, ends = _ends(client, auth, f"/v1/companies/{HCA}/facts?period=all"
                                  "&include_all_observations=true")  # fmt: skip
    assert len(ends) == 2 and set(ends) == {(A, "2010-12-31"), (E, "2010-12-31")}  # the 10-Q's
