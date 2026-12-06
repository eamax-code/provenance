"""DX-4: every 200 JSON response a test gets from a route with a documented model is validated
against that model, in every test of the suite (installed by tests/integration/conftest.py). The
routes validated are recorded; test_zz_documented_coverage.py, which runs last, fails when a
documented route was never validated (PM 6 Dec: no route without a real sample). Every /v1 JSON
response is also checked for source objects carrying a publication or read timestamp."""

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
            probe = path.replace("{cik}", "0000320193").replace(
                "{accession}", "0000320193-24-000123"
            )
            route = route_for(app, probe.replace("{", "").replace("}", ""))
            if route is not None and route.path == path and documented_model(route) is not None:
                out[path] = documented_model(route)
    return out


@cache
def _adapter(model) -> TypeAdapter:
    return TypeAdapter(model)


# PM 6 Dec: a source object cites the document or data set, never when the SEC published it or
# when this service read it (fund holders and fails-to-deliver give {file, dataset})
SOURCE_KEYS_NEVER = {"published", "published_at", "fetched_at", "first_detected_at",
                     "source_updated_at"}  # fmt: skip


def source_keys_never(body, where: str = "") -> list[str]:
    """Paths of banned keys inside any "source" or "sources" object of a response."""
    out = []
    if isinstance(body, dict):
        for k, v in body.items():
            if k in ("source", "sources"):
                for obj in v if isinstance(v, list) else [v]:
                    if isinstance(obj, dict):
                        out += [f"{where}{k}.{x}" for x in obj if x in SOURCE_KEYS_NEVER]
            out += source_keys_never(v, f"{where}{k}.")
    elif isinstance(body, list):
        for i, v in enumerate(body):
            out += source_keys_never(v, f"{where}[{i}].")
    return out


def _request(self, method, url, *args, **kwargs):
    r = _original(self, method, url, *args, **kwargs)
    if method.upper() != "GET" or r.status_code != 200:
        return r
    if "application/json" not in r.headers.get("content-type", ""):
        return r
    path = r.request.url.path
    if not path.startswith("/v1/"):
        return r
    banned = source_keys_never(r.json())
    if banned:
        raise AssertionError(f"{path}: a source object carries {banned[:5]}")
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
