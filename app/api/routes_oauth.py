"""OAuth 2.1 sign-in for the MCP server. Mounted only while OAUTH_ENABLED (off in production
unless set; PM, 23 Dec).

- /.well-known/oauth-protected-resource (RFC 9728) describes /mcp; /.well-known/oauth-
  authorization-server (RFC 8414) describes this server.
- /oauth/authorize shows a consent page to a person signed in on /account/ (the same session
  cookie); /oauth/token, /oauth/revoke, /oauth/register and /oauth/device_authorization are the
  machine endpoints; /oauth/device is where a person enters a CLI's code.

A client's metadata document (CIMD) is fetched before any database session is opened, under one
deadline, a process-wide cap and a cache (QA F-016: slow documents held connections and starved
the pool). Every state-changing form here is a POST that must come from this site (Origin or
Referer) and carry a token bound to the browser's session; the pages are never framed (the site's
headers). The machine endpoints answer in OAuth's own error format (RFC 6749 5.2), not the API
envelope, and allow any origin (they use no cookie). See docs/contracts/mcp-auth.md.
"""

from __future__ import annotations

import json
import logging
import uuid
from html import escape

from fastapi import APIRouter, Depends, Request
from fastapi.responses import JSONResponse, Response
from sqlalchemy import select
from sqlalchemy.orm import Session
from starlette.concurrency import run_in_threadpool

from app.api.dependencies import db_session, enforce_ip_limit, ip_key, public_origin, settings_dep
from app.api.forms import (
    MAX_FORM_BYTES,
    csrf,
    csrf_ok,
    in_thread,
    read_form,
    same_origin,
    signed_in,
)
from app.core import plans
from app.core.config import Settings
from app.core.errors import APIError
from app.core.rate_limits import FixedWindowRateLimiter
from app.db.models import OAuthDeviceCode
from app.db.session import session_factory
from app.services.oauth import pages
from app.services.oauth import tokens as T
from app.services.oauth.clients import (
    CimdFetcher,
    ClientInvalid,
    cimd_fresh,
    find_client,
    is_cimd_id,
    store_cimd,
)
from app.services.oauth.server import (
    JsonBodyRequest,
    OAuth2Error,
    Server,
    authorization_key,
    normalize_user_code,
)
from app.services.oauth.server import (
    Request as OAuthRequest,
)

logger = logging.getLogger("app.oauth")
router = APIRouter(include_in_schema=False)

authorize_limiter = FixedWindowRateLimiter(window_seconds=60, name="oauth-authorize")
token_limiter = FixedWindowRateLimiter(window_seconds=60, name="oauth-token")
register_limiter = FixedWindowRateLimiter(window_seconds=3600, name="oauth-register")
device_limiter = FixedWindowRateLimiter(window_seconds=3600, name="oauth-device")
cimd_limiter = FixedWindowRateLimiter(window_seconds=3600, name="oauth-cimd")
LIMITS = {
    "cimd_fetch": 20,
    "authorize": 60,
    "token": 120,
    "register": 20,
    "device_start": 30,
    "device_code": 30,
}
CORS = {
    "Access-Control-Allow-Origin": "*",
    "Access-Control-Allow-Methods": "GET, POST, OPTIONS",
    "Access-Control-Allow-Headers": "Content-Type, Authorization, MCP-Protocol-Version",
}


# ---- helpers ----------------------------------------------------------------------------------


def _server(request: Request, db: Session, settings: Settings) -> Server:
    return Server(db, settings, public_origin(request, settings))


def with_issuer(result, issuer: str) -> Response:
    """An authorization response (code or error, RFC 9207): `iss` added to the redirect, sent as
    303 (the answer to a form POST is fetched with GET)."""
    from authlib.common.urls import add_params_to_uri

    status, body, headers = result
    headers = dict(headers or [])
    if "Location" in headers:
        headers["Location"] = add_params_to_uri(headers["Location"], [("iss", issuer)])
        return Response("", status_code=303, headers=headers)
    return _respond(result)


