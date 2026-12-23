"""The OAuth 2.1 authorization server for the MCP endpoint, on Authlib's framework.

Authlib has no Starlette server integration, so this module is one: requests are built from the
already-read query or form (the routes read bodies asynchronously, then run this synchronously
in the thread pool), and responses come back as (status, body, headers) for the route to send.

Grants and endpoints (all for public clients, token_endpoint_auth_method "none"):
- authorization code with PKCE, S256 only and always required (no "plain", no PKCE-less code);
- refresh token, rotated on every use, a reused one revoking its family;
- device authorization (RFC 8628) for CLIs;
- revocation (RFC 7009), which ends the whole grant;
- dynamic client registration (RFC 7591), the deprecated fallback to CIMD.
RFC 9207's `iss` goes on every authorization response, errors included (added by the route:
`with_issuer`). RFC 8707's `resource`, when sent, must name the MCP endpoint, the only resource
tokens are issued for (checked here, not by Authlib).

Written for Authlib 1.9.12 (PM, 23 Dec: no release younger than two weeks). Where 1.9 leaves a
rule to the application, it is here: PKCE S256 required at the authorization request (1.9 lets a
request without a challenge, or without a method, through), a reused code or refresh token
revoking what it gave (1.9 has no hook for it), and a device code working once.

The URI handed to Authlib is built from PUBLIC_BASE_URL (behind the proxy the app itself sees
http), and Authlib's own logger is held at INFO: at DEBUG it logs issued tokens.
"""

from __future__ import annotations

import logging
import uuid
from collections import defaultdict
from collections.abc import Iterable
from datetime import timedelta
from typing import Any

from authlib.oauth2.rfc6749 import (
    AccessDeniedError,
    AuthorizationCodeGrant,
    AuthorizationCodeMixin,
    AuthorizationServer,
    InvalidGrantError,
    InvalidRequestError,
    JsonPayload,
    JsonRequest,
    OAuth2Error,
    OAuth2Payload,
    OAuth2Request,
    RefreshTokenGrant,
    TokenMixin,
    UnauthorizedClientError,
)
from authlib.oauth2.rfc7009 import RevocationEndpoint
from authlib.oauth2.rfc7591 import ClientRegistrationEndpoint, InvalidClientMetadataError
from authlib.oauth2.rfc7591.claims import ClientMetadataClaims, InvalidClaimError
from authlib.oauth2.rfc7636 import CodeChallenge
from authlib.oauth2.rfc7636.challenge import CODE_CHALLENGE_PATTERN
from authlib.oauth2.rfc8628 import (
    DEVICE_CODE_GRANT_TYPE,
    DeviceAuthorizationEndpoint,
    DeviceCodeGrant,
    DeviceCredentialMixin,
)
from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.db.models import Account, ApiKey, OAuthAuthorizationCode, OAuthDeviceCode, OAuthToken

from . import tokens as T
from .clients import (
    ClientInvalid,
    check_redirect_uri,
    clean_text,
    find_client,
    validate_metadata,
)

logging.getLogger("authlib").setLevel(logging.INFO)  # DEBUG lines carry the issued tokens

CODE_SECONDS = 300
DEVICE_SECONDS = 900
DEVICE_INTERVAL = 5


class InvalidTargetError(OAuth2Error):
    """RFC 8707: the resource is not one this server issues tokens for."""

    error = "invalid_target"


AUTHORIZATION_PARAMETERS = (
    "response_type",
    "client_id",
    "redirect_uri",
    "scope",
    "state",
    "code_challenge",
    "code_challenge_method",
    "resource",
)


def authorization_key(payload) -> str:
    """A hash of an authorization request's parameters: the consent form's token is bound to it,
    so a form changed after the page was shown is refused (Authlib 1.9 has no such key)."""
    import hashlib
    import json

    data = {k: payload.datalist.get(k, []) for k in AUTHORIZATION_PARAMETERS}
    return hashlib.sha256(json.dumps(data, sort_keys=True).encode()).hexdigest()


def normalize_user_code(code: str) -> str:
    return "".join(c for c in (code or "").upper() if c.isalnum())


