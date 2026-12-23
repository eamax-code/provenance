"""OAuth clients: Client ID Metadata Documents first, dynamic registration as a fallback.

A CIMD client's client_id is an https URL; the document at that URL is the client's metadata
(draft-ietf-oauth-client-id-metadata-document, MCP 2026-07-28). Fetching it is a request this
server makes to an address a stranger chose, so (SSRF):
- https only, a name (no IP literal, no localhost or internal suffix), no credentials, port 443;
- every address the name resolves to must be public, and the connection goes to the address
  checked (no second lookup a DNS rebinding could answer differently);
- no redirects, 5 seconds, at most 5 KB, JSON only; its client_id must be the URL itself;
- a fetched document is cached a day; fetches are rate limited per caller address.

Every client is public (token_endpoint_auth_method "none"): PKCE protects the code. Redirect URIs
are matched exactly, except that a loopback http URI may use any port (RFC 8252 section 7.3).
"""

from __future__ import annotations

import asyncio
import ipaddress
import json
import logging
import re
import time
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from urllib.parse import urlsplit

import httpx
from authlib.oauth2.rfc6749 import ClientMixin
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.ssrf import (
    ResolvedTarget,
    UnsafeDestination,
    pinned_request,
    resolve_and_check,
    validate_webhook_url,
)
from app.db.models import OAuthClient

from .tokens import SCOPES

logger = logging.getLogger("app.oauth")

CIMD_MAX_BYTES = 5 * 1024
CIMD_TOTAL = 5.0  # seconds, end to end
CIMD_CONCURRENCY = 4  # fetches at once per process
CIMD_CACHE_OK = 300.0
CIMD_CACHE_FAIL = 60.0
CIMD_TTL = timedelta(hours=24)
GRANT_TYPES = {
    "authorization_code",
    "refresh_token",
    "urn:ietf:params:oauth:grant-type:device_code",
}
LOOPBACK = {"localhost", "127.0.0.1", "[::1]", "::1"}
_BAD_SCHEMES = {"javascript", "data", "vbscript", "file", "about", "blob", "ftp", "ws", "wss"}
_SCHEME = re.compile(r"^[a-z][a-z0-9+.\-]*$")
_HOST = re.compile(r"[a-z0-9.\-]+|\[[0-9a-f:.]+\]|[0-9a-f:]+", re.I)


class ClientInvalid(ValueError):
    """The client's metadata is unusable; the message is safe to show."""


def clean_text(value: str) -> bool:
    """No control character (NUL included) and no lone surrogate: what PostgreSQL text can hold
    and what the API accepts elsewhere (QA F-008; round 5)."""
    return not any(ord(c) < 32 or ord(c) == 127 or 0xD800 <= ord(c) <= 0xDFFF for c in value)


def safe_split(url: str):
    """urlsplit, with every way a stranger's URL can make it raise turned into ClientInvalid: an
    unclosed "[", a port that is not a number or out of range, a NUL or another control
    character, a lone surrogate (QA round 5: each was a 500)."""
    if not isinstance(url, str) or not clean_text(url):
        raise ClientInvalid("the URL holds a character it may not")
    try:
        parts = urlsplit(url)
        _ = parts.port, parts.hostname
    except ValueError:
        raise ClientInvalid("the URL cannot be read") from None
    return parts


def is_cimd_id(client_id: str) -> bool:
    return client_id.startswith("https://")


def check_cimd_url(url: str) -> str:
    """The client_id URL rules: https, a host name, a path, no fragment, credentials, port or dot
    segments, at most 2,048 characters; and the SSRF host checks."""
    if len(url) > 2048:
        raise ClientInvalid("client_id URL is too long")
    parts = safe_split(url)
    if parts.scheme != "https" or not parts.hostname:
        raise ClientInvalid("client_id must be an https URL")
    if parts.fragment or parts.username or parts.password or parts.port not in (None, 443):
        raise ClientInvalid("client_id URL must have no fragment, credentials or port")
    if not parts.path or parts.path == "/" or any(s in (".", "..") for s in parts.path.split("/")):
        raise ClientInvalid("client_id URL must have a path without dot segments")
    try:
        ipaddress.ip_address(parts.hostname.strip("[]"))
        literal = True
    except ValueError:  # (ClientInvalid is a ValueError: never raise it inside this try)
        literal = False
    if literal:
        raise ClientInvalid("client_id URL must name a host, not an address")
    try:
        validate_webhook_url(url)  # blocked names (localhost, .internal, ...), numeric spellings
    except UnsafeDestination:
        raise ClientInvalid("client_id URL host is not allowed") from None
    return url