def _respond(result, cors: bool = False) -> Response:
    status, body, headers = result
    headers = dict(headers or [])
    if cors:
        headers.update(CORS)
    if isinstance(body, dict):
        return JSONResponse(body, status_code=status or 200, headers=headers)
    return Response(body or "", status_code=status or 200, headers=headers)


def _short(fn, *args):
    """A short database read or write with a session of its own, closed before returning."""
    db = session_factory()()
    try:
        out = fn(db, *args)
        db.commit()
        return out
    finally:
        db.close()


async def prefetch_client(request: Request, client_id: str | None) -> None:
    """Make sure a CIMD client's document is stored, fetching it first if it is missing or a
    day old. No database session is open while the document is read; the read has one deadline
    and a process-wide cap (CimdFetcher), and each caller address may cause at most
    LIMITS["cimd_fetch"] reads an hour. A refusal leaves the client unknown (or as stored), and
    the request then fails as for any unknown client."""
    if not client_id or not is_cimd_id(client_id) or len(client_id) > 2048:
        return
    if unreadable([("client_id", client_id)]):
        return  # the request then fails as unreadable, without a fetch
    if await run_in_threadpool(_short, cimd_fresh, client_id):
        return
    fetcher: CimdFetcher = request.app.state.cimd_fetcher
    if (
        not fetcher.cached(client_id)  # QA F-033: an expired answer counts as a new read
        and not cimd_limiter.check("oauth-cimd:" + ip_key(request), LIMITS["cimd_fetch"]).allowed
    ):
        logger.info("client metadata not read: the address's hourly reads are used")
        return
    try:
        meta = await fetcher.fetch(client_id)
    except ClientInvalid as exc:
        logger.info("client metadata refused: %s", exc)
        return
    await run_in_threadpool(_short, store_cimd, client_id, meta)


# ---- discovery --------------------------------------------------------------------------------


def protected_resource(request: Request, settings: Settings) -> dict:
    origin = public_origin(request, settings)
    return {
        "resource": origin + "/mcp",
        "authorization_servers": [origin],
        "scopes_supported": list(T.SCOPES),
        "bearer_methods_supported": ["header"],
        "resource_name": "Provenance MCP server",
        "resource_documentation": origin + "/developers/#mcp",
    }


@router.get("/.well-known/oauth-protected-resource")
@router.get("/.well-known/oauth-protected-resource/mcp")
def protected_resource_metadata(request: Request, settings: Settings = Depends(settings_dep)):
    return JSONResponse(protected_resource(request, settings), headers=CORS)


@router.get("/.well-known/oauth-authorization-server")
def authorization_server_metadata(
    request: Request, db: Session = Depends(db_session), settings: Settings = Depends(settings_dep)
):
    return JSONResponse(_server(request, db, settings).metadata(), headers=CORS)


@router.options("/oauth/{name}")
@router.options("/.well-known/{name:path}")
def preflight(name: str):
    return Response(status_code=204, headers={**CORS, "Access-Control-Max-Age": "600"})


# ---- authorization code -----------------------------------------------------------------------


def _error_or_redirect(server: Server, req, error: OAuth2Error) -> Response:
    """A redirectable error goes back to the client (with iss); any other is shown here and
    never redirected (an unknown client or a redirect URI it did not register)."""
    if error.redirect_uri:
        return with_issuer(server.handle_error_response(req, error), server.origin)
    return pages.error(error.description or error.error or "Invalid request.")


NO_KEY_SLOT = (
    "Your account has the most API keys its plan allows. Agents share one key; revoke a key on "
    "your account page to make room for it, then start the sign-in again."
)