# ---- requests ---------------------------------------------------------------------------------


class _Payload(OAuth2Payload):
    def __init__(self, items: Iterable[tuple[str, str]]):
        lists: dict[str, list[str]] = defaultdict(list)
        for k, v in items:
            lists[k].append(v)
        self._datalist = dict(lists)
        self._data = {k: v[0] for k, v in lists.items()}

    @property
    def data(self):
        return self._data

    @property
    def datalist(self):
        return self._datalist


class Request(OAuth2Request):
    """An OAuth request from parameters already read: the query (authorization endpoint) or the
    form body (token, revocation, device endpoints). Never both mixed."""

    def __init__(self, method: str, uri: str, headers, params: list[tuple[str, str]]):
        super().__init__(method, uri, headers=headers)
        self.payload = _Payload(params)
        self._params = self.payload.data

    @property
    def args(self):
        return self._params

    @property
    def form(self):
        return self._params


class _Json(JsonPayload):
    def __init__(self, data):
        self._value = data

    @property
    def data(self):
        return self._value


class JsonBodyRequest(JsonRequest):
    def __init__(self, method: str, uri: str, headers, data):
        super().__init__(method, uri, headers)
        self.payload = _Json(data)


# ---- models as Authlib sees them --------------------------------------------------------------


class _Code(AuthorizationCodeMixin):
    def __init__(self, row: OAuthAuthorizationCode):
        self.row = row
        self.code_challenge = row.code_challenge
        self.code_challenge_method = row.code_challenge_method

    def get_redirect_uri(self):
        return self.row.redirect_uri

    def get_scope(self):
        return self.row.scope


class _Token(TokenMixin):
    def __init__(self, row: OAuthToken):
        self.row = row

    def check_client(self, client) -> bool:
        return self.row.client_id == client.get_client_id()

    def get_scope(self):
        return self.row.scope


class _Device(DeviceCredentialMixin):
    def __init__(self, row: OAuthDeviceCode):
        self.row = row

    def get_client_id(self):
        return self.row.client_id

    def get_scope(self):
        return self.row.scope

    def get_user_code(self):
        return str(self.row.id)  # the grant is looked up by row, not by the code in clear

    def is_expired(self) -> bool:
        return self.row.expires_at <= T.now()


# ---- grants -----------------------------------------------------------------------------------


class S256Only(CodeChallenge):
    """PKCE on every authorization code, S256 only: a request with no challenge, with "plain",
    or with no method (which means plain) is refused at the authorization request; at the token
    endpoint the verifier is required (public clients) and checked with S256 only."""

    SUPPORTED_CODE_CHALLENGE_METHOD = ["S256"]
    CODE_CHALLENGE_METHODS = {"S256": CodeChallenge.CODE_CHALLENGE_METHODS["S256"]}

    def __init__(self):
        super().__init__(required=True)

    def validate_code_challenge(self, grant, redirect_uri) -> None:
        data, lists = grant.request.payload.data, grant.request.payload.datalist
        for name in ("code_challenge", "code_challenge_method"):
            if len(lists.get(name, [])) > 1:
                raise InvalidRequestError(f"Multiple '{name}' in request.")
        challenge = data.get("code_challenge")
        if not challenge:
            raise InvalidRequestError("Missing 'code_challenge'")
        if not CODE_CHALLENGE_PATTERN.match(challenge):
            raise InvalidRequestError("Invalid 'code_challenge'")
        if data.get("code_challenge_method") != "S256":
            raise InvalidRequestError("Unsupported 'code_challenge_method'")


def _check_resource(server: Server, values: list[str] | None, expected: str, **err) -> None:
    if not values:
        return
    if len(values) > 1 or values[0].rstrip("/") != expected.rstrip("/"):
        raise InvalidTargetError("Tokens are issued for this server's MCP endpoint only.", **err)


