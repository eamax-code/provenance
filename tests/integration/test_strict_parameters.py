"""AV-2: every API route refuses a query parameter it does not take (422 unknown_parameter with
the accepted list), so a typo, or format=csv where there is no CSV, never returns other data."""

from __future__ import annotations

import re

SAMPLES = {"cik": "320193", "accession": "0000320193-24-000123", "statement": "income",
           "item": "1A", "isin": "DE0007164600", "lei": "8I5DZWZKVSZI1NUHU748", "mic": "XETR",
           "metric": "revenue", "kind": "x", "type": "x"}  # fmt: skip
UUID = "00000000-0000-0000-0000-000000000001"


def _routes(app):
    def walk(routes):
        for r in routes:
            sub = getattr(r, "original_router", None) or getattr(r, "app", None)
            if hasattr(r, "methods") and getattr(r, "path", ""):
                yield r
            elif sub is not None and hasattr(sub, "routes") and not hasattr(r, "methods"):
                yield from walk(sub.routes)

    return [r for r in walk(app.routes) if r.path.startswith("/v1/") and "GET" in r.methods]


def _url(path: str) -> str:
    def fill(m):
        name = m.group(1)
        return SAMPLES.get(name, UUID if name.endswith("id") else "x")

    return re.sub(r"\{(\w+)(?::\w+)?\}", fill, path)


def _declared(route) -> set[str]:
    def names(d):
        own = {p.alias for p in d.query_params}
        return own.union(*(names(s) for s in d.dependencies)) if d.dependencies else own

    return names(route.dependant)


def test_every_api_route_refuses_an_unknown_parameter(client, auth):
    routes = _routes(client.app)
    assert len(routes) > 80
    missed = []
    for route in routes:
        params = {"zz_not_a_parameter": "1"}
        if "format" not in _declared(route):
            params["format"] = "csv"  # never JSON in its place
        r = client.get(_url(route.path), params=params, headers=auth)
        body = r.json() if r.headers.get("content-type", "").startswith("application/json") else {}
        code = (body.get("error") or {}).get("code")
        if r.status_code != 422 or code != "unknown_parameter":
            missed.append((route.path, r.status_code, code))
        else:
            msg = body["error"]["message"]
            assert "zz_not_a_parameter" in msg and "Accepted:" in msg, route.path
    assert not missed, missed


def test_the_demo_key_in_a_browser_url_is_always_accepted(client, ingested_aapl, settings):
    settings.public_showcase_ciks = "320193"
    r = client.get("/v1/companies/320193/facts", params={"metric": "revenue", "api_key": "demo"})
    assert r.status_code == 200
