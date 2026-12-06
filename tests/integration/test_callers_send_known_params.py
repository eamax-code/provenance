"""AV-2 follow-up: every caller we ship sends only parameters its route takes, so the app-wide
unknown-parameter check (422) breaks none of them: the MCP tools, the Python SDK, and every
/v1/...?... URL written in llms.txt, the site's docs, the examples, the Sheets functions and the
contracts."""

from __future__ import annotations

import re
import sys
from pathlib import Path

import pytest

from app.api.dependencies import ALWAYS_ACCEPTED
from tests.integration.test_strict_parameters import _declared, _routes, _url

ROOT = Path(__file__).resolve().parents[2]


def _unknown(r) -> bool:
    if r.status_code != 422 or not r.headers.get("content-type", "").startswith("application/"):
        return False
    return (r.json().get("error") or {}).get("code") == "unknown_parameter"


def test_every_mcp_tool_forwards_only_parameters_its_route_takes(client, auth):
    from app.api.routes_mcp import TOOLS

    bad = []
    for name, tool in TOOLS.items():
        path = tool.get("path")
        if not path:
            continue
        url = _url(path.replace("{statement}", "income"))
        params = {**{api: "1" for api in tool["params"].values()}, **(tool.get("fixed") or {})}
        r = client.get(url, params=params, headers=auth)
        if _unknown(r):
            bad.append((name, r.json()["error"]["message"]))
    assert not bad, bad


def test_the_python_sdk_sends_only_known_parameters(client, auth, ingested_aapl):
    sys.path.insert(0, str(ROOT / "clients" / "python" / "src"))
    try:
        from provenance_client import Client
    finally:
        sys.path.pop(0)
    key = auth["X-API-Key"]
    sdk = Client(base_url="http://testserver", api_key=key, http=client)
    calls = {
        "search": lambda: sdk.search("apple"),
        "companies": lambda: list(sdk.companies(max_rows=3)),
        "company": lambda: sdk.company("320193"),
        "filings": lambda: list(sdk.filings("320193", form_type="10-K", since="2020-01-01")),
        "facts": lambda: sdk.facts("320193", "revenue", as_of="2024-12-31", include_derived=True,
                                   include_all_observations=True),
        "screen": lambda: sdk.screen("revenue", 2024, as_of="2025-06-30", max_rows=3),
        "listing_events": lambda: list(sdk.listing_events(max_rows=2)),
        "events_page": lambda: sdk.events_page(),
    }  # fmt: skip
    bad = []
    for name, call in calls.items():
        try:
            call()
        except Exception as exc:  # noqa: BLE001 - only an unknown parameter fails this test
            if "unknown_parameter" in str(exc) or "Unknown query parameter" in str(exc):
                bad.append((name, str(exc)[:200]))
    assert not bad, bad


_DOC_FILES = [ROOT / "site" / "llms.txt", ROOT / "README.md", *ROOT.glob("examples/*.*"),
              *ROOT.glob("clients/sheets/*.gs"), *ROOT.glob("docs/contracts/*.md"),
              *ROOT.glob("docs/api-examples/*"), *ROOT.glob("site/docs/**/*.html"),
              *ROOT.glob("site/docs/**/*.js"), *ROOT.glob("site/developers/**/*.html")]  # fmt: skip
_URL = re.compile(r"(/v1/[A-Za-z0-9_./{}:\-]+)\?([^\s\"'`<>)\]]+)")


def _written_urls():
    for f in _DOC_FILES:
        if not f.is_file():
            continue
        for n, line in enumerate(f.read_text("utf-8", errors="replace").splitlines(), 1):
            for m in _URL.finditer(line):
                names = {p.split("=", 1)[0] for p in re.split(r"&(?:amp;)?", m.group(2)) if p}
                names = {x for x in names if re.fullmatch(r"[a-z_][a-z0-9_]*", x)}
                yield f"{f.relative_to(ROOT)}:{n}", m.group(1).rstrip("."), names


def test_every_written_api_url_uses_parameters_its_route_takes(client):
    from app.api import routes_nonprofits

    # routes behind a flag that is off by default (NONPROFITS_ENABLED) are documented too
    routes = [*_routes(client.app), *routes_nonprofits.router.routes]
    bad, unmatched, checked = [], [], 0
    for where, path, names in _written_urls():
        route = next((r for r in routes if r.path_regex.match(path)), None)
        if route is None:
            unmatched.append((where, path))
            continue
        extra = names - _declared(route) - ALWAYS_ACCEPTED
        if extra:
            bad.append((where, path, sorted(extra)))
        checked += 1
    assert checked >= 20
    assert not bad, bad
    # a written URL that matches no route at all is reported too (a renamed or removed endpoint)
    assert not unmatched, unmatched


@pytest.mark.parametrize("bad_param", ["limt", "typ"])
def test_the_scan_catches_a_typo(client, bad_param):
    """The gate's own check: a misspelled parameter on a real route is found."""
    route = next(r for r in _routes(client.app) if r.path == "/v1/companies/search")
    assert bad_param not in _declared(route) | ALWAYS_ACCEPTED


def _how_claims():
    """Each {"endpoint": ..., "parameters": {...}} literal chat answers show ("how I got
    this"), with the parameter names it writes."""
    import ast

    for rel in ("app/services/conversation.py", "app/services/chat_intents.py",
                "app/api/routes_chat.py"):  # fmt: skip
        tree = ast.parse((ROOT / rel).read_text("utf-8"))
        for node in ast.walk(tree):
            if not isinstance(node, ast.Dict):
                continue
            keys = {k.value: v for k, v in zip(node.keys, node.values, strict=True)
                    if isinstance(k, ast.Constant)}  # fmt: skip
            if "endpoint" not in keys or "parameters" not in keys:
                continue
            ep = keys["endpoint"]
            if isinstance(ep, ast.Constant):
                path = ep.value
            elif isinstance(ep, ast.JoinedStr):
                path = "".join(v.value if isinstance(v, ast.Constant) else "1" for v in ep.values)
            else:
                continue
            params = keys["parameters"]
            literal = params if isinstance(params, ast.Dict) else next(
                (n for n in ast.walk(params) if isinstance(n, ast.Dict)), None)  # fmt: skip
            names = {k.value for k in (literal.keys if literal else [])
                     if isinstance(k, ast.Constant)}  # fmt: skip
            yield f"{rel}:{node.lineno}", path, names


def test_chat_how_claims_name_parameters_their_route_takes(client):
    from app.services.chat_intents import HOW

    routes = _routes(client.app)
    bad, checked = [], 0
    claims = []
    for where, path, names in _how_claims():
        if path == "/v1/companies/1/1":  # f"/v1/companies/{cik}/{HOW[intent]}": each one
            claims += [(where, f"/v1/companies/1/{v}", names) for v in sorted(set(HOW.values()))]
        else:
            claims.append((where, path, names))
    for where, path, names in claims:
        route = next((r for r in routes if r.path_regex.match(path)), None)
        if route is None:
            bad.append((where, path, "no route"))
            continue
        extra = names - _declared(route) - ALWAYS_ACCEPTED
        if extra:
            bad.append((where, path, sorted(extra)))
        checked += 1
    assert checked >= 10 and not bad, bad