class CodeGrant(AuthorizationCodeGrant):
    TOKEN_ENDPOINT_AUTH_METHODS = ["none"]

    def validate_authorization_request(self) -> str:
        redirect_uri = super().validate_authorization_request()
        lists = self.request.payload.datalist
        if len(lists.get("code_challenge", [])) > 1 or len(lists.get("resource", [])) > 1:
            raise InvalidRequestError("A parameter is repeated.", redirect_uri=redirect_uri)
        # RFC 8707: Authlib 1.9 does not know `resource`; it is bound to the code here
        _check_resource(
            self.server, lists.get("resource"), self.server.resource, redirect_uri=redirect_uri
        )
        return redirect_uri

    def save_authorization_code(self, code: str, request) -> None:
        account: Account = request.user
        plan = T.account_plan(self.server.db, account)
        s = self.server
        s.db.add(
            OAuthAuthorizationCode(
                code_hash=T.token_hash(code, s.settings),
                client_id=request.client.get_client_id(),
                account_id=account.id,
                redirect_uri=request.payload.redirect_uri
                or request.client.get_default_redirect_uri(),
                scope=T.grantable(request.scope, plan),
                resource=s.resource,
                code_challenge=request.payload.data["code_challenge"],
                code_challenge_method=request.payload.data["code_challenge_method"],
                expires_at=T.now() + timedelta(seconds=CODE_SECONDS),
            )
        )
        s.db.flush()

    def validate_token_request(self) -> None:
        super().validate_token_request()
        code: _Code = self.request.authorization_code
        _check_resource(
            self.server, self.request.payload.datalist.get("resource"), code.row.resource
        )

    def query_authorization_code(self, code: str, client):
        s = self.server
        row = s.db.scalar(
            select(OAuthAuthorizationCode).where(
                OAuthAuthorizationCode.code_hash == T.token_hash(code, s.settings)
            )
        )
        if row is not None and row.used_at is not None:
            # a used code presented again: what it gave is revoked (OAuth 2.1 4.1.3)
            T.revoke_family(s.db, row.id, "code_reuse")
            return None
        if row is None or row.expires_at <= T.now() or row.client_id != client.get_client_id():
            return None
        return _Code(row)

    def delete_authorization_code(self, authorization_code: _Code) -> None:
        claimed = self.server.db.execute(
            update(OAuthAuthorizationCode)
            .where(
                OAuthAuthorizationCode.id == authorization_code.row.id,
                OAuthAuthorizationCode.used_at.is_(None),
            )
            .values(used_at=T.now())
        ).rowcount
        if not claimed:  # the same code redeemed twice at once: neither keeps the token
            T.revoke_family(self.server.db, authorization_code.row.id, "code_race")
            raise InvalidGrantError("The code was already used.")

    def authenticate_user(self, authorization_code: _Code):
        return self.server.db.get(Account, authorization_code.row.account_id)


class RefreshGrant(RefreshTokenGrant):
    TOKEN_ENDPOINT_AUTH_METHODS = ["none"]
    INCLUDE_NEW_REFRESH_TOKEN = True

    def _row(self, raw: str) -> OAuthToken | None:
        s = self.server
        return s.db.scalar(
            select(OAuthToken).where(OAuthToken.refresh_token_hash == T.token_hash(raw, s.settings))
        )

    def authenticate_refresh_token(self, refresh_token: str):
        row = self._row(refresh_token)
        if row is not None and row.rotated_at is not None:  # reuse: someone else holds it
            T.revoke_family(self.server.db, row.family_id, "refresh_reuse")
            return None
        if (
            row is None
            or row.revoked_at is not None
            or row.refresh_expires_at is None
            or row.refresh_expires_at <= T.now()
        ):
            return None
        return _Token(row)

    def validate_token_request(self) -> None:
        super().validate_token_request()
        # RFC 8707 on refresh too (QA F-036): the token stays bound to its resource
        _check_resource(
            self.server,
            self.request.payload.datalist.get("resource"),
            self.request.refresh_token.row.resource,
        )

    def authenticate_user(self, refresh_token: _Token):
        db = self.server.db
        key = db.get(ApiKey, refresh_token.row.api_key_id)
        if key is None or not key.is_active:
            return None
        return db.get(Account, refresh_token.row.account_id)

    def issue_token(self, user, refresh_token: _Token):
        key = self.server.db.get(ApiKey, refresh_token.row.api_key_id)
        asked = self.request.payload.scope or refresh_token.get_scope()
        plan = T.sync_agent_plan(self.server.db, user, key) if key else "free"
        scope = T.grantable(asked, plan)
        return self.generate_token(user=user, scope=scope, include_refresh_token=True)

    def revoke_old_credential(self, refresh_token: _Token) -> None:
        db = self.server.db
        rotated = db.execute(
            update(OAuthToken)
            .where(OAuthToken.id == refresh_token.row.id, OAuthToken.rotated_at.is_(None))
            .values(rotated_at=T.now())
        ).rowcount
        if not rotated:  # two refreshes with one token at once: neither may keep the grant
            T.revoke_family(db, refresh_token.row.family_id, "refresh_race")
            raise InvalidGrantError("The refresh token was already used.")


