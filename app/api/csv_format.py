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


def render(rows: list[dict]) -> bytes:
    columns: list[str] = []
    for r in rows:
        columns += [k for k in r if k not in columns]
    buf = io.StringIO()
    w = csv.DictWriter(buf, fieldnames=columns, extrasaction="ignore", lineterminator="\r\n")
    w.writeheader()
    for r in rows:
        w.writerow({k: ("" if v is None else str(v).lower() if isinstance(v, bool) else v)
                    for k, v in r.items()})  # fmt: skip
    return buf.getvalue().encode("utf-8")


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
            out = render(rows)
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
    body = json.dumps({"error": {"code": code, "message": message, "request_id": rid,
                                 **details}}).encode()  # fmt: skip
    await send({"type": "http.response.start", "status": status,
                "headers": keep + [(b"content-type", b"application/json"),
                                   (b"content-length", str(len(body)).encode())]})  # fmt: skip
    await send({"type": "http.response.body", "body": body})
