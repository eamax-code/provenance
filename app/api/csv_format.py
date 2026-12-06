"""AV-3: any API response that is a table can be had as CSV, with ``format=csv`` or
``Accept: text/csv``, after the demo row cap and with every citation column kept.

The table is the response's list: a statement is written long (one row per cell, so each value
keeps its own filing), anything else from its first list among ``data``, ``rows``, ``hits``,
``items``, ``results``, ``events``, ``positions``. Nested objects flatten with ``__``
(``filing__source_url``). Columns that are never served (``cusip``, ``first_detected_at``,
``source_updated_at``, ``fetched_at``) are dropped whatever an endpoint returns. A response with
no table is 422, never JSON in place of the CSV asked for. Endpoints that write their own CSV
(exports) are passed through.
"""

from __future__ import annotations

import csv
import io
import json
from urllib.parse import parse_qsl

from starlette.types import ASGIApp, Message, Receive, Scope, Send

TABLE_KEYS = ("data", "rows", "hits", "items", "results", "events", "positions")
NEVER_SERVED = {"cusip", "first_detected_at", "source_updated_at", "fetched_at"}
FORMATS = ("json", "csv")


def wants_csv(scope: Scope) -> str | None:
    """Returns "csv", "json", None (not asked), or the bad value given."""
    for k, v in parse_qsl(scope.get("query_string", b"").decode("latin-1")):
        if k == "format":
            return v
    accept = dict(scope.get("headers") or []).get(b"accept", b"").decode("latin-1")
    return "csv" if "text/csv" in accept and "json" not in accept else None


def _flatten(obj, prefix: str = "") -> dict:
    out: dict = {}
    for k, v in obj.items():
        key = f"{prefix}{k}"
        if k in NEVER_SERVED:
            continue
        if isinstance(v, dict):
            out.update(_flatten(v, key + "__"))
        elif isinstance(v, list):
            out[key] = ("; ".join("" if x is None else str(x) for x in v)
                        if all(not isinstance(x, (dict, list)) for x in v)
                        else json.dumps(v, separators=(",", ":"), default=str))  # fmt: skip
        else:
            out[key] = v
    return out


def table(body: dict) -> list[dict] | None:
    rows = body.get("rows")
    if isinstance(rows, list) and rows and all(isinstance(r, dict) and "cells" in r for r in rows):
        out = []  # a statement, long: each cell its own row and its own citation
        for r in rows:
            head = {k: v for k, v in r.items() if k != "cells"}
            for cell in r["cells"] or []:
                if cell is None:
                    continue
                c = dict(cell)
                c["period_label"] = c.pop("column", None)
                out.append(_flatten({**{f"row_{k}" if k in c else k: v for k, v in head.items()},
                                     **c}))  # fmt: skip
        return out
    for key in TABLE_KEYS:
        items = body.get(key)
        if isinstance(items, list):
            return [_flatten(x) if isinstance(x, dict) else {"value": x} for x in items]
    return None


# Columns for untyped list routes, so a CSV has the same header whether or not it has rows and
# whatever nested objects happen to be null (typed routes take theirs from the response model)
COLUMNS = {
    "/v1/activists": [
        "company__cik", "company__name", "company__ticker", "filer__name", "filer__cik",
        "group_size", "kind", "form", "filed_date", "event_date", "amendment_number", "percent",
        "shares", "class_label", "change_pct_points", "accession_number", "source_url",
        "purpose__excerpt", "purpose__truncated", "purpose__form", "purpose__filed_date",
        "purpose__accession_number", "purpose__source_url", "purpose__carried_forward",
        "switched_from_13g__filed_date", "switched_from_13g__form", "switched_from_13g__percent",
        "switched_from_13g__accession_number", "switched_from_13g__source_url",
    ],
}  # fmt: skip
COLUMNS["/v1/companies/{cik}/activists"] = COLUMNS["/v1/activists"]


def _model_columns(model, prefix: str = "") -> list[str]:
    """A Pydantic row model's fields, nested models flattened with __ (NEVER_SERVED left out)."""
    import typing

    from pydantic import BaseModel

    out: list[str] = []
    for name, field in model.model_fields.items():
        if name in NEVER_SERVED:
            continue
        ann = field.annotation
        args = [a for a in typing.get_args(ann) if a is not type(None)]
        inner = args[0] if len(args) == 1 else ann
        if isinstance(inner, type) and issubclass(inner, BaseModel):
            out += _model_columns(inner, f"{prefix}{field.alias or name}__")
        else:
            out.append(f"{prefix}{field.alias or name}")
    return out


def declared_columns(route, body: dict) -> list[str]:
    """The table's columns from the route: its list's item model, else COLUMNS."""
    import typing

    from pydantic import BaseModel

    if route is None:
        return []
    if route.path in COLUMNS:
        return COLUMNS[route.path]
    model = getattr(route, "response_model", None)
    if model is None:  # DX-4: a documented 200 (responses={200: {"model": ...}})
        model = ((getattr(route, "responses", None) or {}).get(200) or {}).get("model")
    members = [m for m in typing.get_args(model) if isinstance(m, type)
               and issubclass(m, BaseModel)]  # fmt: skip
    if members:  # a union (search: full or compact): the member this body is
        keys = set(body) if isinstance(body, dict) else set()
        model = next((m for m in members if keys <= {f.alias or n for n, f in
                                                     m.model_fields.items()}),
                     members[0])  # fmt: skip
    if not (isinstance(model, type) and issubclass(model, BaseModel)):
        return []
    for key in TABLE_KEYS:
        if key in model.model_fields:
            ann = model.model_fields[key].annotation
            item = (typing.get_args(ann) or [None])[0]
            if isinstance(item, type) and issubclass(item, BaseModel):
                return _model_columns(item)
            return []
    return []


