"""OAuth 2.1 sign-in for the MCP server (payments stage 1, MCP authorization 2026-07-28):
discovery, CIMD clients, authorization code with PKCE S256, iss, resource-bound short tokens,
refresh rotation with reuse detection, revocation, device flow, DCR fallback, and the MCP route's
401 and 403 step-up. The client's metadata document is served by a mock transport."""

from __future__ import annotations

import base64
import hashlib
import json
import re
import secrets
from datetime import UTC, datetime, timedelta
from html import unescape
from urllib.parse import parse_qs, urlsplit

import httpx
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select

from app.core.ssrf import ResolvedTarget
from app.db.models import Account, ApiKey, ApiUsage, OAuthToken
from app.services.oauth.clients import CimdFetcher

BASE = "https://testserver"
SITE = {"Origin": BASE}
CLIENT_ID = "https://client.example/oauth/client.json"
REDIRECT = "https://client.example/callback"
RESOURCE = BASE + "/mcp"
DOC = {
    "client_id": CLIENT_ID,
    "client_name": "Test <b>Agent</b>",
    "redirect_uris": [REDIRECT, "http://127.0.0.1/callback"],
    "grant_types": [
        "authorization_code",
        "refresh_token",
        "urn:ietf:params:oauth:grant-type:device_code",
    ],
    "response_types": ["code"],
    "token_endpoint_auth_method": "none",
}


class FakeClientHost:
    def __init__(self, doc=None, status=200, ctype="application/json", body=None):
        self.doc, self.status, self.ctype, self.body = doc or DOC, status, ctype, body
        self.calls: list[httpx.Request] = []

    def handler(self, request: httpx.Request) -> httpx.Response:
        self.calls.append(request)
        body = self.body if self.body is not None else json.dumps(self.doc).encode()
        return httpx.Response(self.status, content=body, headers={"Content-Type": self.ctype})

    def fetcher(self) -> CimdFetcher:
        def resolve(url):
            return ResolvedTarget("client.example", 443, ("93.184.216.34",))

        return CimdFetcher(httpx.AsyncClient(transport=httpx.MockTransport(self.handler)), resolve)


@pytest.fixture
def host():
    return FakeClientHost()


@pytest.fixture
def oc(app, host):
    """A client on https (Authlib refuses OAuth over plain http off loopback)."""
    app.state.cimd_fetcher = host.fetcher()
    from app.api import routes_oauth

    for limiter in (
        routes_oauth.authorize_limiter,
        routes_oauth.token_limiter,
        routes_oauth.register_limiter,
        routes_oauth.device_limiter,
        routes_oauth.cimd_limiter,
    ):
        limiter.reset()
    with TestClient(app, base_url=BASE) as c:
        yield c


def sign_in(c, db, settings, email="agent-owner@example.com") -> Account:
    from app.services import accounts

    account = db.scalar(select(Account).where(Account.email == email))
    if account is None:
        account = Account(email=email, created_at=datetime.now(UTC))
        db.add(account)
        db.flush()
    raw = accounts.start_session(db, settings, account)
    db.commit()
    c.cookies.set("prv_session", raw)
    return account


def pkce() -> tuple[str, str]:
    verifier = secrets.token_urlsafe(48)
    digest = hashlib.sha256(verifier.encode()).digest()
    return verifier, base64.urlsafe_b64encode(digest).rstrip(b"=").decode()


def authorize_params(challenge: str, **extra) -> dict:
    return {
        "response_type": "code",
        "client_id": CLIENT_ID,
        "redirect_uri": REDIRECT,
        "scope": "mcp",
        "state": "st-1",
        "code_challenge": challenge,
        "code_challenge_method": "S256",
        "resource": RESOURCE,
        **extra,
    }


def form_fields(html: str) -> dict[str, str]:
    return {
        unescape(n): unescape(v)
        for n, v in re.findall(r'<input type="hidden" name="([^"]*)" value="([^"]*)">', html)
    }


def get_code(c, challenge: str, **extra) -> str:
    page = c.get("/oauth/authorize", params=authorize_params(challenge, **extra))
    assert page.status_code == 200, page.text
    r = c.post(
        "/oauth/authorize",
        data={**form_fields(page.text), "decision": "allow"},
        headers=SITE,
        follow_redirects=False,
    )
    assert r.status_code == 303, r.text
    query = parse_qs(urlsplit(r.headers["location"]).query)
    assert query["state"] == ["st-1"] and query["iss"] == [BASE]
    return query["code"][0]


def exchange(c, code: str, verifier: str, **extra) -> httpx.Response:
    return c.post(
        "/oauth/token",
        data={
            "grant_type": "authorization_code",
            "code": code,
            "redirect_uri": REDIRECT,
            "client_id": CLIENT_ID,
            "code_verifier": verifier,
            "resource": RESOURCE,
            **extra,
        },
    )


def tokens(c, db, settings, **extra) -> dict:
    sign_in(c, db, settings)
    verifier, challenge = pkce()
    code = get_code(c, challenge, **extra)
    client = {"client_id": extra["client_id"]} if "client_id" in extra else {}
    r = exchange(c, code, verifier, **client)
    assert r.status_code == 200, r.text
    return r.json()


def mcp(c, token: str | None, method="initialize", params=None, headers=None):
    h = {"Authorization": f"Bearer {token}"} if token else {}
    body = {"jsonrpc": "2.0", "id": 1, "method": method, "params": params or {}}
    return c.post("/mcp", json=body, headers={**h, **(headers or {})})


def test_discovery_documents(oc):
    prm = oc.get("/.well-known/oauth-protected-resource").json()
    assert prm["resource"] == RESOURCE and prm["authorization_servers"] == [BASE]
    assert oc.get("/.well-known/oauth-protected-resource/mcp").json() == prm
    meta = oc.get("/.well-known/oauth-authorization-server").json()
    assert meta["issuer"] == BASE and meta["code_challenge_methods_supported"] == ["S256"]
    assert meta["client_id_metadata_document_supported"] is True
    assert meta["authorization_response_iss_parameter_supported"] is True
    assert meta["token_endpoint_auth_methods_supported"] == ["none"]
    assert meta["registration_endpoint"] == BASE + "/oauth/register"
    assert "urn:ietf:params:oauth:grant-type:device_code" in meta["grant_types_supported"]
    assert set(meta["scopes_supported"]) == {"mcp", "mcp:analyst", "mcp:builder", "mcp:team"}


