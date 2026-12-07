"""UX P1-17: /v1/facts/screen?columns= gives each row its extra metrics for the same company in
one request, each cell exactly the row that metric's own screen gives that company."""

from __future__ import annotations

from app.services import marts

URL = "/v1/facts/screen"
CELL = ("value", "unit", "period_end", "accession_number", "source_url", "filed_date")


def _ingest_both(db, sec_client):
    from app.services.ingestion import ingest_company

    ingest_company(db, sec_client, "320193")
    ingest_company(db, sec_client, "789019")


def _check(client, auth, params, cols):
    main = client.get(URL, params={**params, "columns": ",".join(cols)}, headers=auth)
    assert main.status_code == 200, main.text
    rows = main.json()["data"]
    assert rows and all(set(r["columns"]) == set(cols) for r in rows)
    for c in cols:  # the same cell as that metric's own screen for the company
        own = {r["cik"]: r for r in client.get(URL, params={**params, "metric": c, "limit": 200},
                                               headers=auth).json()["data"]}  # fmt: skip
        for r in rows:
            cell = r["columns"][c]
            if r["cik"] not in own:
                assert cell is None, (c, r["cik"])
                continue
            assert {k: cell[k] for k in CELL} == {k: own[r["cik"]][k] for k in CELL}, (c, r["cik"])
    return rows


def test_columns_match_each_metrics_own_screen_on_every_path(client, auth, db, sec_client):
    _ingest_both(db, sec_client)
    base = {"metric": "total_assets", "year": 2024}
    # operating_income: both companies have it (so no cell may be dropped); operating_margin is
    # derived; revenue and net_income: Apple only in the fixtures
    cols = ["operating_income", "revenue", "net_income", "operating_margin"]
    facts_rows = _check(client, auth, base, cols)  # every observation (no marts yet)
    assert len(facts_rows) == 2 and all(r["columns"]["operating_income"] for r in facts_rows)
    margins = [r["columns"]["operating_margin"] for r in facts_rows]
    assert any(m and m["derived"] for m in margins)
    marts.build_financial_marts(db)
    mart_rows = _check(client, auth, base, cols)  # the companies mart
    pick = lambda rows: [(r["cik"], {c: (r["columns"][c] or {}).get("value") for c in cols})  # noqa: E731
                         for r in rows]  # fmt: skip
    assert pick(mart_rows) == pick(facts_rows)
    _check(client, auth, {**base, "as_of": "2025-06-30"}, cols)  # point in time
    # a column the main metric already is: left out; and the main row is unchanged
    same = client.get(URL, params={**base, "columns": "total_assets,revenue"}, headers=auth).json()
    assert set(same["data"][0]["columns"]) == {"revenue"}
    plain = client.get(URL, params=base, headers=auth).json()
    assert [r["value"] for r in plain["data"]] == [r["value"] for r in same["data"]]
    assert all(r.get("columns") is None for r in plain["data"])


def test_columns_errors(client, auth, db, sec_client):
    _ingest_both(db, sec_client)
    base = {"metric": "revenue", "year": 2024}
    for cols in ("ebitda", "revenue,net_income,total_assets,eps_diluted,cash,total_liabilities"):
        r = client.get(URL, params={**base, "columns": cols}, headers=auth)
        assert r.status_code == 422 and r.json()["error"]["param"] == "columns", cols
