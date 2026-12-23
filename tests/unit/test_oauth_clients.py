"""OAuth client metadata (CIMD) under the SSRF rules, redirect URI policy, and scopes per plan.
Name resolution is faked; no request leaves the process."""

from __future__ import annotations

import json
import socket

import httpx
import pytest

from app.core.ssrf import ResolvedTarget
from app.services.oauth import tokens as T
from app.services.oauth.clients import (
    CimdFetcher,
    ClientInvalid,
    check_cimd_url,
    check_redirect_uri,
    redirect_matches,
    validate_metadata,
)

URL = "https://client.example/oauth/client.json"


@pytest.mark.parametrize(
    "url",
    [
        "http://client.example/c.json",  # not https
        "https://client.example",  # no path
        "https://client.example/",
        "https://127.0.0.1/c.json",  # an address, not a name
        "https://93.184.216.34/c.json",  # even a public one
        "https://[::1]/c.json",
        "https://2130706433/c.json",  # 127.0.0.1 spelled as a number
        "https://localhost/c.json",
        "https://metadata.google.internal/c.json",
        "https://host.local/c.json",
        "https://user:pw@client.example/c.json",
        "https://client.example:8443/c.json",
        "https://client.example/c.json#frag",
        "https://client.example/a/../c.json",
        "https://client.example/" + "a" * 2100,
    ],
)
def test_client_id_urls_that_are_refused(url):
    with pytest.raises(ClientInvalid):
        check_cimd_url(url)


DOC = {"client_id": URL, "redirect_uris": ["https://a.example/cb"]}
JSON = {"Content-Type": "application/json"}


async def test_a_name_that_resolves_inside_is_refused(monkeypatch):
    """The real resolver: every address the name resolves to must be public."""

    real = socket.getaddrinfo

    def fake(host, port, *a, **k):
        if k.get("flags", 0) & socket.AI_NUMERICHOST:
            return real(host, port, *a, **k)  # the syntax checks: a name is not a number
        return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("10.0.0.7", port))]

    reached = []

    def answer(request):
        reached.append(request)
        return httpx.Response(200, json=DOC, headers=JSON)

    monkeypatch.setattr(socket, "getaddrinfo", fake)
    with pytest.raises(ClientInvalid, match="not allowed"):
        await CimdFetcher(httpx.AsyncClient(transport=httpx.MockTransport(answer))).fetch(URL)
    assert reached == []  # refused before any connection


def _fetcher(handler, **kw):
    return CimdFetcher(
        httpx.AsyncClient(transport=httpx.MockTransport(handler)),
        lambda url: ResolvedTarget("client.example", 443, ("93.184.216.34",)),
        **kw,
    )


async def test_the_fetch_goes_to_the_checked_address_and_reads_at_most_5_kb():
    seen = []

    def ok(request):
        seen.append(request)
        return httpx.Response(200, json=DOC, headers=JSON)

    assert (await _fetcher(ok).fetch(URL))["client_id"] == URL
    assert seen[0].url.host == "93.184.216.34" and seen[0].headers["host"] == "client.example"
    assert seen[0].extensions["sni_hostname"] == "client.example"
    big = json.dumps({**DOC, "client_name": "x" * 6000}).encode()

    def redirect(request):  # a redirect to a document that would be accepted if followed
        if request.url.path == "/oauth/client.json":
            return httpx.Response(
                302, json=DOC, headers={"Location": "https://93.184.216.34/ok.json"}
            )
        return httpx.Response(200, json=DOC, headers=JSON)

    def timeout(request):
        raise httpx.ReadTimeout("slow", request=request)

    for handler in (
        lambda r: httpx.Response(200, content=big, headers=JSON),
        redirect,
        lambda r: httpx.Response(200, content=b"<html>", headers={"Content-Type": "text/html"}),
        lambda r: httpx.Response(200, content=b"not json", headers=JSON),
        timeout,
    ):
        with pytest.raises(ClientInvalid):
            await _fetcher(handler).fetch(URL)