def test_code_flow_gives_a_short_resource_bound_token_that_mcp_accepts(oc, db, settings, host):
    t = tokens(oc, db, settings)
    assert t["access_token"].startswith("pvat_") and t["refresh_token"].startswith("pvrt_")
    assert t["token_type"] == "Bearer" and t["expires_in"] <= 3600 and t["scope"] == "mcp"
    assert host.calls and host.calls[0].headers["host"] == "client.example"
    row = db.scalar(select(OAuthToken))
    assert row.resource == RESOURCE and row.scope == "mcp"
    stored = " ".join(str(v) for v in vars(row).values())
    assert t["access_token"] not in stored and t["refresh_token"] not in stored  # hashes only
    key = db.get(ApiKey, row.api_key_id)
    assert key.key_prefix.startswith("prv_oauth_") and key.plan == "free"  # Free at once
    assert key.label == "MCP sign-in (agents)"
    init = mcp(oc, t["access_token"])
    assert init.status_code == 200 and init.json()["result"]["serverInfo"]["name"] == "provenance"
    call = mcp(
        oc,
        t["access_token"],
        "tools/call",
        {"name": "search_companies", "arguments": {"query": "apple"}},
    )
    assert call.status_code == 200 and call.json()["result"]["isError"] is False, call.text
    db.expire_all()
    used = db.scalars(select(ApiUsage.api_key_id)).all()
    assert used and set(used) == {key.id}  # metered on the grant's key


def test_the_consent_page_is_escaped_and_lets_its_form_reach_the_client(oc, db, settings):
    sign_in(oc, db, settings)
    _, challenge = pkce()
    page = oc.get("/oauth/authorize", params=authorize_params(challenge))
    assert "Test &lt;b&gt;Agent&lt;/b&gt;" in page.text and "<b>Agent</b>" not in page.text
    csp = page.headers["content-security-policy"]
    assert "form-action 'self' https://client.example" in csp and "frame-ancestors 'none'" in csp
    assert page.headers["cache-control"] == "no-store"
    assert page.headers["x-frame-options"] == "DENY"


def test_pkce_is_s256_and_always_required(oc, db, settings):
    sign_in(oc, db, settings)
    verifier, challenge = pkce()
    for params in (
        {**authorize_params(challenge), "code_challenge_method": "plain"},
        {k: v for k, v in authorize_params(challenge).items() if k != "code_challenge_method"},
        {
            k: v
            for k, v in authorize_params(challenge).items()
            if k not in ("code_challenge", "code_challenge_method")
        },
    ):
        r = oc.get("/oauth/authorize", params=params, follow_redirects=False)
        assert r.status_code == 303, (params, r.text)
        q = parse_qs(urlsplit(r.headers["location"]).query)
        assert q["error"] == ["invalid_request"] and q["iss"] == [BASE] and "code" not in q
    code = get_code(oc, challenge)
    wrong = exchange(oc, code, pkce()[0])
    assert wrong.status_code == 400 and wrong.json()["error"] == "invalid_grant"
    missing = oc.post(
        "/oauth/token",
        data={
            "grant_type": "authorization_code",
            "code": code,
            "redirect_uri": REDIRECT,
            "client_id": CLIENT_ID,
        },
    )
    assert missing.status_code == 400


def test_a_code_works_once_and_a_second_use_revokes_what_it_gave(oc, db, settings):
    sign_in(oc, db, settings)
    verifier, challenge = pkce()
    code = get_code(oc, challenge)
    first = exchange(oc, code, verifier)
    assert first.status_code == 200
    again = exchange(oc, code, verifier)
    assert again.status_code == 400 and again.json()["error"] == "invalid_grant"
    assert mcp(oc, first.json()["access_token"]).status_code == 401


def test_tokens_are_for_this_mcp_endpoint_only(oc, db, settings):
    sign_in(oc, db, settings)
    verifier, challenge = pkce()
    r = oc.get(
        "/oauth/authorize",
        follow_redirects=False,
        params=authorize_params(challenge, resource="https://evil.example/mcp"),
    )
    q = parse_qs(urlsplit(r.headers["location"]).query)
    assert r.status_code == 303 and q["error"] == ["invalid_target"]
    code = get_code(oc, challenge)
    other = exchange(oc, code, verifier, resource="https://evil.example/mcp")
    assert other.status_code == 400 and other.json()["error"] == "invalid_target"
    t = exchange(oc, get_code(oc, challenge), verifier).json()
    # a token whose audience is another resource (as if issued for another server) is refused
    row = db.scalar(select(OAuthToken).order_by(OAuthToken.created_at.desc()))
    row.resource = "https://other.example/mcp"
    db.commit()
    r = mcp(oc, t["access_token"])
    assert r.status_code == 401 and "another resource" in r.headers["www-authenticate"]


def test_refresh_rotates_and_a_reused_refresh_token_ends_the_grant(oc, db, settings):
    t = tokens(oc, db, settings)
    data = {"grant_type": "refresh_token", "client_id": CLIENT_ID}
    r = oc.post("/oauth/token", data={**data, "refresh_token": t["refresh_token"]})
    assert r.status_code == 200, r.text
    t2 = r.json()
    assert t2["refresh_token"] != t["refresh_token"] and t2["access_token"] != t["access_token"]
    assert mcp(oc, t["access_token"]).status_code == 401  # the old access went with it
    assert mcp(oc, t2["access_token"]).status_code == 200
    # the old refresh token again: someone else has it; the whole family is revoked
    reuse = oc.post("/oauth/token", data={**data, "refresh_token": t["refresh_token"]})
    assert reuse.status_code == 400 and reuse.json()["error"] == "invalid_grant"
    assert mcp(oc, t2["access_token"]).status_code == 401
    after = oc.post("/oauth/token", data={**data, "refresh_token": t2["refresh_token"]})
    assert after.status_code == 400
    # another client cannot use this client's refresh token
    t3 = tokens(oc, db, settings)
    stolen = oc.post(
        "/oauth/token",
        data={
            "grant_type": "refresh_token",
            "client_id": "https://other.example/c.json",
            "refresh_token": t3["refresh_token"],
        },
    )
    assert stolen.status_code in (400, 401)