_route_cache: dict[int, list] = {}


def route_for(app, path: str):
    """The GET API route a path is for (walked once per app)."""
    routes = _route_cache.get(id(app))
    if routes is None:

        def walk(rs):
            for r in rs:
                sub = getattr(r, "original_router", None) or getattr(r, "app", None)
                if hasattr(r, "methods") and getattr(r, "path", ""):
                    yield r
                elif sub is not None and hasattr(sub, "routes") and not hasattr(r, "methods"):
                    yield from walk(sub.routes)

        routes = [r for r in walk(app.routes) if "GET" in r.methods and r.path.startswith("/v1/")]
        _route_cache[id(app)] = routes
    return next((r for r in routes if r.path_regex.match(path)), None)


def render(rows: list[dict], columns: list[str] | None = None) -> bytes:
    columns = list(columns or [])  # the declared columns first, in their order
    # a nested object that is null in a row ("purpose": null) is not a column of its own when
    # its fields are declared (purpose__excerpt, ...)
    parents = {"__".join(c.split("__")[:i]) for c in columns for i in range(1, c.count("__") + 1)}
    for r in rows:
        columns += [k for k in r if k not in columns and not (k in parents and r[k] in (None, ""))]
    buf = io.StringIO()
    w = csv.DictWriter(buf, fieldnames=columns, extrasaction="ignore", lineterminator="\r\n")
    w.writeheader()
    for r in rows:
        w.writerow({k: _cell(v) for k, v in r.items()})
    return buf.getvalue().encode("utf-8")


def _cell(v):
    """A CSV cell by the value's type: text is guarded against formula injection (a name from a
    filing starting with = + - @ tab or CR); numbers, booleans and nulls never are."""
    from app.services.exports import formula_safe

    if v is None:
        return ""
    if isinstance(v, bool):
        return "true" if v else "false"
    if isinstance(v, str):
        return formula_safe(v)
    return v


def filename(path: str) -> str:
    stem = path.removeprefix("/v1/").strip("/").replace("/", "_") or "data"
    return "".join(ch if ch.isalnum() or ch in "_-." else "-" for ch in stem)[:120] + ".csv"


class CsvFormatMiddleware:
    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http" or not scope["path"].startswith("/v1/"):
            await self.app(scope, receive, send)
            return
        fmt = wants_csv(scope)
        if fmt is not None and fmt not in FORMATS:
            await _json(send, 422, "invalid_parameter", "format must be json or csv.",
                        {"param": "format"})  # fmt: skip
            return
        if fmt != "csv":
            await self.app(scope, receive, send)
            return
        start: dict = {}
        chunks: list[bytes] = []
        passthrough = False

        async def wrapped(message: Message) -> None:
            nonlocal passthrough
            if message["type"] == "http.response.start":
                ctype = dict(message.get("headers", [])).get(b"content-type", b"")
                if ctype.startswith(b"text/csv") or message["status"] >= 300:
                    passthrough = True  # an endpoint's own CSV, or an error as it is
                    await send(message)
                    return
                start.update(message)
                return
            if passthrough:
                await send(message)
                return
            if message["type"] != "http.response.body":
                return
            chunks.append(message.get("body", b""))
            if message.get("more_body"):
                return
            headers = [(k, v) for k, v in start.get("headers", [])
                       if k.lower() not in (b"content-length", b"content-type")]  # fmt: skip
            ctype = dict(start.get("headers", [])).get(b"content-type", b"")
            try:
                body = (
                    json.loads(b"".join(chunks)) if ctype.startswith(b"application/json") else None
                )
            except ValueError:
                body = None
            rows = table(body) if isinstance(body, dict) else None
            if rows is None:
                await _json(send, 422, "csv_not_available",
                            "This endpoint's response is not a table; format=csv is not "
                            "available here.", {"param": "format"}, headers)  # fmt: skip
                return
            app = scope.get("app")
            declared = declared_columns(route_for(app, scope["path"]), body) if app else []
            out = render(rows, declared)
            headers += [(b"content-type", b"text/csv; charset=utf-8"),
                        (b"content-disposition",
                         f'attachment; filename="{filename(scope["path"])}"'.encode()),
                        (b"content-length", str(len(out)).encode())]  # fmt: skip
            await send({**start, "headers": headers})
            await send({"type": "http.response.body", "body": out})

        await self.app(scope, receive, wrapped)


async def _json(send: Send, status: int, code: str, message: str, details: dict,
                headers: list | None = None) -> None:  # fmt: skip
    keep = [(k, v) for k, v in (headers or []) if k.lower() == b"x-request-id"]
    rid = keep[0][1].decode() if keep else None
    error = {"code": code, "message": message, "request_id": rid,
             "doc_url": f"/docs/errors/#{code}", **details}  # fmt: skip
    body = json.dumps({"error": error}).encode()
    await send({"type": "http.response.start", "status": status,
                "headers": keep + [(b"content-type", b"application/json"),
                                   (b"content-length", str(len(body)).encode())]})  # fmt: skip
    await send({"type": "http.response.body", "body": body})