def _consent(db: Session, settings: Settings, server: Server, grant, account, session) -> Response:
    req = grant.request
    client = req.client
    if not T.agent_slot_free(db, settings, account):
        return pages.error(NO_KEY_SLOT, 422)
    plan = T.account_plan(db, account)
    asked = (req.scope or "").split() or list(T.SCOPES)
    granted = T.grantable(req.scope, plan).split()
    missing = [s for s in asked if s not in granted and T.plan_needed(s)]
    fields = "".join(pages.hidden(k, v) for k, v in req.payload.data.items())
    fields += pages.hidden(
        "csrf", csrf(settings, session.id, "authz:" + authorization_key(req.payload))
    )
    upgrade = ""
    if missing:
        need = T.plan_needed(missing[-1])
        upgrade = (
            f"<p>Some access asked for needs the {escape(plans.PLANS[need].label)} plan. "
            f'<a href="/account/upgrade?plan={escape(need)}" target="_blank" '
            'rel="noopener">Upgrade</a>, then sign the agent in again.</p>'
        )
    label = plans.PLANS.get(plan, plans.PLANS["free"]).label
    body = (
        f"<p><b>{escape(client.client_name)}</b> wants to use Provenance as "
        f"<b>{escape(account.email)}</b> ({escape(label)} plan).</p>"
        f"<p>It will get:</p>{pages.scopes_list(granted)}{upgrade}"
        f"<p>Client: <code>{escape(client.client_id)}</code><br>After you answer, you go back "
        f"to <code>{escape(grant.redirect_uri or '')}</code></p>"
        f'<form method="post" action="/oauth/authorize">{fields}'
        '<button name="decision" value="allow" type="submit">Allow</button>'
        '<button name="decision" value="deny" type="submit">Deny</button></form>'
        "<p>Your agents share one key and its limits; you can end their access at any time on "
        "your account page (under Connected agents).</p>"
    )
    return pages.page("Allow access?", body, form_targets=(grant.redirect_uri or "",))


def unreadable(params) -> str | None:
    """Why the request's client_id, redirect_uri or resource cannot even be read (an unclosed
    "[", a bad port, a NUL, a lone surrogate), or None. Such a request gets a plain 400 page,
    never a redirect (QA round 5: each was a 500)."""
    from app.services.oauth.clients import ClientInvalid, clean_text, safe_split

    for name, value in params:
        if not clean_text(value):
            return f"{name} holds a character it may not"
        if name in ("client_id", "redirect_uri", "resource") and "://" in value:
            try:
                safe_split(value)
            except ClientInvalid:
                return f"{name} is not a URL this server can read"
    return None


def _authorize_page(db: Session, request: Request, settings: Settings, params) -> Response:
    if why := unreadable(params):
        return pages.error(f"invalid_request: {why}.")
    found = signed_in(db, request)
    account = found[0] if found else None
    server = _server(request, db, settings)
    req = OAuthRequest("GET", server.origin + "/oauth/authorize", request.headers, params)
    try:
        grant = server.get_consent_grant(req, end_user=account)
    except OAuth2Error as error:
        if account is None and error.redirect_uri:
            # RFC 9700 4.11.2: no redirect before the person signs in (not an open redirector)
            return pages.sign_in("An application wants to use Provenance for you.")
        return _error_or_redirect(server, req, error)
    if account is None:
        name = getattr(req.client, "client_name", None) or "An application"
        return pages.sign_in(f"{name} wants to use Provenance for you.")
    return _consent(db, settings, server, grant, account, found[1])


@router.get("/oauth/authorize")
async def authorize(request: Request, settings: Settings = Depends(settings_dep)):
    enforce_ip_limit(
        authorize_limiter,
        "oauth-authz:" + ip_key(request),
        LIMITS["authorize"],
        "Too many sign-in requests from this address. Try again in a minute.",
    )
    params = list(request.query_params.multi_items())
    await prefetch_client(request, request.query_params.get("client_id"))
    return await in_thread(_authorize_page, request, settings, params)


