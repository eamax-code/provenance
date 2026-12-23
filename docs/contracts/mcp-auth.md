# MCP sign-in: OAuth 2.1 (payments stage 1, 22 Dec 2026)

Status: **contract**. Follows the MCP authorization spec 2026-07-28. Code:
`app/api/routes_oauth.py`, `app/services/oauth/` (Authlib 1.9.12; the rules 1.9 leaves to the application, such as PKCE
S256 at the authorization request, `resource`, `iss`, code and refresh reuse and single-use device
codes, are in `server.py` and the routes), `app/api/routes_mcp.py`.
**`OAUTH_ENABLED`**: unset or blank means **off in production** and on elsewhere (like
`CHAT_ENABLED`; PM, 23 Dec: off at launch until QA passes it, then the PM turns it on). Off, none of
this is mounted: the `/.well-known/oauth-*` documents and every `/oauth/*` page answer **404 to a
GET**, and the `/oauth/*` machine endpoints answer **405 to a POST** (the static site's mount);
`/mcp` takes API keys only, as before. `/account/upgrade` (the checkout URL) is billing's, not
OAuth's, and stays either way.

An agent signs in with the person's `/account/` session and gets the account's plan at once (Free
for a new account). It never holds an API key: **every agent of the account acts through one key**
made for them (`prv_oauth_` prefix, its secret discarded, label "MCP sign-in (agents)"). All agents
of an account share that key's quota and rate limit; it counts toward the plan's keys like any
other (an account already at its limit is told to revoke one before an agent can sign in); its
plan is the account's plan at every request (billing, or a better plan an operator gave a key);
and revoking it on `/account/` ends every agent's access (QA F-019, F-022).

## Discovery

- `GET /.well-known/oauth-protected-resource` (and `.../oauth-protected-resource/mcp`), RFC 9728:
  `{"resource": "<origin>/mcp", "authorization_servers": ["<origin>"], "scopes_supported": [...],
  "bearer_methods_supported": ["header"], ...}`.
- `GET /.well-known/oauth-authorization-server`, RFC 8414: issuer `<origin>` (PUBLIC_BASE_URL),
  `authorization_endpoint` `/oauth/authorize`, `token_endpoint` `/oauth/token`,
  `revocation_endpoint` `/oauth/revoke`, `device_authorization_endpoint`
  `/oauth/device_authorization`, `registration_endpoint` `/oauth/register` (while
  `OAUTH_DCR_ENABLED`), `code_challenge_methods_supported: ["S256"]`,
  `token_endpoint_auth_methods_supported: ["none"]`, `client_id_metadata_document_supported: true`,
  `authorization_response_iss_parameter_supported: true`.

## Clients

- **Client ID Metadata Documents** (preferred): `client_id` is an https URL whose JSON document
  holds `client_id` (itself), `redirect_uris`, optional `client_name`, `grant_types`
  (`authorization_code`, `refresh_token`, `urn:ietf:params:oauth:grant-type:device_code`),
  `token_endpoint_auth_method: "none"`. Fetched only by the authorization and device-authorization
  endpoints, **before any database session is opened** (QA F-016), under SSRF rules: https, a host
  name (no IP literal, localhost or internal suffix), port 443, no credentials or fragment, every
  resolved address public and the connection pinned to it, no redirects, **5 s end to end** (one
  deadline for resolving, connecting and every read), at most 5 KB, JSON only. At most 4 fetches at
  once per process (one more is refused, never queued); at most 20 uncached fetches an hour per
  caller address; a fetched document is kept a day in the database and 5 minutes in memory, a
  failed one a minute in memory.
- **Dynamic client registration** (RFC 7591, deprecated by MCP; a fallback): `POST /oauth/register`
  with JSON metadata; public clients only (no secret is issued); at most 20 an hour per address.
  Fields of the wrong JSON type (a number for `redirect_uris`, ...), key material (`jwks`,
  `jwks_uri`: a public client registers none), a URL that cannot be read (an unclosed `[`, a port
  out of range), and any control character (NUL included) or lone surrogate in any text field are
  `400 invalid_client_metadata`; the same characters in a client document's name refuse it.
  A field sent as `null` counts as absent (`"jwks": null` is fine; `"redirect_uris": null` is
  missing, so `400`).
- `/oauth/authorize` (GET or the consent POST) whose `client_id`, `redirect_uri` or `resource`
  cannot be read answers a plain `400` page (`invalid_request`), never a redirect. A control
  character (NUL included) in a query parameter is refused before that by the API-wide rule
  (F-008): `422 invalid_parameter` naming the parameter, never a redirect either.
- Redirect URIs: https; http only to loopback (any port, RFC 8252 7.3); private-use schemes for
  native apps (reverse-domain, `com.example.app:/cb`; accepted by registration too, QA F-036); never `javascript:`/`data:`/fragments; ASCII only, no spaces, quotes, `;`, `,`,
  `<`, `>` or backslash, and a plain host (the consent page's CSP names it). Matched exactly
  otherwise.

## Authorization code + PKCE

`GET /oauth/authorize?response_type=code&client_id&redirect_uri&scope&state&code_challenge&
code_challenge_method=S256&resource=<origin>/mcp`

- PKCE is required on every request, **S256 only** (`plain`, or a challenge without a method, is
  refused with `invalid_request`).
- `resource` (RFC 8707), when sent, must be `<origin>/mcp` (else `invalid_target`).
- Not signed in: a plain page asks the person to sign in on `/account/` in the same browser and
  reload. Errors are not redirected before sign-in (RFC 9700 4.11.2); an unknown client or an
  unregistered redirect URI is never redirected.
- Signed in: a consent page names the client, the account, the plan and the access granted, with
  Allow and Deny. The form posts back to `/oauth/authorize` and must carry this site's `Origin` and
  a token bound to the browser's session and to the request's parameters.
- The answer is `303` to the redirect URI with `code`, `state` and `iss` (RFC 9207), also on
  errors. Codes last 5 minutes and work once; a second use revokes the tokens the code gave.

`POST /oauth/token` (form): `grant_type=authorization_code`, `code`, `redirect_uri`, `client_id`,
`code_verifier`, optional `resource` (must match). Answer:

```json
{"token_type": "Bearer", "access_token": "pvat_...", "expires_in": 3600,
 "refresh_token": "pvrt_...", "scope": "mcp"}
```

## Tokens

- Opaque, random; only peppered hashes are stored. Never placed in a URL.
- Access tokens last `OAUTH_ACCESS_TOKEN_SECONDS` (at most 3600) and are bound to `<origin>/mcp`;
  `/mcp` refuses a token issued for any other resource.
- Refresh tokens (`OAUTH_REFRESH_TOKEN_DAYS`, 30) rotate on every use (`grant_type=refresh_token`);
  the old access token ends with it. A used refresh token presented again revokes the whole grant
  (reuse detection), as does a race of two refreshes with one token.
- `POST /oauth/revoke` (`token`, `client_id`, optional `token_type_hint`) ends the whole grant:
  an access or a refresh token is found whatever the hint says (the hint only orders the search,
  RFC 7009 2.1; QA F-034), and revoking either ends both. Always `200` for unknown tokens.
- A refresh request that names a `resource` must name the token's own (`<origin>/mcp`), else
  `invalid_target` (QA F-036).
- **Scopes per plan:** `mcp` on every plan; `mcp:analyst`, `mcp:builder`, `mcp:team` for each paid
  plan at or below the account's (pilot counts as Builder; enterprise and internal get all). A grant
  gets what was asked for (everything, when nothing was) within the plan. A refresh never raises
  the scope and drops what a downgraded plan no longer has.

## Device flow (RFC 8628), for CLIs

`POST /oauth/device_authorization` (`client_id`, `scope`, `resource`) answers `device_code`,
`user_code` (XXXX-XXXX), `verification_uri` `<origin>/oauth/device`,
`verification_uri_complete`, `expires_in` 900, `interval` 5. The person opens the page while
signed in, sees the code to compare with the program's (XXXX-XXXX), the client's name and
client_id, and the access, and allows or denies (same origin and session token
rules). The CLI polls `/oauth/token` with `grant_type=urn:ietf:params:oauth:grant-type:device_code`
(`authorization_pending`, `slow_down` faster than the interval, `access_denied`,
`expired_token`); a device code works once.

## On `/mcp`

| Credential | Result |
|---|---|
| `Authorization: Bearer pvat_...` valid for `<origin>/mcp` | The grant's key, plan and scopes |
| Bearer `pvat_...` unknown, expired, revoked or for another resource | `401 invalid_token`, `WWW-Authenticate: Bearer error="invalid_token", resource_metadata="<origin>/.well-known/oauth-protected-resource", scope="mcp"` |
| `X-API-Key` or a bearer API key | As before (each replayed call checks it) |
| None, `MCP_ANONYMOUS_DEMO=true` (default) | The demo key, as published on /developers/ |
| None, `MCP_ANONYMOUS_DEMO=false` | `401 unauthorized` with the same `WWW-Authenticate` (starts the sign-in) |

A tool listed in `routes_mcp.TOOL_PLANS` (empty at launch: every tool is on every plan) needs that
plan. An OAuth caller below it gets **403**, `WWW-Authenticate: Bearer
error="insufficient_scope", scope="mcp mcp:analyst mcp:builder", resource_metadata=...`, and:

```json
{"error": {"code": "insufficient_scope", "message": "...", "required_plan": "builder",
           "required_scope": "mcp:builder", "checkout_url": "<origin>/account/upgrade?plan=builder",
           "request_id": "req_...", "doc_url": "/docs/errors/#insufficient_scope"}}
```

`checkout_url` is null when the account already has the plan (the token predates it: sign in
again). An API-key caller below the plan gets a tool error result naming the plan and the same URL.

`GET /account/upgrade?plan=<plan>&interval=monthly|yearly` is that checkout URL: a person signed in
on `/account/` sees the price (from plans.py) and continues to the provider's checkout; the plan
changes when the payment's webhook arrives.
