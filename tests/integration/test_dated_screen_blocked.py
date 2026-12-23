"""F-042 (PM and QA, 23 Dec): point-in-time screens of 15 metrics failed QA's dated timing on the
production box (first read over 5 s, or a repeat over 1 s). At launch /v1/facts/screen?as_of=
refuses the metrics DATED_SCREEN_BLOCKED lists (production's value is in deploy/compose.prod.yml),
as the metric or a column, annual or quarterly, and /v1/stats lists them for the site. Empty, the
default, refuses none, so the point-in-time tests elsewhere keep exercising these screens."""

from __future__ import annotations

from pathlib import Path

import yaml

from app.api.routes_screen import AS_OF_UNAVAILABLE
from app.services import ratios
from app.services.fact_normalizer import SUPPORTED_METRICS

COMPOSE = Path(__file__).resolve().parents[2] / "deploy" / "compose.prod.yml"
LAUNCH = {
    "total_assets", "total_liabilities", "stockholders_equity",
    "return_on_assets", "return_on_equity", "debt_to_equity", "book_value_per_share",
    "free_cash_flow", "gross_margin", "net_income", "long_term_debt",
    "operating_margin", "capex", "net_margin", "current_ratio",
}  # fmt: skip


def test_production_blocks_the_launch_list():
    env = yaml.safe_load(COMPOSE.read_text())["services"]["app"]["environment"]
    listed = set(env["DATED_SCREEN_BLOCKED"].split(","))
    assert listed == LAUNCH
    assert listed <= set(SUPPORTED_METRICS) | set(ratios.RATIOS)


def _screen(client, auth, **params):
    q = "&".join(f"{k}={v}" for k, v in {"year": 2024, "include_inactive": "true",
                                           **params}.items())  # fmt: skip
    return client.get(f"/v1/facts/screen?{q}", headers=auth)


def test_a_listed_metric_is_refused_with_as_of_and_others_still_work(settings, monkeypatch,
                                                                     client, auth):  # fmt: skip
    monkeypatch.setattr(settings, "dated_screen_blocked", ",".join(sorted(LAUNCH)))
    for params in ({"metric": "book_value_per_share"},
                   {"metric": "stockholders_equity", "period": "quarterly", "quarter": 2},
                   {"metric": "revenue", "columns": "return_on_equity,net_margin"}):  # fmt: skip
        r = _screen(client, auth, as_of="2025-06-30", **params)
        assert r.status_code == 400, (params, r.text)
        err = r.json()["error"]
        assert err["code"] == "as_of_unavailable" and err["message"] == AS_OF_UNAVAILABLE
        assert err["param"] == "as_of" and set(err["metrics"]) <= LAUNCH
    assert _screen(client, auth, metric="revenue", as_of="2025-06-30").status_code == 200
    assert _screen(client, auth, metric="book_value_per_share").status_code == 200  # today's
    # the MCP tool rank_companies asks the same route: the same refusal, as a tool error
    call = {
        "jsonrpc": "2.0",
        "id": 1,
        "method": "tools/call",
        "params": {
            "name": "rank_companies",
            "arguments": {"metric": "total_assets", "year": 2024, "as_of": "2025-06-30"},
        },
    }
    res = client.post("/mcp", json=call, headers=auth).json()["result"]
    assert res["isError"] is True
    assert res["content"][0]["text"] == f"as_of_unavailable: {AS_OF_UNAVAILABLE}"
    stats = client.get("/v1/stats").json()
    assert stats["features"]["dated_screen_blocked"] == sorted(LAUNCH)


def test_by_default_nothing_is_refused(settings, client, auth):
    assert settings.dated_screen_blocked_metrics == frozenset()
    assert (
        _screen(client, auth, metric="book_value_per_share", as_of="2025-06-30").status_code == 200
    )
    assert client.get("/v1/stats").json()["features"]["dated_screen_blocked"] == []