def test_expired_access_tokens_are_refused(oc, db, settings):
    t = tokens(oc, db, settings)
    row = db.scalar(select(OAuthToken))
    row.access_expires_at = datetime.now(UTC) - timedelta(seconds=1)
    db.commit()
    r = mcp(oc, t["access_token"])
    assert r.status_code == 401 and r.json()["error"]["code"] == "invalid_token"
    assert 'error="invalid_token"' in r.headers["www-authenticate"]


def test_revocation_and_revoking_the_key_end_access(oc, db, settings):
    t = tokens(oc, db, settings)
    r = oc.post("/oauth/revoke", data={"token": t["access_token"], "client_id": CLIENT_ID})
    assert r.status_code == 200
    assert mcp(oc, t["access_token"]).status_code == 401
    refresh = oc.post(
        "/oauth/token",
        data={
            "grant_type": "refresh_token",
            "client_id": CLIENT_ID,
            "refresh_token": t["refresh_token"],
        },
    )
    assert refresh.status_code == 400
    # the person revokes the grant's key on /account/: the next sign-in's token dies with it
    t2 = tokens(oc, db, settings)
    key = db.scalar(select(ApiKey).where(ApiKey.key_prefix.like("prv_oauth_%")))
    assert oc.delete(f"/v1/account/keys/{key.id}", headers=SITE).status_code == 200
    assert mcp(oc, t2["access_token"]).status_code == 401


def test_mcp_401_names_the_resource_metadata(oc, settings, monkeypatch):
    r = mcp(oc, "pvat_not-a-real-token")
    assert r.status_code == 401 and r.json()["error"]["code"] == "invalid_token"
    www = r.headers["www-authenticate"]
    assert www.startswith("Bearer ") and 'error="invalid_token"' in www
    assert f'resource_metadata="{BASE}/.well-known/oauth-protected-resource"' in www
    # no credential: the demo key while MCP_ANONYMOUS_DEMO is on (as published) ...
    assert mcp(oc, None).status_code == 200
    # ... and the sign-in challenge once it is off
    monkeypatch.setattr(settings, "mcp_anonymous_demo", False)
    r = mcp(oc, None)
    assert r.status_code == 401 and r.json()["error"]["code"] == "unauthorized"
    assert "resource_metadata=" in r.headers["www-authenticate"]
    assert mcp(oc, None, headers={"X-API-Key": "demo"}).status_code == 200  # explicit demo


def test_api_keys_still_work_on_mcp(oc, auth):
    r = oc.post(
        "/mcp",
        headers=auth,
        json={
            "jsonrpc": "2.0",
            "id": 1,
            "method": "tools/call",
            "params": {"name": "search_companies", "arguments": {"query": "apple"}},
        },
    )
    assert r.status_code == 200 and r.json()["result"]["isError"] is False
    bearer = {"Authorization": "Bearer " + auth["X-API-Key"]}
    assert mcp(oc, None, headers=bearer).status_code == 200


def test_a_tool_above_the_plan_is_a_403_step_up_with_a_checkout_url(
    oc, db, settings, monkeypatch, auth
):
    from app.api import routes_mcp

    monkeypatch.setattr(routes_mcp, "TOOL_PLANS", {"search_companies": "builder"})
    t = tokens(oc, db, settings)
    call = {"name": "search_companies", "arguments": {"query": "apple"}}
    r = mcp(oc, t["access_token"], "tools/call", call)
    assert r.status_code == 403, r.text
    err = r.json()["error"]
    assert err["code"] == "insufficient_scope" and err["required_plan"] == "builder"
    assert err["checkout_url"] == BASE + "/account/upgrade?plan=builder"
    www = r.headers["www-authenticate"]
    assert 'error="insufficient_scope"' in www and "mcp:builder" in www
    # the person pays (the webhook sets the keys to Builder): the old token's scope predates it,
    # so the agent is told to sign in again, with no checkout this time
    from app.db.models import BillingSubscription
    from app.services.billing.service import sync_account_keys

    account = db.scalar(select(Account).where(Account.email == "agent-owner@example.com"))
    db.add(
        BillingSubscription(
            account_id=account.id,
            provider="stripe",
            status="active",
            provider_subscription_id="sub_1",
            plan="builder",
            interval="monthly",
        )
    )
    db.flush()
    sync_account_keys(db, account)
    db.commit()
    r = mcp(oc, t["access_token"], "tools/call", call)
    assert r.status_code == 403 and r.json()["error"]["checkout_url"] is None
    # step-up: the agent asks again with the scope the challenge named
    t2 = tokens(oc, db, settings, scope="mcp mcp:analyst mcp:builder mcp:team")
    assert t2["scope"].split() == ["mcp", "mcp:analyst", "mcp:builder"]  # never above the plan
    r = mcp(oc, t2["access_token"], "tools/call", call)
    assert r.status_code == 200 and r.json()["result"]["isError"] is False
    # an API key below the plan gets an error result naming the plan and the upgrade page
    r = oc.post(
        "/mcp",
        headers=auth,
        json={"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": call},
    )
    res = r.json()["result"]
    assert res["isError"] is True and "plan_upgrade_required" in res["content"][0]["text"]
    assert "/account/upgrade?plan=builder" in res["content"][0]["text"]


