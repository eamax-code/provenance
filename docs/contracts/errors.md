# API errors (AV-4)

Every error is one JSON envelope:

```json
{"error": {"code": "invalid_parameter", "message": "limit: Input should be less than or equal to 50",
           "request_id": "req_…", "param": "limit", "doc_url": "/docs/errors/#invalid_parameter"}}
```

- `code`: stable, from the list below. `message`: for people; it can change wording.
- `doc_url`: always; `/docs/errors/#<code>` (the site's page has one anchor per code).
- `param`: the query or path parameter at fault, when one is (`invalid_parameter`,
  `unknown_parameter`, `format`).
- `retry_after`: on `429`, the seconds to wait (also the `Retry-After` header).
- Some codes add fields: `candidates` (`ambiguous_company`), `suggestions`
  (`company_not_found` from an identifier).

Successful keyed responses carry `X-RateLimit-Limit`, `X-RateLimit-Remaining`, `X-RateLimit-Reset`
(seconds) and `X-Quota-Limit`, `X-Quota-Remaining` (the month); demo-key responses the
`X-RateLimit-*` three.

| Code | Status | Meaning |
|---|---|---|
| `missing_api_key` | 401 | No key in `X-API-Key` |
| `invalid_api_key` | 401 | The key is unknown or revoked |
| `unauthorized` | 401 | Not authenticated |
| `invalid_token` | 401 | The OAuth access token is unknown, expired, revoked or for another server (`/mcp`; see `WWW-Authenticate`) |
| `not_signed_in` | 401 | An account page without a session |
| `invalid_link` | 401 | A sign-in link that is unknown, used or expired |
| `forbidden` | 403 | Not allowed (for example a wrong admin token) |
| `demo_scope` | 403 | The demo key covers the showcase companies only |
| `key_required` | 403 | This needs your own key, not the demo key |
| `plan_upgrade_required` | 403 | Not on this key's plan |
| `insufficient_scope` | 403 | The MCP tool needs a higher plan (`required_plan`, `required_scope`, `checkout_url`) |
| `semantic_needs_key` | 403 | Meaning-based search needs your own key |
| `sessions_need_key` | 403 | Saved chats need your own key |
| `not_found` | 404 | No such path |
| `company_not_found` | 404 | No company with that CIK, ticker, ISIN or LEI (`suggestions`) |
| `filing_not_found` | 404 | No filing with that accession number |
| `section_not_held` | 404 | That section of the filing is not stored |
| `changes_not_available` | 404 | No earlier filing to compare with |
| `no_statement_data` | 404 | No figures for that statement |
| `no_segment_data` | 404 | No segment figures |
| `no_ownership_data` | 404 | No 13F holdings for the company |
| `not_going_public` | 404 | The company has no registration on file |
| `manager_not_found` | 404 | No 13F filer with that CIK |
| `instrument_not_found` | 404 | No listed instrument with that ISIN |
| `issuer_not_found` | 404 | No issuer with that LEI |
| `nonprofit_not_found` | 404 | No US exempt organization with that EIN |
| `charity_not_found` | 404 | No Canadian registered charity with that BN |
| `api_key_not_found` | 404 | No such key on the account |
| `no_billing_account` | 404 | The account has not subscribed yet (no billing portal) |
| `watch_not_found` | 404 | No such watch |
| `watchlist_not_found` | 404 | No such watchlist |
| `method_not_allowed` | 405 | The path does not take that method |
| `ambiguous_company` | 409 | A ticker more than one company has (`candidates`) |
| `conflict` | 409 | Conflicts with the current state |
| `payload_too_large` | 413 | The request body is too large |
| `export_limit_exceeded` | 413 | More rows than an export allows |
| `bad_request` | 400 | Malformed request |
| `invalid_signature` | 400 | A billing webhook whose signature or timestamp does not verify |
| `as_of_unavailable` | 400 | A point-in-time screen (as_of) of a metric not offered dated at launch: /v1/stats lists them in features.dated_screen_blocked |
| `invalid_parameter` | 422 | A parameter's value is not accepted (`param`) |
| `unknown_parameter` | 422 | A parameter the endpoint does not take (`param`) |
| `invalid_query` | 422 | The search query cannot be used |
| `invalid_cursor` | 422 | The pagination cursor is not valid |
| `invalid_destination` | 422 | The webhook URL or email is not allowed |
| `csv_not_available` | 422 | `format=csv` on a response that is not a table |
| `watch_limit_reached` | 422 | The plan's watch limit is reached |
| `watchlist_limit_reached` | 422 | The plan's watchlist limit is reached |
| `key_limit_reached` | 422 | The account's key limit is reached |
| `email_delivery_not_configured` | 422 / 503 | Email cannot be sent from this deployment |
| `rate_limited` | 429 | Too many requests; wait `retry_after` seconds |
| `quota_exceeded` | 429 | The plan's quota is used up for the period |
| `stream_limit` | 429 | Too many open event streams |
| `internal_error` | 500 | An unexpected error (the `request_id` finds it) |
| `admin_endpoint_disabled` | 503 | Admin operations are off on this deployment |
| `model_busy` | 503 | The model is answering other questions; retry after `Retry-After` |
| `service_unavailable` | 503 | A dependency is not answering |
| `billing_not_enabled` | 503 | Billing is not enabled on this deployment |
