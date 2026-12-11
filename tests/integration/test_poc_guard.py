"""SEC-01 L-1: in production the design prototypes are 404 under every spelling of /poc/, not
only the canonical one (a doubled slash or an encoded one reached the static files)."""

from __future__ import annotations

import asyncio

# production settings from the test ones: the suite runs SEC at rate 0, which production
# refuses (P5)
PROD = {"app_env": "production", "sec_max_requests_per_second": 4.0}

SPELLINGS = ("/poc/themes/", "//poc/themes/", "/%2Fpoc/themes/", "/%252Fpoc/themes/",
             "/./poc/themes/", "/x/../poc/themes/", "/POC/themes/", "///poc/poc.css")  # fmt: skip


def _status(app, raw: str) -> int:
    """One GET straight through ASGI, so the path reaches the app exactly as a client sent it
    (an HTTP client would normalise "//poc" or "/./poc" first)."""
    from urllib.parse import unquote

    messages: list[dict] = []
    scope = {"type": "http", "asgi": {"version": "3.0"}, "http_version": "1.1", "method": "GET",
             "scheme": "http", "path": unquote(raw), "raw_path": raw.encode(), "query_string": b"",
             "headers": [(b"host", b"testserver")], "client": ("203.0.113.9", 1),
             "server": ("testserver", 80), "root_path": ""}  # fmt: skip
    sent = False

    async def receive():
        nonlocal sent
        if not sent:
            sent = True
            return {"type": "http.request", "body": b"", "more_body": False}
        await asyncio.sleep(3600)

    async def send(message):
        messages.append(message)

    asyncio.run(app(scope, receive, send))
    return next(m["status"] for m in messages if m["type"] == "http.response.start")


def test_production_refuses_every_spelling_of_the_prototypes(settings):
    from app.main import create_app

    prod = settings.model_copy(update={
        **PROD, "stats_refresh_seconds": 0, "admin_token": "a" * 32,
        "public_base_url": "https://provenance.example"})  # fmt: skip
    app = create_app(prod)
    assert {raw: _status(app, raw) for raw in SPELLINGS} == {raw: 404 for raw in SPELLINGS}
    assert _status(app, "/") == 200  # the site itself is served


def test_development_still_serves_the_prototypes(settings):
    from app.main import create_app

    dev = create_app(settings.model_copy(update={"stats_refresh_seconds": 0}))
    assert _status(dev, "/poc/themes/") == 200