def test_consent_needs_this_site_its_session_token_and_a_yes(oc, db, settings):
    sign_in(oc, db, settings)
    _, challenge = pkce()
    page = oc.get("/oauth/authorize", params=authorize_params(challenge))
    fields = form_fields(page.text)
    no_origin = oc.post(
        "/oauth/authorize", data={**fields, "decision": "allow"}, follow_redirects=False
    )
    assert no_origin.status_code == 403
    forged = oc.post(
        "/oauth/authorize",
        data={**fields, "csrf": "0" * 64, "decision": "allow"},
        headers=SITE,
        follow_redirects=False,
    )
    assert forged.status_code == 403
    # a token from one sign-in session is no good in another
    sign_in(oc, db, settings)
    other = oc.post(
        "/oauth/authorize",
        data={**fields, "decision": "allow"},
        headers=SITE,
        follow_redirects=False,
    )
    assert other.status_code == 403
    page = oc.get("/oauth/authorize", params=authorize_params(challenge))
    deny = oc.post(
        "/oauth/authorize",
        data={**form_fields(page.text), "decision": "deny"},
        headers=SITE,
        follow_redirects=False,
    )
    q = parse_qs(urlsplit(deny.headers["location"]).query)
    assert deny.status_code == 303 and q["error"] == ["access_denied"] and "code" not in q


def test_signed_out_unknown_clients_and_strange_redirects_never_redirect(oc, db, settings, host):
    _, challenge = pkce()
    page = oc.get("/oauth/authorize", params=authorize_params(challenge))
    assert page.status_code == 200 and "Sign in" in page.text and "csrf" not in page.text
    # even a bad request is not redirected before the person signs in (RFC 9700 4.11.2)
    bad = oc.get(
        "/oauth/authorize",
        follow_redirects=False,
        params={**authorize_params(challenge), "code_challenge_method": "plain"},
    )
    assert bad.status_code == 200 and "location" not in bad.headers
    sign_in(oc, db, settings)
    for params in (
        authorize_params(challenge, redirect_uri="https://evil.example/callback"),
        authorize_params(challenge, client_id="https://unknown.example/none.json"),
        authorize_params(challenge, client_id="not-a-registered-client"),
    ):
        if "unknown.example" in params["client_id"]:
            host.status = 404
        r = oc.get("/oauth/authorize", params=params, follow_redirects=False)
        assert r.status_code == 400 and "location" not in r.headers, params
        host.status = 200
    # a loopback redirect may use any port (RFC 8252); the path must match
    loop = oc.get(
        "/oauth/authorize",
        params=authorize_params(challenge, redirect_uri="http://127.0.0.1:53117/callback"),
    )
    assert loop.status_code == 200
    wrong_path = oc.get(
        "/oauth/authorize",
        params=authorize_params(challenge, redirect_uri="http://127.0.0.1:53117/other"),
    )
    assert wrong_path.status_code == 400


def test_device_flow_for_clis(oc, db, settings):
    start = oc.post(
        "/oauth/device_authorization",
        data={"client_id": CLIENT_ID, "scope": "mcp", "resource": RESOURCE},
    )
    assert start.status_code == 200, start.text
    d = start.json()
    assert d["verification_uri"] == BASE + "/oauth/device" and d["interval"] >= 5
    poll = {
        "grant_type": "urn:ietf:params:oauth:grant-type:device_code",
        "device_code": d["device_code"],
        "client_id": CLIENT_ID,
    }
    assert oc.post("/oauth/token", data=poll).json()["error"] == "authorization_pending"
    assert oc.post("/oauth/token", data=poll).json()["error"] == "slow_down"
    assert "Sign in" in oc.get("/oauth/device", params={"user_code": d["user_code"]}).text
    sign_in(oc, db, settings)
    bad = oc.get("/oauth/device", params={"user_code": "BCDF-GHJK"})
    assert bad.status_code == 404
    page = oc.get("/oauth/device", params={"user_code": d["user_code"].lower()})
    assert page.status_code == 200 and "Test &lt;b&gt;Agent" in page.text
    fields = form_fields(page.text)
    assert oc.post("/oauth/device", data={**fields, "decision": "allow"}).status_code == 403
    ok = oc.post("/oauth/device", data={**fields, "decision": "allow"}, headers=SITE)
    assert ok.status_code == 200 and "Connected" in ok.text
    row = db.scalar(select(OAuthToken))
    assert row is None
    from app.db.models import OAuthDeviceCode

    db.execute(OAuthDeviceCode.__table__.update().values(last_polled_at=None))
    db.commit()
    t = oc.post("/oauth/token", data=poll)
    assert t.status_code == 200 and t.json()["access_token"].startswith("pvat_")
    assert mcp(oc, t.json()["access_token"]).status_code == 200
    again = oc.post("/oauth/token", data=poll)  # a device code works once
    assert again.status_code == 400


def test_dynamic_registration_is_a_public_client_fallback(oc, db, settings):
    body = {
        "client_name": "Old client",
        "redirect_uris": ["http://localhost/cb"],
        "grant_types": ["authorization_code", "refresh_token"],
        "token_endpoint_auth_method": "none",
    }
    r = oc.post("/oauth/register", json=body)
    assert r.status_code == 201, r.text
    reg = r.json()
    assert reg["client_id"] and "client_secret" not in reg
    sign_in(oc, db, settings)
    verifier, challenge = pkce()
    page = oc.get(
        "/oauth/authorize",
        params={
            **authorize_params(challenge),
            "client_id": reg["client_id"],
            "redirect_uri": "http://localhost:4242/cb",
        },
    )
    assert page.status_code == 200 and "Old client" in page.text
    for bad in (
        {**body, "token_endpoint_auth_method": "client_secret_basic"},
        {**body, "redirect_uris": ["javascript:alert(1)"]},
        {**body, "redirect_uris": ["http://evil.example/cb"]},  # http off loopback
        {**body, "grant_types": ["client_credentials"]},
    ):
        r = oc.post("/oauth/register", json=bad)
        assert r.status_code == 400 and r.json()["error"] == "invalid_client_metadata", bad
    # defaults to a public client when the method is left out
    r = oc.post(
        "/oauth/register", json={k: v for k, v in body.items() if k != "token_endpoint_auth_method"}
    )
    assert r.status_code == 201 and r.json()["token_endpoint_auth_method"] == "none"