def check_redirect_uri(uri: str) -> None:
    """https anywhere; http only to a loopback host; a private-use scheme (com.example.app:/cb)
    for native apps; never javascript:, data: or the like, and never a fragment."""
    if not isinstance(uri, str) or not uri or len(uri) > 2048:
        raise ClientInvalid("redirect_uris must be URLs")
    if any(c.isspace() or c in "\"'<>;,\\" for c in uri) or not uri.isascii():
        # QA F-026: a URI is also a CSP source on the consent page; no room for a directive
        raise ClientInvalid("a redirect URI holds a character it may not")
    parts = safe_split(uri)
    if parts.hostname and not _HOST.fullmatch(parts.hostname):
        raise ClientInvalid("a redirect URI has a bad host")
    scheme = parts.scheme.lower()
    if parts.fragment or not _SCHEME.match(scheme) or scheme in _BAD_SCHEMES:
        raise ClientInvalid("a redirect URI is not allowed")
    if scheme == "http" and (parts.hostname or "").lower() not in LOOPBACK:
        raise ClientInvalid("http redirect URIs must be loopback (localhost, 127.0.0.1, [::1])")
    if scheme in ("http", "https") and not parts.hostname:
        raise ClientInvalid("a redirect URI has no host")
    if parts.username or parts.password:
        raise ClientInvalid("a redirect URI must not hold credentials")


def redirect_matches(registered: str, given: str) -> bool:
    if registered == given:
        return True
    try:
        r, g = safe_split(registered), safe_split(given)
    except ClientInvalid:
        return False
    # RFC 8252 7.3: a native app's loopback redirect may use any port
    return (
        r.scheme == g.scheme == "http"
        and (r.hostname or "") in LOOPBACK
        and r.hostname == g.hostname
        and r.path == g.path
        and r.query == g.query
    )


def validate_metadata(meta: dict, client_id: str | None = None) -> dict:
    """The fields this server uses, checked; ClientInvalid otherwise."""
    if not isinstance(meta, dict):
        raise ClientInvalid("client metadata must be a JSON object")
    if client_id is not None and meta.get("client_id") != client_id:
        raise ClientInvalid("the document's client_id is not its own URL")
    for secret_field in ("client_secret", "client_secret_expires_at"):
        if secret_field in meta:
            raise ClientInvalid("a public client document must not hold a client secret")
    method = meta.get("token_endpoint_auth_method", "none")
    if method != "none":
        raise ClientInvalid("only public clients (token_endpoint_auth_method none) are supported")
    uris = meta.get("redirect_uris") or []
    grants = meta.get("grant_types") or ["authorization_code"]
    if not isinstance(uris, list) or not isinstance(grants, list):
        raise ClientInvalid("redirect_uris and grant_types must be lists")
    if any(g not in GRANT_TYPES for g in grants):
        raise ClientInvalid("a grant type is not supported")
    if "authorization_code" in grants and not uris:
        raise ClientInvalid("redirect_uris is required")
    for uri in uris:
        check_redirect_uri(uri)
    responses = meta.get("response_types") or ["code"]
    if responses != ["code"]:
        raise ClientInvalid("only response_types [code] is supported")
    name = meta.get("client_name")
    if name is not None and (not isinstance(name, str) or len(name) > 100 or not clean_text(name)):
        raise ClientInvalid("client_name must be text of at most 100 characters")
    scope = meta.get("scope")
    if scope is not None and (
        not isinstance(scope, str) or any(s not in SCOPES for s in scope.split())
    ):
        raise ClientInvalid("scope holds a scope this server does not have")
    return {
        "client_id": meta.get("client_id"),
        "client_name": name,
        "redirect_uris": uris,
        "grant_types": grants,
        "response_types": responses,
        "token_endpoint_auth_method": "none",
        "scope": scope,
        "client_uri": meta.get("client_uri") if isinstance(meta.get("client_uri"), str) else None,
    }


