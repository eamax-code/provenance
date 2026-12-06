"""AV-1: every place an API route takes a company CIK also takes a ticker, an ISIN or an LEI.

Before routing (so before the demo-scope check), the company segment of /v1/companies/{x},
/v1/public/companies/{x} and /v1/public/ipos/{x}, and the ``cik`` and ``ciks`` query parameters,
are resolved to CIKs (app/services/identifiers.py) and the request is rewritten to them. The
response says what was resolved: an ``X-Resolved-CIK`` header and, on a JSON object body, a
top-level ``resolved`` {input, cik, name, matched_by}. An unknown identifier is 404
company_not_found with ``suggestions``; an ambiguous ticker is 409 ambiguous_company with
``candidates``, never a silent pick.
"""

from __future__ import annotations

import json
import re
from datetime import date
from urllib.parse import parse_qsl, urlencode

from starlette.concurrency import run_in_threadpool
from starlette.types import ASGIApp, Message, Receive, Scope, Send

_PATH = re.compile(r"^(/v1/(?:public/)?companies/|/v1/public/ipos/)([^/]+)(/.*)?$")
_NOT_COMPANY = {"search", "pipeline"}  # literal routes in the same position (a test walks them)
_QUERY = ("cik", "ciks")


class CompanyIdentifierMiddleware:
    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http" or not scope["path"].startswith("/v1/"):
            await self.app(scope, receive, send)
            return
        from app.services.identifiers import is_cik, looks_like_identifier

        def needs(x: str) -> bool:
            return bool(x) and not is_cik(x) and looks_like_identifier(x)

        m = _PATH.match(scope["path"])
        segment = m.group(2) if m and m.group(2) not in _NOT_COMPANY else None
        query = parse_qsl(scope.get("query_string", b"").decode("latin-1"), keep_blank_values=True)
        wanted = [segment] if segment and needs(segment) else []
        for k, v in query:
            if k in _QUERY:
                wanted += [x.strip() for x in v.split(",") if needs(x.strip())]
        if not wanted:
            await self.app(scope, receive, send)
            return
        as_of = next((v for k, v in query if k == "as_of"), None)
        outcome = await run_in_threadpool(_resolve_all, wanted, as_of)
        if isinstance(outcome, tuple):  # (status, code, message, details)
            await _error(scope, send, *outcome)
            return
        scope = dict(scope)
        if segment and segment in outcome:
            path = m.group(1) + outcome[segment].cik + (m.group(3) or "")
            scope["path"], scope["raw_path"] = path, path.encode()
            resolved = outcome[segment]
        else:
            resolved = None
        if any(k in _QUERY for k, _ in query):
            query = [(k, ",".join(outcome[x.strip()].cik if x.strip() in outcome else x
                                  for x in v.split(",")) if k in _QUERY else v)
                     for k, v in query]  # fmt: skip
            scope["query_string"] = urlencode(query, safe=",").encode("latin-1")
        state = scope.setdefault("state", {})
        state["resolved"] = [outcome[w].as_dict() for w in dict.fromkeys(wanted)]
        await self.app(scope, receive, _with_resolution(send, resolved))


def _resolve_all(texts: list[str], as_of: str | None):
    from app.db.session import session_factory
    from app.services.identifiers import Unresolved, resolve

    when = None
    if as_of:
        try:
            when = date.fromisoformat(as_of)
        except ValueError:
            when = None  # the route answers the bad date itself
    db = session_factory()()
    try:
        out = {}
        for text in dict.fromkeys(texts):
            try:
                out[text] = resolve(db, text, when)
            except Unresolved as exc:
                if exc.candidates:
                    return (409, "ambiguous_company",
                            f"{text} matches {len(exc.candidates)} companies; use a CIK.",
                            {"candidates": exc.candidates})  # fmt: skip
                return (404, "company_not_found",
                        f"No company here has the identifier {text}.",
                        {"suggestions": exc.suggestions})  # fmt: skip
        return out
    finally:
        db.close()


async def _error(scope: Scope, send: Send, status: int, code: str, message: str, details: dict):
    rid = scope.get("state", {}).get("request_id")
    error = {"code": code, "message": message, "request_id": rid,
             "doc_url": f"/docs/errors/#{code}", **details}  # fmt: skip
    body = json.dumps({"error": error}).encode()
    headers = [(b"content-type", b"application/json"), (b"content-length", str(len(body)).encode())]
    if rid:
        headers.append((b"x-request-id", rid.encode()))
    await send({"type": "http.response.start", "status": status, "headers": headers})
    await send({"type": "http.response.body", "body": body})


def _with_resolution(send: Send, resolved):
    """Adds X-Resolved-CIK and, on a 2xx JSON object body, the top-level ``resolved``."""
    if resolved is None:
        return send
    start: dict = {}
    chunks: list[bytes] = []

    async def wrapped(message: Message) -> None:
        if message["type"] == "http.response.start":
            headers = [(k, v) for k, v in message.get("headers", [])]
            headers.append((b"x-resolved-cik", resolved.cik.encode()))
            ctype = dict(headers).get(b"content-type", b"")
            if 200 <= message["status"] < 300 and ctype.startswith(b"application/json"):
                start.update(message, headers=headers)  # hold the start until the body is known
                return
            await send({**message, "headers": headers})
            return
        if message["type"] == "http.response.body" and start:
            chunks.append(message.get("body", b""))
            if message.get("more_body"):
                return
            body = b"".join(chunks)
            try:
                data = json.loads(body)
            except ValueError:
                data = None
            if isinstance(data, dict) and "resolved" not in data:
                data = {**data, "resolved": resolved.as_dict()}
                body = json.dumps(data, separators=(",", ":"), default=str).encode()
            headers = [(k, v) for k, v in start["headers"] if k.lower() != b"content-length"]
            headers.append((b"content-length", str(len(body)).encode()))
            await send({**start, "headers": headers})
            await send({"type": "http.response.body", "body": body})
            return
        await send(message)

    return wrapped