def test_a_bad_client_document_is_refused(oc, db, settings, host):
    sign_in(oc, db, settings)
    _, challenge = pkce()
    for change in (
        {"doc": {**DOC, "client_id": "https://client.example/other.json"}},  # not its own URL
        {"doc": {**DOC, "client_secret": "x"}},
        {"doc": {**DOC, "redirect_uris": ["javascript:alert(1)"]}},
        {"ctype": "text/html"},
        {"body": b"{" + b" " * 6000 + b"}"},  # over 5 KB
        {"status": 302},
    ):
        for k, v in change.items():
            setattr(host, k, v)
        from app.db.models import OAuthClient

        db.execute(OAuthClient.__table__.delete())
        db.commit()
        oc.app.state.cimd_fetcher.cache.clear()
        calls = len(host.calls)
        r = oc.get("/oauth/authorize", params=authorize_params(challenge))
        assert r.status_code == 400 and len(host.calls) == calls + 1, change
        again = oc.get("/oauth/authorize", params=authorize_params(challenge))
        assert again.status_code == 400 and len(host.calls) == calls + 1  # the failure is cached
        host.doc, host.status, host.ctype, host.body = DOC, 200, "application/json", None


def test_oauth_off_keeps_mcp_on_api_keys(client, settings, monkeypatch):
    from app.main import create_app

    monkeypatch.setattr(settings, "oauth_enabled", False)
    with TestClient(create_app(settings), base_url=BASE) as c:
        for path in (
            "/.well-known/oauth-authorization-server",
            "/.well-known/oauth-protected-resource",
            "/oauth/authorize",
            "/oauth/device",
        ):
            assert c.get(path).status_code == 404, path
        for path in (
            "/oauth/token",
            "/oauth/revoke",
            "/oauth/register",
            "/oauth/device_authorization",
        ):
            assert c.post(path, data={"grant_type": "x"}).status_code == 405, path  # site mount
        # the upgrade link (Pricing, agents' 403s) is not OAuth's: it stays (QA, 23 Dec)
        assert c.get("/account/upgrade", params={"plan": "builder"}).status_code == 200
        r = c.post(
            "/mcp",
            headers={"Authorization": "Bearer pvat_anything"},
            json={"jsonrpc": "2.0", "id": 1, "method": "initialize"},
        )
        assert r.status_code == 200  # not an OAuth server: the bearer is tried as a key, as before


def test_authlib_never_logs_tokens():
    import logging

    import app.services.oauth.server  # noqa: F401

    assert logging.getLogger("authlib").level == logging.INFO  # set, not inherited


def test_upgrade_page_sends_a_signed_in_person_to_checkout(oc, db, settings, monkeypatch):
    from tests.integration.test_billing import PRICES, FakeStripe

    off = oc.get("/account/upgrade", params={"plan": "builder"})
    assert off.status_code == 200 and "not open" in off.text
    monkeypatch.setattr(settings, "billing_provider", "stripe")
    monkeypatch.setattr(settings, "stripe_secret_key", "sk_test_fake_for_tests_only")
    monkeypatch.setattr(settings, "stripe_webhook_secret", "whsec_test_fake")
    for name, value in PRICES.items():
        monkeypatch.setattr(settings, f"billing_price_{name}", value)
    stripe = FakeStripe()
    oc.app.state.billing_http = httpx.Client(transport=httpx.MockTransport(stripe.handler))
    assert oc.get("/account/upgrade", params={"plan": "enterprise"}).status_code == 404
    assert "Sign in" in oc.get("/account/upgrade", params={"plan": "builder"}).text
    sign_in(oc, db, settings)
    page = oc.get("/account/upgrade", params={"plan": "builder"})
    assert "$159 a month" in page.text
    assert (
        "form-action 'self' https://checkout.stripe.com" in page.headers["content-security-policy"]
    )
    fields = form_fields(page.text)
    assert oc.post("/account/upgrade", data=fields, follow_redirects=False).status_code == 403
    bad = oc.post("/account/upgrade", data={**fields, "csrf": "x"}, headers=SITE)
    assert bad.status_code == 403
    r = oc.post("/account/upgrade", data=fields, headers=SITE, follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"] == stripe.checkout_url
    assert parse_qs(stripe.calls[-1].content.decode())["line_items[0][price]"] == [
        "price_builder_m"
    ]


def test_a_refresh_token_is_not_an_access_token(oc, db, settings):
    t = tokens(oc, db, settings)
    r = mcp(oc, t["refresh_token"])
    assert r.status_code == 401 and r.json()["error"]["code"] == "invalid_token"


def test_client_documents_are_fetched_a_limited_number_of_times_per_address(
    oc, db, settings, host, monkeypatch
):
    from app.api import routes_oauth

    monkeypatch.setitem(routes_oauth.LIMITS, "cimd_fetch", 2)
    sign_in(oc, db, settings)
    _, challenge = pkce()
    seen = []
    for n in range(3):
        doc_url = f"https://client.example/c{n}.json"
        host.doc = {**DOC, "client_id": doc_url}
        r = oc.get("/oauth/authorize", params=authorize_params(challenge, client_id=doc_url))
        seen.append(r.status_code)
    assert seen == [200, 200, 400] and len(host.calls) == 2


def test_cookie_changes_need_this_sites_origin(oc, db, settings):
    sign_in(oc, db, settings)
    assert oc.post("/v1/account/keys", json={"label": "x"}).status_code == 403
    assert oc.patch("/v1/account", json={"ui_theme": "dark"}).status_code == 403
    assert oc.post("/v1/account/keys", json={"label": "x"}, headers=SITE).status_code == 201


# ---- QA round, 23 Dec (F-016, F-019, F-022, F-025, F-026; OAUTH_ENABLED) -----------------------


@pytest.mark.parametrize("env", [None, "", "true", "false"])
def test_oauth_is_off_in_production_unless_turned_on(env, monkeypatch):
    from app.core.config import Settings

    if env is None:
        monkeypatch.delenv("OAUTH_ENABLED", raising=False)
    else:
        monkeypatch.setenv("OAUTH_ENABLED", env)
    prod = Settings(
        database_url="sqlite://", app_env="production", public_base_url="https://x.example"
    )
    dev = Settings(database_url="sqlite://", app_env="development")
    want = {None: False, "": False, "true": True, "false": False}[env]  # blank or missing: off
    assert prod.oauth_on is want
    assert dev.oauth_on is (env != "false")


async def test_slow_client_documents_hold_no_connection_and_stop_at_the_deadline(app, auth):
    """QA F-016 (S1): slow documents held database connections for as long as their server
    chose, and starved the pool. Now: fetched before any session opens, one deadline."""
    import asyncio
    import time as clock

    from app.db.session import get_engine

    pool = get_engine().pool  # the app's own pool (the one a stranger could starve)
    entered = []

    async def slow(request):
        entered.append(1)
        await asyncio.sleep(30)

    def resolve(url):
        return ResolvedTarget("slow.example", 443, ("93.184.216.34",))

    app.state.cimd_fetcher = CimdFetcher(
        httpx.AsyncClient(transport=httpx.MockTransport(slow)), resolve, total=0.5, concurrency=8
    )
    from app.api import routes_oauth

    routes_oauth.cimd_limiter.reset()
    routes_oauth.authorize_limiter.reset()
    _, challenge = pkce()
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url=BASE) as ac:

        async def one(n):
            started = clock.monotonic()
            r = await ac.get(
                "/oauth/authorize",
                params=authorize_params(challenge, client_id=f"https://slow.example/c{n}.json"),
            )
            return r.status_code, clock.monotonic() - started

        tasks = [asyncio.create_task(one(n)) for n in range(8)]
        for _ in range(200):
            if len(entered) == 8:
                break
            await asyncio.sleep(0.01)
        await asyncio.sleep(0.1)  # every request is now waiting on its slow document
        held = pool.checkedout()  # connections out while 8 documents are being read
        started = clock.monotonic()
        other = await ac.get("/v1/companies/search", params={"q": "apple"}, headers=auth)
        latency = clock.monotonic() - started
        results = await asyncio.gather(*tasks)
    assert len(entered) == 8 and held == 0
    assert other.status_code == 200 and latency < 1.0
    assert all(status == 400 and took < 2.5 for status, took in results), results


