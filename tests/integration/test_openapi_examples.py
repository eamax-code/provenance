"""DX-4 phase 4: the OpenAPI document's examples, enums, tags, schema names and version.

Examples are real responses (scripts/gen_openapi_examples.py), shortened, one per documented
route except a user's own data (watchlists, chat sessions); each validates against its model
here (PM 6 Dec: never a synthetic sample)."""

from __future__ import annotations

import json
import re

from pydantic import TypeAdapter

from app.schemas.examples import load as load_examples
from tests.integration import _documented_check as check

PRIVATE = ("/v1/watchlists", "/v1/chat/")
NEVER = re.compile(r"data\.sec\.gov|first_detected_at|source_updated_at|fetched_at|\bcusip\b",
                   re.I)  # fmt: skip


def _spec(client):
    return client.app.openapi()


def test_every_documented_route_has_a_real_example_that_validates(client):
    documented = check.documented_routes(client.app)
    examples = load_examples()
    public = {p for p in documented if not p.startswith(PRIVATE)}
    assert sorted(public - set(examples)) == []  # every documented route but a user's own data
    assert not [p for p in examples if p.startswith(PRIVATE)]
    for path, example in examples.items():
        TypeAdapter(documented[path]).validate_python(example)  # forbid: a stale key fails
        assert not NEVER.search(json.dumps(example)), path
        op = _spec(client)["paths"][path]["get"]
        assert op["responses"]["200"]["content"]["application/json"]["example"] == example


def _short(v, path: str) -> None:
    if isinstance(v, list):
        assert len(v) <= 1, path  # a list keeps its first item
        for x in v:
            _short(x, path)
    elif isinstance(v, dict):
        for x in v.values():
            _short(x, path)
    elif isinstance(v, str):
        assert len(v) <= 241, path  # a long text keeps its first 240 characters


def test_examples_are_shortened_real_responses():
    for path, example in load_examples().items():
        text = json.dumps(example)
        assert '"string"' not in text and len(text) < 25_000, path  # no placeholder, kept short
        _short(example, path)


def test_fixed_values_are_enums_and_the_route_keeps_its_own_message(client, auth, ingested_aapl):
    from app.services.fact_normalizer import SUPPORTED_METRICS
    from app.services.ratios import DERIVED_METRICS

    def enum(path, name):
        p = next(x for x in _spec(client)["paths"][path]["get"]["parameters"]
                 if x["name"] == name)  # fmt: skip
        return (p["schema"].get("anyOf") or [p["schema"]])[0].get("enum")

    assert enum("/v1/companies/{cik}/facts", "metric") == [*SUPPORTED_METRICS, *DERIVED_METRICS]
    assert enum("/v1/exports/facts", "metric") == list(SUPPORTED_METRICS)
    assert enum("/v1/companies/{cik}/facts", "period") == ["annual", "quarterly", "all"]
    assert enum("/v1/companies/{cik}/statements/{statement}", "statement") == [
        "income", "balance", "cash_flow"]  # fmt: skip
    assert enum("/v1/ipos", "kind") == ["ipo", "spin_off"]
    r = client.get("/v1/companies/320193/facts", params={"metric": "revenu"}, headers=auth)
    assert r.status_code == 422 and "metric must be one of" in r.json()["error"]["message"]


def test_tags_are_described_and_schema_names_are_plain(client):
    spec = _spec(client)
    declared = {t["name"]: t["description"] for t in spec["tags"]}
    used = {t for item in spec["paths"].values() for op in item.values()
            for t in op.get("tags", [])}  # fmt: skip
    assert used <= set(declared) and all(len(d) > 20 for d in declared.values())
    assert [n for n in spec["components"]["schemas"] if "__" in n] == []


def test_the_version_is_the_apps_everywhere(client, settings):
    assert _spec(client)["info"]["version"] == settings.app_version != "0.1.0"
    body = {"jsonrpc": "2.0", "id": 1, "method": "initialize",
            "params": {"protocolVersion": "2025-11-25"}}  # fmt: skip
    init = client.post("/mcp", json=body).json()
    assert init["result"]["serverInfo"]["version"] == settings.app_version


def test_no_text_claims_canada_listings(client):
    """Canada listings are not live (ui check, 6 Dec): no tag, markets operation or MCP text may
    name Canada as covered. The region=canada parameter value is the PM's call, not a claim."""
    from app.api.routes_mcp import INSTRUCTIONS, TOOLS

    spec = _spec(client)
    texts = [t["description"] for t in spec["tags"]]
    texts += [op.get(k) or "" for p, item in spec["paths"].items() if "/markets" in p
              for op in item.values() for k in ("summary", "description")]  # fmt: skip
    tool = TOOLS["listing_events"]
    texts += [INSTRUCTIONS, tool["title"], tool["description"]]
    assert not [t for t in texts if "canada" in t.lower()]


def test_canada_is_accepted_but_never_documented(client, auth):
    """PM 6 Dec: region=canada answers 200 with an empty list and a reader note, and no
    documented enum offers it (OpenAPI, the MCP listing tool, the listing-watch scope)."""
    from app.api.routes_markets import NOTE_NOT_COVERED
    from app.api.routes_mcp import TOOLS
    from app.schemas.watches import ListingWatchCreate

    spec = _spec(client)
    for path in ("/v1/markets/events", "/v1/markets/instruments"):
        p = next(x for x in spec["paths"][path]["get"]["parameters"] if x["name"] == "region")
        assert (p["schema"].get("anyOf") or [p["schema"]])[0]["enum"] == ["europe", "uk"], path
        assert "canada" not in json.dumps(p)
        r = client.get(path, params={"region": "canada"}, headers=auth)
        assert r.status_code == 200 and r.json()["data"] == [], path
        assert NOTE_NOT_COVERED in r.json()["notes"], path
        assert client.get(path, params={"region": "europe"}, headers=auth).status_code == 200
        bad = client.get(path, params={"region": "mars"}, headers=auth)
        assert bad.status_code == 422 and bad.json()["error"]["param"] == "region"
    assert TOOLS["listing_events"]["schema"]["properties"]["region"]["enum"] == ["europe", "uk"]
    scope = ListingWatchCreate.model_fields["scope_value"].description
    assert "canada" not in scope.lower()


def _versions(v) -> list[str]:
    if isinstance(v, dict):
        own = [v["version"]] if isinstance(v.get("version"), str) and "name" in v else []
        return own + [x for k, val in v.items() for x in _versions(val)]
    if isinstance(v, list):
        return [x for val in v for x in _versions(val)]
    return []


def test_no_example_carries_an_old_service_version(settings):
    """An example frozen before a version bump would show the old version on /docs/ (ui, 6 Dec):
    regenerate it (scripts/gen_openapi_examples.py --only <route>) when the version moves."""
    found = {p: _versions(e) for p, e in load_examples().items() if _versions(e)}
    assert found  # /v1/stats carries service.version
    assert all(v == settings.app_version for vs in found.values() for v in vs), found