async def test_one_deadline_for_the_whole_fetch_even_a_slow_drip():
    """QA F-016: the 5 s was per read; a server sending a byte at a time held the fetch."""
    import asyncio
    import time

    async def drip():
        yield b'{"client_id": '
        for _ in range(100):
            await asyncio.sleep(0.05)  # each read well inside any per-read timeout
            yield b" "

    def handler(request):
        return httpx.Response(200, content=drip(), headers=JSON)

    started = time.monotonic()
    with pytest.raises(ClientInvalid, match="too long"):
        await _fetcher(handler, total=0.3).fetch(URL)
    assert time.monotonic() - started < 1.0


async def test_reads_at_once_are_capped_and_answers_cached():
    import asyncio

    calls = []

    async def slow(request):
        calls.append(request.url.path)
        await asyncio.sleep(0.2)
        return httpx.Response(
            200,
            json={**DOC, "client_id": str(request.url).replace("93.184.216.34", "client.example")},
            headers=JSON,
        )

    f = _fetcher(slow, concurrency=2)
    urls = [f"https://client.example/c{n}.json" for n in range(3)]
    results = await asyncio.gather(*(f.fetch(u) for u in urls), return_exceptions=True)
    refused = [r for r in results if isinstance(r, ClientInvalid)]
    assert len(refused) == 1 and "too many" in str(refused[0]) and len(calls) == 2
    assert f.busy == 0
    ok = [u for u, r in zip(urls, results, strict=True) if isinstance(r, dict)]
    await f.fetch(ok[0])  # cached: no second read
    assert len(calls) == 2


def test_redirect_uri_policy():
    for good in (
        "https://app.example/cb",
        "http://localhost/cb",
        "http://127.0.0.1:8080/cb",
        "http://[::1]/cb",
        "com.example.app:/oauth",
    ):
        check_redirect_uri(good)
    for bad in (
        "http://app.example/cb",
        "javascript:alert(1)",
        "data:text/html,x",
        "https://app.example/cb#x",
        "https://u:p@app.example/cb",
        "file:///etc/passwd",
        "https:///nohost",
        "",
    ):
        with pytest.raises(ClientInvalid):
            check_redirect_uri(bad)
    assert redirect_matches("http://127.0.0.1/cb", "http://127.0.0.1:5555/cb")
    assert not redirect_matches("http://127.0.0.1/cb", "http://127.0.0.1:5555/cb2")
    assert not redirect_matches("http://127.0.0.1/cb", "http://localhost:5555/cb")
    assert not redirect_matches("https://app.example/cb", "https://app.example:444/cb")
    assert not redirect_matches("https://app.example/cb", "https://app.example/cb?x=1")


def test_metadata_must_be_a_public_client_of_its_own_url():
    doc = {"client_id": URL, "redirect_uris": ["https://a.example/cb"]}
    assert validate_metadata(doc, URL)["token_endpoint_auth_method"] == "none"
    for bad in (
        {**doc, "client_id": "https://other.example/c.json"},
        {**doc, "token_endpoint_auth_method": "private_key_jwt"},
        {**doc, "client_secret": "s"},
        {**doc, "grant_types": ["password"]},
        {**doc, "response_types": ["token"]},
        {**doc, "redirect_uris": []},
        {**doc, "scope": "mcp admin"},
        {**doc, "client_name": "x" * 101},
        ["not", "an", "object"],
    ):
        with pytest.raises(ClientInvalid):
            validate_metadata(bad, URL)


def test_scopes_never_exceed_the_plan():
    assert T.scopes_for_plan("free") == ["mcp"]
    assert T.scopes_for_plan("builder") == ["mcp", "mcp:analyst", "mcp:builder"]
    assert T.scopes_for_plan("pilot") == ["mcp", "mcp:analyst", "mcp:builder"]  # Builder limits
    assert T.scopes_for_plan("enterprise") == ["mcp", "mcp:analyst", "mcp:builder", "mcp:team"]
    assert T.grantable("mcp:team", "analyst") == "mcp"  # asked for more: given what the plan has
    assert T.grantable(None, "analyst") == "mcp mcp:analyst"
    assert T.grantable("mcp:analyst", "team") == "mcp mcp:analyst"  # never more than asked
    assert T.plan_needed("mcp:builder") == "builder" and T.plan_needed("mcp") is None