def test_a_failed_document_is_cached(oc, db, settings, host):
    """QA F-016: a broken document costs one read a minute, not one per request."""
    sign_in(oc, db, settings)
    host.status = 500
    _, challenge = pkce()
    for _ in range(3):
        assert oc.get("/oauth/authorize", params=authorize_params(challenge)).status_code == 400
    assert len(host.calls) == 1


def dcr(c, name: str) -> str:
    r = c.post("/oauth/register", json={"client_name": name, "redirect_uris": [REDIRECT]})
    assert r.status_code == 201, r.text
    return r.json()["client_id"]


def test_every_agent_of_an_account_shares_one_key_and_one_quota(oc, db, settings, monkeypatch):
    """QA F-019: four clients on one Free account got four separately metered keys."""
    monkeypatch.setattr(settings, "default_monthly_request_quota", 6)
    sign_in(oc, db, settings)
    call = {"name": "search_companies", "arguments": {"query": "apple"}}
    answers = []
    for n in range(4):
        cid = dcr(oc, f"agent {n}")
        t = tokens(oc, db, settings, client_id=cid)
        for _ in range(2):
            answers.append(mcp(oc, t["access_token"], "tools/call", call).json()["result"])
    keys = set(db.scalars(select(OAuthToken.api_key_id)))
    assert len(keys) == 1  # one key for all four agents
    used = db.scalar(select(func.count(ApiUsage.id)).where(ApiUsage.api_key_id.in_(keys)))
    assert used == 8
    errors = [a for a in answers if a["isError"]]
    assert len(answers) - len(errors) == 6  # one quota of 6 for all of them
    assert all("quota_exceeded" in a["content"][0]["text"] for a in errors)


def test_the_agents_key_counts_toward_the_plans_keys(oc, db, settings):
    sign_in(oc, db, settings)
    tokens(oc, db, settings)  # the agents' key (Free: two keys)
    made = oc.post("/v1/account/keys", json={"label": "one"}, headers=SITE)
    assert made.status_code == 201
    third = oc.post("/v1/account/keys", json={"label": "two"}, headers=SITE)
    assert third.status_code == 422 and third.json()["error"]["code"] == "key_limit_reached"
    # an account already at its limit cannot add the agents' key: the consent page says so
    sign_in(oc, db, settings, "full@example.com")
    for label in ("a", "b"):
        assert oc.post("/v1/account/keys", json={"label": label}, headers=SITE).status_code == 201
    _, challenge = pkce()
    page = oc.get("/oauth/authorize", params=authorize_params(challenge))
    assert page.status_code == 422 and "most API keys" in page.text


def test_the_agents_plan_follows_the_account_and_a_revoked_source_key(oc, db, settings):
    """QA F-022: an agent kept a revoked pilot key's plan, even after a fresh sign-in."""
    from app.services.api_keys import create_key_record, revoke_key

    account = sign_in(oc, db, settings)
    pilot, _ = create_key_record(db, settings, account.email, "pilot", "operator's", actor="test")
    db.commit()
    t = tokens(oc, db, settings, scope="mcp mcp:analyst mcp:builder")
    assert t["scope"] == "mcp mcp:analyst mcp:builder"
    agents = db.scalar(select(ApiKey).where(ApiKey.key_prefix.like("prv_oauth_%")))
    assert agents.plan == "pilot"
    revoke_key(db, db.get(ApiKey, pilot.id), actor="operator")
    db.commit()
    assert mcp(oc, t["access_token"]).status_code == 200
    db.expire_all()
    assert db.get(ApiKey, agents.id).plan == "free"  # at the next request
    r = oc.post(
        "/oauth/token",
        data={
            "grant_type": "refresh_token",
            "client_id": CLIENT_ID,
            "refresh_token": t["refresh_token"],
        },
    )
    assert r.json()["scope"] == "mcp"
    assert tokens(oc, db, settings, scope="mcp mcp:builder")["scope"] == "mcp"