def _authorize_answer(db: Session, request: Request, settings: Settings, params) -> Response:
    if not same_origin(request):
        return pages.error("This form must be sent from this site.", 403)
    if why := unreadable(params):
        return pages.error(f"invalid_request: {why}.")
    found = signed_in(db, request)
    if found is None:
        return pages.sign_in("Your sign-in ended before you answered.", 401)
    account, session = found
    values = dict(params)
    params = [(k, v) for k, v in params if k not in ("decision", "csrf")]
    server = _server(request, db, settings)
    req = OAuthRequest("POST", server.origin + "/oauth/authorize", request.headers, params)
    try:
        grant = server.get_consent_grant(req, end_user=account)
    except OAuth2Error as error:
        return _error_or_redirect(server, req, error)
    if not csrf_ok(
        settings, session.id, "authz:" + authorization_key(req.payload), values.get("csrf")
    ):
        return pages.error("This form expired. Go back to the application and start again.", 403)
    user = account if values.get("decision") == "allow" else None
    if user is not None and not T.agent_slot_free(db, settings, account):
        return pages.error(NO_KEY_SLOT, 422)
    result = server.create_authorization_response(req, grant_user=user, grant=grant)
    return with_issuer(result, server.origin)


@router.post("/oauth/authorize")
async def authorize_answer(request: Request, settings: Settings = Depends(settings_dep)):
    params = await read_form(request)
    return await in_thread(_authorize_answer, request, settings, params)


# ---- machine endpoints ------------------------------------------------------------------------


def _token(db: Session, request: Request, settings: Settings, params):
    server = _server(request, db, settings)
    req = OAuthRequest("POST", server.origin + "/oauth/token", request.headers, params)
    return _respond(server.create_token_response(req), cors=True)


@router.post("/oauth/token")
async def token(request: Request, settings: Settings = Depends(settings_dep)):
    enforce_ip_limit(
        token_limiter,
        "oauth-token:" + ip_key(request),
        LIMITS["token"],
        "Too many token requests from this address. Try again in a minute.",
    )
    params = await read_form(request)
    return await in_thread(_token, request, settings, params)


def _endpoint(db: Session, request: Request, settings: Settings, name: str, params):
    server = _server(request, db, settings)
    path = {"revocation": "/oauth/revoke", "device_authorization": "/oauth/device_authorization"}
    req = OAuthRequest("POST", server.origin + path[name], request.headers, params)
    return _respond(server.create_endpoint_response(name, req), cors=True)


@router.post("/oauth/revoke")
async def revoke(request: Request, settings: Settings = Depends(settings_dep)):
    enforce_ip_limit(
        token_limiter,
        "oauth-token:" + ip_key(request),
        LIMITS["token"],
        "Too many token requests from this address. Try again in a minute.",
    )
    params = await read_form(request)
    return await in_thread(_endpoint, request, settings, "revocation", params)


@router.post("/oauth/device_authorization")
async def device_authorization(request: Request, settings: Settings = Depends(settings_dep)):
    enforce_ip_limit(
        device_limiter,
        "oauth-device:" + ip_key(request),
        LIMITS["device_start"],
        "Too many device sign-ins from this address. Try again later.",
    )
    params = await read_form(request)
    await prefetch_client(request, dict(params).get("client_id"))
    return await in_thread(_endpoint, request, settings, "device_authorization", params)


def _register(db: Session, request: Request, settings: Settings, data):
    server = _server(request, db, settings)
    req = JsonBodyRequest("POST", server.origin + "/oauth/register", request.headers, data)
    return _respond(server.create_endpoint_response("client_registration", req), cors=True)


@router.post("/oauth/register")
async def register(request: Request, settings: Settings = Depends(settings_dep)):
    if not settings.oauth_dcr_enabled:
        raise APIError(
            404,
            "not_found",
            "Dynamic client registration is off; use a Client ID "
            "Metadata Document (an https client_id).",
        )
    enforce_ip_limit(
        register_limiter,
        "oauth-register:" + ip_key(request),
        LIMITS["register"],
        "Too many client registrations from this address. Try again later.",
    )
    body = await request.body()
    if len(body) > MAX_FORM_BYTES:
        raise APIError(413, "payload_too_large", "The request body is too large.")
    try:
        data = json.loads(body or b"null")
    except ValueError:
        data = None
    return await in_thread(_register, request, settings, data)


# ---- device code: the person's side -----------------------------------------------------------