class CimdFetcher:
    """Fetches a client's metadata document under the SSRF rules (QA F-016, S1):

    - one deadline for the whole fetch (resolve, connect, every read): CIMD_TOTAL seconds;
    - at most CIMD_CONCURRENCY fetches at once in this process; one more is refused at once,
      never queued;
    - answers cached in memory: a good document CIMD_CACHE_OK seconds, a failure
      CIMD_CACHE_FAIL seconds (a slow or broken document costs one fetch a minute at most);
    - async and database-free: the routes fetch first and open their session afterwards, so no
      connection is ever held while a stranger's server answers slowly.

    The app keeps one on app.state.cimd_fetcher; tests give it a mock transport and resolver."""

    def __init__(
        self,
        http: httpx.AsyncClient | None = None,
        resolve: Callable[[str], ResolvedTarget] = resolve_and_check,
        total: float = CIMD_TOTAL,
        concurrency: int = CIMD_CONCURRENCY,
    ):
        self.http, self.resolve = http, resolve
        self.total, self.concurrency = total, concurrency
        self.busy = 0
        self.cache: dict[str, tuple[float, dict | str]] = {}
        self.fetches = 0  # documents actually requested (tests and logs)

    def cached(self, url: str) -> bool:
        """An unexpired answer is held for this URL (a fetch would read nothing)."""
        hit = self.cache.get(url)
        return hit is not None and hit[0] > time.monotonic()

    async def fetch(self, url: str) -> dict:
        """The validated metadata, or ClientInvalid."""
        now = time.monotonic()
        hit = self.cache.get(url)
        if hit is not None and hit[0] > now:
            if isinstance(hit[1], dict):
                return hit[1]
            raise ClientInvalid(hit[1])
        if self.busy >= self.concurrency:
            raise ClientInvalid("too many client documents are being read; try again shortly")
        self.busy += 1
        try:
            try:
                async with asyncio.timeout(self.total):
                    meta = validate_metadata(await self._get(url), url)
            except TimeoutError:
                raise ClientInvalid("the client metadata document took too long") from None
        except ClientInvalid as exc:
            self._remember(url, str(exc), CIMD_CACHE_FAIL)
            raise
        finally:
            self.busy -= 1
        self._remember(url, meta, CIMD_CACHE_OK)
        return meta

    def _remember(self, url: str, value, seconds: float) -> None:
        if len(self.cache) > 1000:
            self.cache.clear()
        self.cache[url] = (time.monotonic() + seconds, value)

    async def _get(self, url: str) -> dict:
        import anyio

        check_cimd_url(url)
        self.fetches += 1
        try:
            target = await anyio.to_thread.run_sync(self.resolve, url)
        except UnsafeDestination:
            raise ClientInvalid("client_id URL host is not allowed") from None
        pinned, host = pinned_request(url, target)
        client = self.http or httpx.AsyncClient(follow_redirects=False)
        try:
            async with client.stream(
                "GET",
                pinned,
                headers={"Host": host, "Accept": "application/json"},
                extensions={"sni_hostname": target.hostname},
                follow_redirects=False,
                timeout=self.total,
            ) as r:
                if r.status_code != 200:
                    raise ClientInvalid("the client metadata document could not be read")
                if "json" not in r.headers.get("content-type", ""):
                    raise ClientInvalid("the client metadata document is not JSON")
                body = b""
                async for chunk in r.aiter_bytes():
                    body += chunk
                    if len(body) > CIMD_MAX_BYTES:
                        raise ClientInvalid("the client metadata document is too large")
        except httpx.HTTPError:
            raise ClientInvalid("the client metadata document could not be read") from None
        finally:
            if self.http is None:
                await client.aclose()
        try:
            return json.loads(body)
        except ValueError:
            raise ClientInvalid("the client metadata document is not JSON") from None


class Client(ClientMixin):
    """An OAuth client as Authlib sees it."""

    def __init__(self, row: OAuthClient):
        self.row = row
        self.client_id = row.client_id
        self.meta = json.loads(row.metadata_json)
        try:
            host = safe_split(row.client_id).hostname
        except ClientInvalid:
            host = None
        self.client_name = row.client_name or host or "an agent"

    def get_client_id(self) -> str:
        return self.client_id

    def get_default_redirect_uri(self) -> str | None:
        uris = self.meta.get("redirect_uris") or []
        return uris[0] if len(uris) == 1 else None

    def get_allowed_scope(self, scope: str | None) -> str:
        allowed = set((self.meta.get("scope") or " ".join(SCOPES)).split())
        return " ".join(s for s in (scope or "").split() if s in allowed)

    def check_redirect_uri(self, redirect_uri: str) -> bool:
        return any(redirect_matches(r, redirect_uri) for r in self.meta.get("redirect_uris", []))

    def check_client_secret(self, client_secret: str) -> bool:
        return False  # public clients only

    def check_endpoint_auth_method(self, method: str, endpoint: str) -> bool:
        return method == "none"

    def check_response_type(self, response_type: str) -> bool:
        return response_type == "code"

    def check_grant_type(self, grant_type: str) -> bool:
        grants = self.meta.get("grant_types") or ["authorization_code"]
        if grant_type == "refresh_token":
            return (
                "authorization_code" in grants
                or "refresh_token" in grants
                or ("urn:ietf:params:oauth:grant-type:device_code" in grants)
            )
        return grant_type in grants


def find_client(db: Session, client_id: str) -> Client | None:
    """The client as stored: a registered (DCR) client, or a CIMD client whose document a route
    fetched (cimd_fresh / store_cimd). Never fetches."""
    if not client_id or len(client_id) > 2048:
        return None
    row = db.scalar(select(OAuthClient).where(OAuthClient.client_id == client_id))
    if row is None or (row.kind == "dcr") == is_cimd_id(client_id):
        return None
    return Client(row)


def cimd_fresh(db: Session, client_id: str) -> bool:
    row = db.scalar(select(OAuthClient.fetched_at).where(OAuthClient.client_id == client_id))
    return row is not None and datetime.now(UTC) - row < CIMD_TTL


def store_cimd(db: Session, client_id: str, meta: dict) -> None:
    row = db.scalar(select(OAuthClient).where(OAuthClient.client_id == client_id))
    if row is None:
        row = OAuthClient(client_id=client_id, kind="cimd", metadata_json="{}")
        db.add(row)
    row.client_name = meta["client_name"]
    row.metadata_json = json.dumps(meta)
    row.fetched_at = datetime.now(UTC)
    db.flush()
