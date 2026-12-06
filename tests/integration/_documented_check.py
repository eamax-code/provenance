"""DX-4: every 200 JSON response a test gets from a route with a documented model is validated
against that model, in every test of the suite (installed by tests/integration/conftest.py). The
routes validated are recorded; test_zz_documented_coverage.py, which runs last, fails when a
documented route was never validated (PM 6 Dec: no route without a real sample)."""

from __future__ import annotations

from functools import cache

from fastapi.testclient import TestClient
from pydantic import TypeAdapter, ValidationError

VALIDATED: set[str] = set()
_original = TestClient.request


def documented_model(route):
    """The model a route documents for its 200 (responses={200: {"model": ...}}), else None."""
    return ((getattr(route, "responses", None) or {}).get(200) or {}).get("model")


def documented_routes(app) -> dict[str, object]:
    from app.api.csv_format import route_for

    out = {}
    for path, item in app.openapi()["paths"].items():
        if "get" in item and path.startswith("/v1/"):
            probe = path.replace("{cik}", "0000320193").replace("{accession}",
                                                                 "0000320193-24-000123")
            route = route_for(app, probe.replace("{", "").replace("}", ""))
            if route is not None and route.path == path and documented_model(route) is not None:
                out[path] = documented_model(route)
    return out


@cache
def _adapter(model) -> TypeAdapter:
    return TypeAdapter(model)


def _request(self, method, url, *args, **kwargs):
    r = _original(self, method, url, *args, **kwargs)
    if method.upper() != "GET" or r.status_code != 200:
        return r
    if "application/json" not in r.headers.get("content-type", ""):
        return r
    path = r.request.url.path
    if not path.startswith("/v1/"):
        return r
    from app.api.csv_format import route_for

    route = route_for(self.app, path)
    model = documented_model(route) if route is not None else None
    if model is None:
        return r
    try:
        _adapter(model).validate_python(r.json())
    except ValidationError as e:
        raise AssertionError(f"{route.path} does not match its documented model:\n{e}") from None
    VALIDATED.add(route.path)
    return r


def install() -> None:
    TestClient.request = _request