def _device_row(db: Session, settings: Settings, user_code: str) -> OAuthDeviceCode | None:
    row = db.scalar(
        select(OAuthDeviceCode).where(
            OAuthDeviceCode.user_code_hash == T.token_hash(normalize_user_code(user_code), settings)
        )
    )
    if row is None or row.used_at or row.approved is not None or row.expires_at <= T.now():
        return None
    return row


ENTER_CODE = (
    '<form method="get" action="/oauth/device"><label>Code shown by the program '
    '<input name="user_code" autocomplete="off" maxlength="20" required></label> '
    '<button type="submit">Continue</button></form>'
)


def shown_code(user_code: str) -> str:
    """The code as the program shows it (XXXX-XXXX), from what was typed."""
    code = normalize_user_code(user_code)
    return f"{code[:4]}-{code[4:]}" if len(code) == 8 else code


@router.get("/oauth/device")
def device_page(
    request: Request,
    user_code: str | None = None,
    db: Session = Depends(db_session),
    settings: Settings = Depends(settings_dep),
):
    found = signed_in(db, request)
    if found is None:
        return pages.sign_in("A program on your computer wants to use Provenance for you.")
    if not user_code:
        return pages.page("Connect a program", ENTER_CODE)
    enforce_ip_limit(
        device_limiter,
        "oauth-device-code:" + ip_key(request),
        LIMITS["device_code"],
        "Too many codes tried. Try again later.",
    )
    row = _device_row(db, settings, user_code)
    if row is None:
        return pages.page(
            "Connect a program", "<p>That code is not valid or has expired.</p>" + ENTER_CODE, 404
        )
    account, session = found
    if not T.agent_slot_free(db, settings, account):
        return pages.error(NO_KEY_SLOT, 422)
    client = find_client(db, row.client_id)
    name = client.client_name if client else "A program"
    granted = T.grantable(row.scope, T.account_plan(db, account)).split()
    fields = pages.hidden("device_id", str(row.id)) + pages.hidden(
        "csrf", csrf(settings, session.id, f"device:{row.id}")
    )
    body = (
        f"<p><b>{escape(name)}</b> wants to use Provenance as "
        f"<b>{escape(account.email)}</b>.</p>"
        f"<p>Code: <b><code>{escape(shown_code(user_code))}</code></b><br>"
        f"Client: <code>{escape(row.client_id)}</code></p>"
        f"<p>It will get:</p>{pages.scopes_list(granted)}"
        "<p>Allow it only if you started this sign-in and the program shows this same code."
        f'</p><form method="post" action="/oauth/device">{fields}'
        '<button name="decision" value="allow" type="submit">Allow</button>'
        '<button name="decision" value="deny" type="submit">Deny</button></form>'
    )
    return pages.page("Allow access?", body)


def _device_answer(db: Session, request: Request, settings: Settings, params) -> Response:
    if not same_origin(request):
        return pages.error("This form must be sent from this site.", 403)
    found = signed_in(db, request)
    if found is None:
        return pages.sign_in("Your sign-in ended before you answered.", 401)
    account, session = found
    values = dict(params)
    try:
        row = db.get(OAuthDeviceCode, uuid.UUID(values.get("device_id", "")))
    except ValueError:
        row = None
    if row is None or not csrf_ok(settings, session.id, f"device:{row.id}", values.get("csrf")):
        return pages.error("This form expired. Start the sign-in again in the program.", 403)
    if row.used_at or row.approved is not None or row.expires_at <= T.now():
        return pages.error("That code is no longer valid. Start the sign-in again.", 410)
    allow = values.get("decision") == "allow"
    if allow and not T.agent_slot_free(db, settings, account):
        return pages.error(NO_KEY_SLOT, 422)
    row.approved, row.account_id = allow, account.id
    if allow:
        row.scope = T.grantable(row.scope, T.account_plan(db, account))
    if not allow:
        return pages.page("Access denied", "<p>The program was not given access.</p>")
    return pages.page("Connected", "<p>Done. Go back to the program; it continues by itself.</p>")


@router.post("/oauth/device")
async def device_answer(request: Request, settings: Settings = Depends(settings_dep)):
    params = await read_form(request)
    return await in_thread(_device_answer, request, settings, params)