class DeviceGrant(DeviceCodeGrant):
    TOKEN_ENDPOINT_AUTH_METHODS = ["none"]

    def query_device_credential(self, device_code: str):
        s = self.server
        row = s.db.scalar(
            select(OAuthDeviceCode).where(
                OAuthDeviceCode.device_code_hash == T.token_hash(device_code, s.settings)
            )
        )
        return _Device(row) if row is not None and row.used_at is None else None

    def query_user_grant(self, user_code: str):
        row = self.server.db.get(OAuthDeviceCode, uuid.UUID(user_code))
        if row is None or row.approved is None or row.account_id is None:
            return None
        return self.server.db.get(Account, row.account_id), bool(row.approved)

    def should_slow_down(self, credential: _Device) -> bool:
        now = T.now()
        last = credential.row.last_polled_at
        credential.row.last_polled_at = now
        self.server.db.flush()
        return last is not None and (now - last).total_seconds() < DEVICE_INTERVAL

    def validate_token_request(self) -> None:
        super().validate_token_request()
        # a device code works once (Authlib 1.9 has no hook for it): claimed before the token
        claimed = self.server.db.execute(
            update(OAuthDeviceCode)
            .where(
                OAuthDeviceCode.id == self.request.credential.row.id,
                OAuthDeviceCode.used_at.is_(None),
            )
            .values(used_at=T.now())
        ).rowcount
        if not claimed:
            raise InvalidGrantError("The device code was already used.")


# ---- endpoints --------------------------------------------------------------------------------


class Revocation(RevocationEndpoint):
    CLIENT_AUTH_METHODS = ["none"]

    def query_token(self, token_string: str, token_type_hint: str):
        """The token, as an access or a refresh token, whatever the hint says (RFC 7009 2.1: the
        hint is optional and only orders the search; QA F-034: Authlib 1.9 searched one column)."""
        s = self.server
        h = T.token_hash(token_string, s.settings)
        columns = [OAuthToken.access_token_hash, OAuthToken.refresh_token_hash]
        if token_type_hint == "refresh_token":
            columns.reverse()
        for column in columns:
            row = s.db.scalar(select(OAuthToken).where(column == h))
            if row is not None:
                return _Token(row)
        return None

    def revoke_token(self, token: _Token, request) -> None:
        T.revoke_family(self.server.db, token.row.family_id, "revoked_by_client")


class DeviceAuthorization(DeviceAuthorizationEndpoint):
    CLIENT_AUTH_METHODS = ["none"]
    EXPIRES_IN = DEVICE_SECONDS
    INTERVAL = DEVICE_INTERVAL

    def authenticate_client(self, request):
        client = super().authenticate_client(request)
        if not client.check_grant_type(DEVICE_CODE_GRANT_TYPE):
            raise UnauthorizedClientError("The client may not use the device flow.")
        _check_resource(self.server, request.payload.datalist.get("resource"), self.server.resource)
        return client

    def get_verification_uri(self) -> str:
        return self.server.origin + "/oauth/device"

    def save_device_credential(self, client_id: str, scope, data: dict) -> None:
        s = self.server
        s.db.add(
            OAuthDeviceCode(
                device_code_hash=T.token_hash(data["device_code"], s.settings),
                user_code_hash=T.token_hash(normalize_user_code(data["user_code"]), s.settings),
                client_id=client_id,
                scope=scope or "",
                resource=s.resource,
                expires_at=T.now() + timedelta(seconds=DEVICE_SECONDS),
            )
        )
        s.db.flush()