def test_the_device_page_shows_the_code_and_the_client(oc, db, settings):
    """QA F-025: the page told the person to compare a code it did not show."""
    sign_in(oc, db, settings)
    d = oc.post("/oauth/device_authorization", data={"client_id": CLIENT_ID}).json()
    page = oc.get("/oauth/device", params={"user_code": d["user_code"].replace("-", "").lower()})
    assert d["user_code"] in page.text and CLIENT_ID in page.text


def test_odd_input_is_refused_not_an_error(oc, db, settings):
    """QA F-026: a non-ASCII form token was a 500; a redirect host could add a CSP directive."""
    raw = TestClient(oc.app, base_url=BASE, raise_server_exceptions=False)
    sign_in(raw, db, settings)
    _, challenge = pkce()
    fields = form_fields(raw.get("/oauth/authorize", params=authorize_params(challenge)).text)
    r = raw.post(
        "/oauth/authorize", data={**fields, "csrf": "é", "decision": "allow"}, headers=SITE
    )
    assert r.status_code == 403
    for uri in (
        "https://a.example; report-uri https://evil.example/cb",
        "https://a.example/cb'",
        "https://a.example /cb",
        "https://a.exa\\mple/cb",
    ):
        reg = raw.post("/oauth/register", json={"client_name": "x", "redirect_uris": [uri]})
        assert reg.status_code == 400, uri
    from app.services.oauth.pages import form_action_source

    assert form_action_source("https://a.example:8443/cb") == "https://a.example:8443"
    assert form_action_source("https://a.example;x/cb") is None


def test_the_hourly_document_limit_holds_after_the_cache_expires(
    oc, db, settings, host, monkeypatch
):
    """QA F-033: once a cached answer had expired, the per-address limit was skipped."""
    from app.api import routes_oauth

    monkeypatch.setitem(routes_oauth.LIMITS, "cimd_fetch", 3)
    sign_in(oc, db, settings)
    host.status = 500
    fetcher = oc.app.state.cimd_fetcher
    _, challenge = pkce()
    for _ in range(6):
        for url in list(fetcher.cache):  # a minute passes: the failure is no longer cached
            fetcher.cache[url] = (0.0, fetcher.cache[url][1])
        oc.get("/oauth/authorize", params=authorize_params(challenge))
    assert fetcher.fetches == 3 and len(host.calls) == 3


def test_a_consent_form_changed_after_it_was_shown_is_refused(oc, db, settings):
    """The form's token is bound to the request's parameters (QA O7, on Authlib 1.9.12)."""
    sign_in(oc, db, settings)
    _, challenge = pkce()
    fields = form_fields(oc.get("/oauth/authorize", params=authorize_params(challenge)).text)
    for change in (
        {"scope": "mcp mcp:team"},
        {"code_challenge": pkce()[1]},
        {"redirect_uri": "http://127.0.0.1:9/callback"},
        {"state": "z"},
        {"resource": RESOURCE + "/"},
    ):
        r = oc.post(
            "/oauth/authorize",
            data={**fields, **change, "decision": "allow"},
            headers=SITE,
            follow_redirects=False,
        )
        assert r.status_code == 403, change
    ok = oc.post(
        "/oauth/authorize",
        data={**fields, "decision": "allow"},
        headers=SITE,
        follow_redirects=False,
    )
    assert ok.status_code == 303 and "code=" in ok.headers["location"]


# ---- QA round 4, 23 Dec (F-034, F-036) ----------------------------------------------------------


@pytest.mark.parametrize("which", ["access_token", "refresh_token"])
@pytest.mark.parametrize("hint", [None, "wrong", "right"])
def test_revocation_finds_either_token_whatever_the_hint(oc, db, settings, which, hint):
    """QA F-034: a refresh token with no hint (or the wrong one) was not found: 200, no effect."""
    t = tokens(oc, db, settings)
    other = "refresh_token" if which == "access_token" else "access_token"
    form = {"token": t[which], "client_id": CLIENT_ID}
    if hint is not None:
        form["token_type_hint"] = which if hint == "right" else other
    assert oc.post("/oauth/revoke", data=form).status_code == 200
    assert mcp(oc, t["access_token"]).status_code == 401  # the grant's pair, both ends
    refresh = oc.post(
        "/oauth/token",
        data={
            "grant_type": "refresh_token",
            "client_id": CLIENT_ID,
            "refresh_token": t["refresh_token"],
        },
    )
    assert refresh.status_code == 400


def test_a_refresh_for_another_resource_is_refused(oc, db, settings):
    """QA F-036: a refresh naming another resource was accepted (the token stays bound)."""
    t = tokens(oc, db, settings)
    data = {
        "grant_type": "refresh_token",
        "client_id": CLIENT_ID,
        "refresh_token": t["refresh_token"],
    }
    other = oc.post("/oauth/token", data={**data, "resource": "https://evil.example/mcp"})
    assert other.status_code == 400 and other.json()["error"] == "invalid_target"
    same = oc.post("/oauth/token", data={**data, "resource": RESOURCE})
    assert same.status_code == 200


