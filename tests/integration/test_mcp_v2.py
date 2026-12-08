"""AV-15 MCP v2: toolsets with a small default list, `company` as a CIK, ticker, ISIN or LEI with
resolved_from, and structuredContent that matches each tool's outputSchema and its route's
documented (DX-4) model."""

from __future__ import annotations

import json

import pytest

from app.api import routes_mcp
from app.api.routes_mcp import TOOLS, TOOLSETS
from tests.integration.test_ownership_13f import loaded_13f  # noqa: F401 - a fixture

# one call per tool; every tool is here (asserted below)
CALLS = {
    "search_companies": {"query": "apple"},
    "company_profile": {"company": "320193"},
    "company_overview": {"company": "aapl"},
    "get_figures": {"company": "320193", "metric": "revenue"},
    "company_connections": {"company": "320193"},
    "insider_transactions": {"company": "320193"},
    "institutional_ownership": {"company": "320193"},
    "company_fund_holders": {"company": "320193"},
    "company_statements": {"company": "320193", "statement": "income"},
    "company_dividends": {"company": "320193"},
    "company_activists": {"company": "320193"},
    "company_fails_to_deliver": {"company": "320193"},
    "activist_stakes": {},
    "company_timeline": {"company": "320193"},
    "executive_pay": {"company": "320193"},
    "insider_plans": {"company": "320193"},
    "filing_changes": {"company": "320193"},
    "filing_section": {"accession": "0000320193-23-000106", "item": "1A"},
    "company_calendar": {"company": "320193"},
    "corporate_tree": {"company": "320193"},
    "comment_letters": {"company": "320193"},
    "private_raises": {},
    "company_segments": {"company": "320193"},
    "companies_going_public": {},
    "list_filings": {"company": "320193"},
    "rank_companies": {"metric": "revenue", "year": 2023},
    "screen_insider_trades": {},
    "search_managers": {"query": "capital"},
    "manager_portfolio": {"cik": "1001"},  # a manager in the 13F fixture
    "fund_activity": {},
    "search_filings": {"query": "iphone"},
    "recent_events": {},
    "listing_events": {},
    "company_earnings": {"company": "320193"},
    "company_shares": {"company": "320193"},
    "company_splits": {"company": "320193"},
    "market_calendar": {"from": "2023-10-01", "to": "2023-12-31"},
    "company_form25": {"company": "320193"},
}
_PY = {"string": str, "integer": int, "number": (int, float), "boolean": bool,
       "array": list, "object": dict, "null": type(None)}  # fmt: skip


def rpc(client, method, params=None, path="/mcp", headers=None):
    body = {"jsonrpc": "2.0", "id": 1, "method": method}
    if params is not None:
        body["params"] = params
    r = client.post(path, json=body, headers=headers or {})
    assert r.status_code == 200, r.text
    return r.json()["result"]


def conforms(value: dict, schema: dict) -> list[str]:
    """What in a result breaks its compact outputSchema: a field the schema does not name (the
    models forbid extra fields), or a field of another JSON type."""
    props = schema["properties"]
    bad = []
    for k, v in value.items():
        if k == "truncated":
            continue
        if k not in props:
            if not schema.get("additionalProperties"):
                bad.append(f"{k}: not in outputSchema")
            continue
        want = props[k].get("type")
        if want is None:
            continue
        types = want if isinstance(want, list) else [want]
        ok = any(isinstance(v, _PY[t]) and not (t in ("integer", "number") and isinstance(v, bool))
                 for t in types)  # fmt: skip
        if not ok:
            bad.append(f"{k}: {type(v).__name__} is not {want}")
    return bad


def validates(models, body) -> bool:
    """The body (without the MCP's resolved_from) is one of the route's documented models."""
    plain = {k: v for k, v in body.items() if k != "resolved_from"}
    errors = []
    for model in models:
        try:
            model.model_validate(plain)
            return True
        except Exception as exc:  # noqa: BLE001 - reported below
            errors.append(exc)
    raise AssertionError(errors)


def test_every_tool_is_in_one_toolset_and_called_here():
    listed = [n for _, (_, names) in TOOLSETS.items() for n in names]
    assert sorted(listed) == sorted(TOOLS) and len(listed) == len(set(listed))
    assert set(CALLS) == set(TOOLS)