class _PublicClientClaims(ClientMetadataClaims):
    """Authlib's client metadata rules, with our redirect URI policy (QA F-036: 1.9 requires a
    host, so a native app's com.example.app:/cb was refused although the contract allows it)."""

    def validate_redirect_uris(self):
        for uri in self.get("redirect_uris") or []:
            try:
                check_redirect_uri(uri)
            except ClientInvalid:
                raise InvalidClaimError("redirect_uris") from None


_LISTS = ("redirect_uris", "grant_types", "response_types", "contacts")
_TEXTS = (
    "client_name",
    "scope",
    "token_endpoint_auth_method",
    "client_uri",
    "logo_uri",
    "tos_uri",
    "policy_uri",
    "software_id",
    "software_version",
    "jwks_uri",
)


def _strings(value):
    if isinstance(value, str):
        yield value
    elif isinstance(value, list):
        for v in value:
            yield from _strings(v)
    elif isinstance(value, dict):
        for k, v in value.items():
            yield from _strings(k)
            yield from _strings(v)


def check_types(data: dict) -> None:
    """The JSON types of the metadata we read, before Authlib iterates them (QA F-036: a number
    for redirect_uris was a 500); no key material (a public client registers none: `jwks` of any
    shape was a 500); and no control character or lone surrogate in any text (round 5). A null
    field is an absent one (round 6: `"jwks": null` was refused); a required one is then missing."""
    for name in [k for k, v in data.items() if v is None]:
        del data[name]
    for name in ("jwks", "jwks_uri"):
        if name in data:
            raise InvalidClientMetadataError(f"{name}: a public client registers no keys.")
    if not all(clean_text(s) for s in _strings(data)):
        raise InvalidClientMetadataError("A field holds a control character or a lone surrogate.")
    for name in _LISTS:
        value = data.get(name)
        if value is not None and (
            not isinstance(value, list) or not all(isinstance(v, str) for v in value)
        ):
            raise InvalidClientMetadataError(f"{name} must be a list of strings.")
    for name in _TEXTS:
        if data.get(name) is not None and not isinstance(data[name], str):
            raise InvalidClientMetadataError(f"{name} must be a string.")


class Registration(ClientRegistrationEndpoint):
    """Dynamic client registration (deprecated by MCP 2026-07-28; kept as a fallback for older
    clients). Open, rate limited per address by the route, public clients only."""

    def __init__(self, server=None):
        super().__init__(server, claims_classes=[_PublicClientClaims])

    def extract_client_metadata(self, request):
        data = request.payload.data
        if not isinstance(data, dict):
            raise InvalidClientMetadataError("The body must be a JSON object.")
        data.setdefault("token_endpoint_auth_method", "none")
        check_types(data)
        return super().extract_client_metadata(request)

    def authenticate_token(self, request):
        return True  # open registration

    def resolve_public_key(self, request):
        return None

    def get_server_metadata(self):
        return self.server.metadata()

    def generate_client_secret(self, request):
        return None  # public clients only

    def generate_client_info(self, request):
        info = super().generate_client_info(request)
        info.pop("client_secret", None)  # public clients: no secret, no expiry for one
        info.pop("client_secret_expires_at", None)
        return info

    def save_client(self, client_info, client_metadata, request):
        from app.db.models import OAuthClient

        try:
            meta = validate_metadata({**client_metadata, "client_id": client_info["client_id"]})
        except ClientInvalid as exc:
            raise InvalidClientMetadataError(str(exc)) from None
        import json

        row = OAuthClient(
            client_id=client_info["client_id"],
            kind="dcr",
            client_name=meta["client_name"],
            metadata_json=json.dumps(meta),
        )
        self.server.db.add(row)
        self.server.db.flush()
        return row


# ---- the server -------------------------------------------------------------------------------