def test_registration_checks_types_and_takes_native_app_schemes(oc, db, settings):
    """QA F-036: a number for redirect_uris was a 500; com.example.app:/cb (a native app's
    reverse-domain scheme, allowed by the contract) was refused."""
    raw = TestClient(oc.app, base_url=BASE, raise_server_exceptions=False)
    for body in (
        {"redirect_uris": 5},
        {"redirect_uris": [5]},
        {"redirect_uris": [REDIRECT], "grant_types": "authorization_code"},
        {"redirect_uris": [REDIRECT], "client_name": 7},
        {"redirect_uris": [REDIRECT], "scope": ["mcp"]},
    ):
        r = raw.post("/oauth/register", json=body)
        assert r.status_code == 400 and r.json()["error"] == "invalid_client_metadata", body
    r = oc.post(
        "/oauth/register", json={"client_name": "Native", "redirect_uris": ["com.example.app:/cb"]}
    )
    assert r.status_code == 201, r.text
    sign_in(oc, db, settings)
    _, challenge = pkce()
    page = oc.get(
        "/oauth/authorize",
        params={
            **authorize_params(challenge),
            "client_id": r.json()["client_id"],
            "redirect_uri": "com.example.app:/cb",
        },
    )
    assert page.status_code == 200 and "Native" in page.text
    assert "form-action 'self' com.example.app:" in page.headers["content-security-policy"]


# ---- QA round 5, 23 Dec (S4s: no 500 from a stranger's URL or text) ----------------------------


def test_registration_refuses_keys_unreadable_urls_and_control_characters(oc):
    """QA round 5 (T3, T6, U1): jwks of any shape, "http://[bad/", a NUL or a lone surrogate in a
    text field each gave a 500 (or stored a NUL); all are 400 invalid_client_metadata now."""
    raw = TestClient(oc.app, base_url=BASE, raise_server_exceptions=False)
    ok = {"redirect_uris": [REDIRECT]}
    bodies = [{**ok, "jwks": v} for v in (5, "x", [], {}, {"a": 1}, {"keys": []})] + [
        {**ok, "jwks_uri": "https://a.example/jwks"},
        {"redirect_uris": ["http://[bad/"]},
        {"redirect_uris": ["https://[::1/cb"]},
        {"redirect_uris": ["https://a.example:99999/cb"]},
        {"redirect_uris": ["https://a.example/c\x00b"]},
        {**ok, "client_name": "a\x00b"},
        {**ok, "client_name": "a\x1fb"},
        {**ok, "client_name": "a\x7fb"},
        {**ok, "client_uri": "https://a.example/\x00"},
        {**ok, "contacts": ["a\x00@example.com"]},
    ]
    for body in bodies:
        r = raw.post("/oauth/register", json=body)
        assert r.status_code == 400 and r.json()["error"] == "invalid_client_metadata", body
    surrogate = b'{"redirect_uris": ["https://client.example/cb"], "client_name": "\\ud800"}'
    r = raw.post("/oauth/register", content=surrogate, headers={"Content-Type": "application/json"})
    assert r.status_code == 400
    # accented and other non-ASCII names are still fine
    r = raw.post("/oauth/register", json={**ok, "client_name": "Agent é 智能"})
    assert r.status_code == 201


def test_authorize_answers_400_to_an_unreadable_url_signed_in(oc, db, settings):
    """QA round 5 (U1): an unclosed "[", a NUL or port 99999 in redirect_uri or client_id was a
    500 for a signed-in person; now a plain 400 page, never a redirect. A NUL (any control
    character) is refused earlier, by the app-wide F-008 rule: 422 invalid_parameter, never a
    redirect either (PM, 23 Dec, at the payments landing)."""
    raw = TestClient(oc.app, base_url=BASE, raise_server_exceptions=False)
    sign_in(raw, db, settings)
    _, challenge = pkce()
    loop = raw.post("/oauth/register", json={"redirect_uris": ["http://127.0.0.1:3000/cb"]})
    for bad in (
        "https://[bad/",
        "http://[::1",
        "https://a.example:99999/cb",
    ):
        for params in (
            authorize_params(challenge, redirect_uri=bad),
            authorize_params(challenge, client_id=bad),
            authorize_params(challenge, client_id=loop.json()["client_id"], redirect_uri=bad),
        ):
            r = raw.get("/oauth/authorize", params=params, follow_redirects=False)
            assert r.status_code == 400 and "location" not in r.headers, (bad, params)
    for bad in ("a\x00b", "https://client.example/c\x00b.json"):
        for params in (authorize_params(challenge, redirect_uri=bad),
                       authorize_params(challenge, client_id=bad)):  # fmt: skip
            r = raw.get("/oauth/authorize", params=params, follow_redirects=False)
            assert r.status_code == 422 and "location" not in r.headers, (bad, params)
            assert r.json()["error"]["code"] == "invalid_parameter"
    fields = form_fields(raw.get("/oauth/authorize", params=authorize_params(challenge)).text)
    r = raw.post(
        "/oauth/authorize",
        headers=SITE,
        follow_redirects=False,
        data={**fields, "redirect_uri": "https://[bad/", "decision": "allow"},
    )
    assert r.status_code == 400 and "location" not in r.headers


def test_a_client_document_with_a_control_character_in_its_name_is_refused():
    from app.services.oauth.clients import ClientInvalid, validate_metadata

    doc = {"client_id": "https://c.example/c.json", "redirect_uris": ["https://c.example/cb"]}
    for name in ("a\x00b", "a\nb", "a\ud800b"):
        with pytest.raises(ClientInvalid):
            validate_metadata({**doc, "client_name": name}, doc["client_id"])
    assert validate_metadata({**doc, "client_name": "Agent é"}, doc["client_id"])


def test_registration_treats_null_as_absent(oc):
    """QA round 6: `"jwks": null` was refused as key material. A null optional field is an
    absent one; a null for a required field is still missing."""
    nulls = {
        k: None
        for k in (
            "jwks",
            "jwks_uri",
            "client_uri",
            "logo_uri",
            "contacts",
            "scope",
            "client_name",
            "tos_uri",
            "policy_uri",
            "software_id",
        )
    }
    r = oc.post("/oauth/register", json={"redirect_uris": [REDIRECT], **nulls})
    assert r.status_code == 201, r.text
    assert "jwks" not in r.json() and r.json()["token_endpoint_auth_method"] == "none"
    missing = oc.post("/oauth/register", json={"redirect_uris": None, **nulls})
    assert missing.status_code == 400 and missing.json()["error"] == "invalid_client_metadata"