def test_default_list_is_core_and_small(client):
    tools = rpc(client, "tools/list")["tools"]
    names = [t["name"] for t in tools]
    assert names == [*TOOLSETS["core"][1], "list_toolsets"]
    size = len(json.dumps({"tools": tools}, separators=(",", ":")))
    # under 3,000 tokens even at 3 characters a token (JSON tokenizes worse than prose, about 4);
    # measured 7,681 characters when AV-15 landed
    assert size <= 9000, size
    every = rpc(client, "tools/list", path="/mcp?toolsets=all")["tools"]
    assert {t["name"] for t in every} == set(TOOLS) | {"list_toolsets"}
    two = rpc(client, "tools/list", headers={"X-MCP-Toolsets": "events, core"})["tools"]
    assert {t["name"] for t in two} == {*TOOLSETS["core"][1], *TOOLSETS["events"][1],
                                        "list_toolsets"}  # fmt: skip
    unknown = rpc(client, "tools/list", path="/mcp?toolsets=nonsense")["tools"]
    assert [t["name"] for t in unknown] == names  # an unknown name falls back to the default
    for t in every:
        assert t["inputSchema"]["type"] == "object" and t["annotations"]["readOnlyHint"] is True
        assert t["outputSchema"]["type"] == "object" and t["outputSchema"]["properties"], t["name"]


def test_list_toolsets_tool(client):
    res = rpc(client, "tools/call", {"name": "list_toolsets", "arguments": {}},
              path="/mcp?toolsets=core,filings")  # fmt: skip
    body = res["structuredContent"]
    assert res["isError"] is False and json.loads(res["content"][0]["text"]) == body
    assert body["enabled"] == ["core", "filings"]
    assert {t["name"] for t in body["toolsets"]} == set(TOOLSETS)
    assert next(t for t in body["toolsets"] if t["name"] == "ownership")["enabled"] is False


def test_company_takes_a_cik_ticker_or_the_old_cik_argument(client, ingested_aapl):
    def got(args):
        res = rpc(client, "tools/call", {"name": "get_figures", "arguments": args})
        assert res["isError"] is False, res
        return res["structuredContent"]

    by_cik = got({"company": "320193", "metric": "revenue"})
    assert by_cik["resolved_from"] == {"input": "320193", "cik": "0000320193",
                                       "matched_by": "cik"}  # fmt: skip
    by_ticker = got({"company": "AAPL", "metric": "revenue"})
    assert by_ticker["resolved_from"]["matched_by"] == "ticker"
    assert by_ticker["resolved_from"]["cik"] == "0000320193"
    old = got({"cik": "320193", "metric": "revenue"})  # the v1 argument still works
    assert old["resolved_from"]["cik"] == "0000320193"
    assert by_cik["data"] == by_ticker["data"] == old["data"]
    missing = rpc(client, "tools/call", {"name": "get_figures", "arguments": {"metric": "revenue"}})
    assert "company" in json.dumps(missing)


def test_new_tools_are_callable_without_listing_them(client, ingested_aapl):
    for name in ("company_earnings", "company_shares", "company_splits", "company_form25"):
        res = rpc(client, "tools/call", {"name": name, "arguments": {"company": "aapl"}})
        assert res["isError"] is False, (name, res)
        assert res["structuredContent"]["resolved_from"]["matched_by"] == "ticker"


@pytest.mark.parametrize("name", sorted(CALLS))
def test_every_tool_result_matches_its_output_schema(
    client, app, auth, ingested_aapl, items_aapl, request, name
):
    """Each tool's result matches its outputSchema and validates as its route's model; where
    these fixtures hold no data for a tool (an error result), its route's documented example (a
    real response, DX-4) is checked the same way."""
    schema = routes_mcp.output_schema(app, name)
    models = routes_mcp.route_models(app, name)
    assert schema and models, name
    if name in ("institutional_ownership", "search_managers", "manager_portfolio", "fund_activity"):
        request.getfixturevalue("loaded_13f")
    res = rpc(client, "tools/call", {"name": name, "arguments": CALLS[name]},
              path="/mcp?toolsets=all", headers=auth)  # fmt: skip
    if res["isError"]:
        assert "structuredContent" not in res
        spec = client.get("/openapi.json").json()
        media = spec["paths"][TOOLS[name]["path"]]["get"]["responses"]["200"]["content"][
            "application/json"]  # fmt: skip
        bodies = [media["example"]] if "example" in media else [
            e["value"] for e in media.get("examples", {}).values()]  # fmt: skip
        assert bodies, (name, res["content"][0]["text"])
    else:
        bodies = [res["structuredContent"]]
        assert json.loads(res["content"][0]["text"]) == bodies[0]
        if TOOLS[name].get("company_arg") and CALLS[name].get("company"):
            assert bodies[0]["resolved_from"]["cik"] == "0000320193"
    for body in bodies:
        assert conforms(body, schema) == [], name
        if "truncated" not in body:
            assert validates(models, body)