class Server(AuthorizationServer):
    def __init__(self, db: Session, settings: Settings, origin: str):
        super().__init__(scopes_supported=list(T.SCOPES))
        self.db, self.settings, self.origin = db, settings, origin
        self.resource = origin + "/mcp"
        self.register_token_generator("default", self._generate)
        self.register_grant(CodeGrant, [S256Only()])
        self.register_grant(RefreshGrant)
        self.register_grant(DeviceGrant)
        self.register_endpoint(Revocation)
        self.register_endpoint(DeviceAuthorization)
        if settings.oauth_dcr_enabled:
            self.register_endpoint(Registration)

    def metadata(self) -> dict[str, Any]:
        """RFC 8414 authorization server metadata."""
        o = self.origin
        out = {
            "issuer": o,
            "authorization_endpoint": o + "/oauth/authorize",
            "token_endpoint": o + "/oauth/token",
            "revocation_endpoint": o + "/oauth/revoke",
            "device_authorization_endpoint": o + "/oauth/device_authorization",
            "response_types_supported": ["code"],
            "response_modes_supported": ["query"],
            "grant_types_supported": [
                "authorization_code",
                "refresh_token",
                DEVICE_CODE_GRANT_TYPE,
            ],
            "code_challenge_methods_supported": ["S256"],
            "token_endpoint_auth_methods_supported": ["none"],
            "revocation_endpoint_auth_methods_supported": ["none"],
            "scopes_supported": list(T.SCOPES),
            "client_id_metadata_document_supported": True,
            "authorization_response_iss_parameter_supported": True,
            "service_documentation": o + "/developers/#mcp",
        }
        if self.settings.oauth_dcr_enabled:
            out["registration_endpoint"] = o + "/oauth/register"
        return out

    def query_client(self, client_id: str):
        return find_client(self.db, client_id)  # never fetches (routes fetch first, QA F-016)

    def _generate(
        self,
        grant_type,
        client,
        user=None,
        scope=None,
        expires_in=None,
        include_refresh_token=True,
        request=None,
    ) -> dict:
        token = {
            "token_type": "Bearer",
            "access_token": T.new_token(T.ACCESS_PREFIX),
            "expires_in": self.settings.oauth_access_token_seconds,
            "scope": scope or T.BASE_SCOPE,
        }
        if include_refresh_token:
            token["refresh_token"] = T.new_token(T.REFRESH_PREFIX)
        return token

    def save_token(self, token: dict, request) -> None:
        db, settings = self.db, self.settings
        grant_type = request.payload.grant_type
        client = request.client
        if grant_type == "refresh_token":
            old: OAuthToken = request.refresh_token.row
            family, account_id, key_id, resource = (
                old.family_id,
                old.account_id,
                old.api_key_id,
                old.resource,
            )
        else:
            account: Account = request.user
            if grant_type == "authorization_code":
                family, resource = request.authorization_code.row.id, self.resource
            else:  # device code
                family, resource = uuid.uuid4(), request.credential.row.resource
            account_id = account.id
            try:
                key_id = T.grant_key(db, settings, account).id
            except T.NoKeySlot:
                raise InvalidGrantError(
                    "The account has the most keys its plan allows; revoke one to sign in."
                ) from None
        now = T.now()
        refresh = token.get("refresh_token")
        db.add(
            OAuthToken(
                family_id=family,
                client_id=client.get_client_id(),
                account_id=account_id,
                api_key_id=key_id,
                access_token_hash=T.token_hash(token["access_token"], settings),
                refresh_token_hash=T.token_hash(refresh, settings) if refresh else None,
                scope=token.get("scope") or T.BASE_SCOPE,
                resource=resource,
                access_expires_at=now + timedelta(seconds=int(token["expires_in"])),
                refresh_expires_at=now + timedelta(days=settings.oauth_refresh_token_days)
                if refresh
                else None,
            )
        )
        db.flush()

    def create_oauth2_request(self, request):
        return request

    def create_json_request(self, request):
        return request

    def handle_response(self, status, body, headers):
        return status, body, headers

    def send_signal(self, name, *args, **kwargs) -> None:
        return None


__all__ = [
    "AccessDeniedError",
    "InvalidTargetError",
    "JsonBodyRequest",
    "OAuth2Error",
    "Request",
    "Server",
    "normalize_user_code",
]
