# Payments stage 1: hand-off (22 Dec 2026; QA rounds 1 to 5, 23 Dec)

## Branch and commits

Branch `worktree-agent-a85c2a686de144f43` (worktree `.claude/worktrees/agent-a85c2a686de144f43`),
on top of `cfa40a3`. Not pushed, not merged.

- `75a0dc7` Payments stage 1: billing, entitlements, endpoints, OAuth 2.1 for MCP (code + tests +
  errors.md/errors page)
- `eca3037` Contracts: docs/contracts/billing.md, mcp-auth.md, README rows, mcp-v2 note
- `d3b6bd8` Hand-off
- `ce4cccb` QA round: fixes for F-016 to F-026, OAUTH_ENABLED off in production by default,
  /account/upgrade out of the OAuth router (code, tests, contracts, env examples)
- `dc2f98a` Hand-off: the QA round table
- `a0537f6` QA round 3 (F-027 to F-031, F-033) and the port to Authlib 1.9.12
- `d1bb018` Hand-off: round 3 and the Authlib note
- `b185e70` QA round 4 (F-034 to F-036); then this hand-off's round 4 table
- `cd2779e` Hand-off: round 4 table
- `a68e819` QA round 5 (S4s: no 500 from a stranger's URL or text; billing.md on Free keys);
  then this hand-off's round 5 table
- `47afe2d` QA round 6: null as absent at registration, and the round 6 note
- (next) QA round 7: F-039, the webhook concurrency cap, and this hand-off's note

## Before landing (read this first)

1. **Dependency:** `authlib==1.9.12` is in pyproject.toml (PM, 23 Dec: 1.10.0 was two days old;
   no release that new ships). It is not in the main `.venv`. The gate
   (`scripts/gate/run_pg_gate.sh`) uses `$R/.venv`, so install it there first:
   `uv pip install --python .venv/bin/python authlib==1.9.12`. It brings `cryptography` (51.0.1)
   and `joserfc` (1.8.0) as its own dependencies; nothing else is new. Every test in this hand-off
   ran on 1.9.12 (the worktree's own venv). Where 1.9 has no API, our code does it (see the round 3
   table): RFC 8707 `resource`, PKCE S256 at the authorization request, `iss`, code and refresh
   reuse, single-use device codes, no redirect before sign-in, and the consent form's binding.
   The device flow is kept: it runs on 1.9.12.
2. **Migration re-parent:** `1b8bf8fe9688_billing_and_oauth.py` has `down_revision =
   "ae5ac19e543a"`. The held migration `f6b8d0c2e4a7` also sits on `ae5ac19e543a` uncommitted, so
   landing both gives two heads (schema_guard refuses that). Re-parent one onto the other (e.g. set
   this one's `down_revision = "f6b8d0c2e4a7"`), and apply the create-table migration with the code.
3. **Full suite not run.** The PM stopped my full run (another gate, load 14); I ran only single
   files under `nice -n 19` after that. Both of my full-suite attempts used **SQLite only**
   (`TEST_DATABASE_URL` unset), never `provenance_test`, never PostgreSQL. The lander's PostgreSQL
   gate is the first full run, and the first PostgreSQL run of these tests.
4. **Deviation: billing routes are not in /openapi.json.** `tests/integration/test_accounts.py`
   asserts that no `/v1/account` path is in the public reference (cookie-only, site-internal), and
   the generated SDKs send X-API-Key and could not call them. So `routes_billing` has
   `include_in_schema=False`, like every account route, and `docs/contracts/billing.md` is the
   reference. To put them in the OpenAPI: drop `include_in_schema=False`, change that assertion,
   add a `billing` tag to `OPENAPI_TAGS` and a cookie security scheme in `custom_openapi`, run
   `scripts/gen_sdks.py`.

## Files

New:
- `app/services/billing/` `__init__.py` (get_provider), `base.py` (interface, shapes, URL check),
  `catalog.py` (plans.py to provider ids, launch rules, Stripe catalog check), `stripe.py`,
  `polar.py`, `service.py` (entitlements, webhooks, grace sweep)
- `app/services/oauth/` `server.py` (Authlib integration: grants, endpoints), `clients.py`
  (CIMD fetch under SSRF rules, DCR metadata, redirect policy), `tokens.py` (hashing, scopes per
  plan, grant keys, validation, purge), `pages.py` (plain consent/device/upgrade pages)
- `app/api/routes_billing.py`, `app/api/routes_oauth.py`, `app/schemas/billing.py`
- `app/db/migrations/versions/1b8bf8fe9688_billing_and_oauth.py`
- `scripts/billing_catalog.py`, `scripts/billing_reconcile.py`
- `tests/integration/test_billing.py` (15), `tests/integration/test_oauth.py` (23),
  `tests/unit/test_billing_providers.py` (10), `tests/unit/test_oauth_clients.py` (20)
- `docs/contracts/billing.md`, `docs/contracts/mcp-auth.md`, `PAYMENTS_HANDOFF.md`

Changed:
- `app/core/config.py` (billing and OAuth settings, `billing_problem`, warnings)
- `app/db/models.py` (7 tables), `app/main.py` (routers; CIMD fetcher on app.state)
- `app/api/routes_mcp.py` (OAuth auth, 401/403, `TOOL_PLANS`), `app/api/dependencies.py`
  (`oauth_key_id` context variable for the grant's key)
- `app/api/routes_account.py` (new keys get the billed plan; MCP grant keys not counted against the
  key limit; Origin now required on cookie changes)
- `app/jobs/poll_sec.py` (daily: OAuth purge, grace-period sweep)
- `docs/contracts/errors.md`, `site/docs/errors/index.html` (5 codes: `billing_not_enabled`,
  `no_billing_account`, `invalid_signature`, `invalid_token`, `insufficient_scope`),
  `docs/contracts/README.md`, `docs/contracts/mcp-v2.md`
- `.env.example`, `deploy/.env.prod.example` (names only), `pyproject.toml`

## Self-serve Free sign-up: what exists

Already self-serve, kept as is: `/account/` emails a one-time link (`POST /v1/account/sign-in`,
console backend in dev, SMTP/SES in production); opening it creates the account and the session
(`/v1/account/verify`); `POST /v1/account/keys` then issues a Free key at once, no operator. (The
separate `/v1/developer/key-requests` form is the operator-approved path for people without an
account.) Changed only: a key created there now starts on the account's billed plan, and MCP
sign-in keys do not count against the key limit. An agent gets Free at once through OAuth.

## How to configure test mode

`.env` (never committed), all sandbox values:

```
BILLING_PROVIDER=stripe
STRIPE_SECRET_KEY=sk_test_...            # sandbox secret key
STRIPE_WEBHOOK_SECRET=whsec_...          # from `stripe listen --forward-to localhost:8000/v1/billing/webhooks/stripe`
BILLING_PRICE_ANALYST_MONTHLY=price_...  # six sandbox prices: 3900/3100*12 ... see below
BILLING_PRICE_ANALYST_YEARLY=price_...
BILLING_PRICE_BUILDER_MONTHLY=price_...
BILLING_PRICE_BUILDER_YEARLY=price_...
BILLING_PRICE_TEAM_MONTHLY=price_...
BILLING_PRICE_TEAM_YEARLY=price_...
BILLING_LAUNCH_COUPON_ANALYST=...        # sandbox coupons (only used once plans.LAUNCH_STARTS is set)
BILLING_LAUNCH_COUPON_BUILDER=...
BILLING_LAUNCH_COUPON_TEAM=...
ON_DEMAND_INGESTION_ENABLED=false
EMAIL_PROVIDER=console
```

Then `python scripts/billing_catalog.py` (reads the prices and coupons, exits 0 when they match
plans.py). A test-mode key in production logs a startup warning. Stripe test cards complete the
checkout; `stripe trigger` can send events. Polar: `BILLING_PROVIDER=polar`, `POLAR_SERVER=sandbox`,
`POLAR_ACCESS_TOKEN`, `POLAR_WEBHOOK_SECRET`, product ids in `BILLING_PRICE_*`, discount ids in
`BILLING_LAUNCH_COUPON_*`.

## Tests

`.venv/bin/pytest -q tests/integration/test_billing.py tests/integration/test_oauth.py
tests/unit/test_billing_providers.py tests/unit/test_oauth_clients.py`: **68 passed** (SQLite) in round 1; **85** after the QA round (see below).
Also run singly and green after the changes: test_accounts (13), test_mcp (12), test_mcp_v2 (43),
test_error_docs (2), test_alerts (8), test_deploy_files (11), test_migrations (3, upgrade/downgrade
on SQLite), test_key_material, test_security_headers (12), test_strict_parameters,
test_site_pages (17), test_operation_ids, test_sdks, test_head_requests, test_quality_and_retention
(12), test_schema_guard. `ruff format --check` and `ruff check` clean on every touched file.

**Each gate proved once:** a harness broke 41 gates one at a time (PYTHONDONTWRITEBYTECODE=1),
ran the test that covers each, and restored the file. Every one failed its test, after three tests
were strengthened when their first mutation survived (public IP literal client_id, an over-5-KB
valid JSON document, a 302 carrying a JSON body, a subscription id with a path in it). That
strengthening found one real bug: the "client_id must not be an IP literal" check never fired
(`ClientInvalid` is a `ValueError` and was raised inside `except ValueError`); fixed. The duplicate-
webhook pre-check is backed by the unique row: removing only the pre-check still passes (by
design); removing both fails the test.

Not run: the full suite, any PostgreSQL run (including the concurrent duplicate-delivery race on
the unique constraint, which only PostgreSQL exercises for real), a live Stripe or Polar call.

## Security review (my diff, as an attacker)

| Area | Finding | Fix / state |
|---|---|---|
| Webhook forgery | Signature over the raw body, constant-time compare of every `v1`; no secret configured never verifies | Tested: wrong secret, changed body, v0 only, no header |
| Webhook replay | Timestamp tolerance 300 s both ways; event id unique per provider | Tested: old/future timestamps, same event twice |
| Duplicate delivery race | Pre-check plus unique (provider, event_id) row in the same transaction as the effects; the loser rolls back and answers `duplicate` | Sequential test only; PostgreSQL race untested |
| Out-of-order events | An older event could overwrite a newer state | Fixed: `last_event_at`; older events recorded `stale` |
| Plan escalation by webhook | Plan comes only from a configured price id; unknown price or account = ignored; a subscription never moves accounts | Tested |
| Plan escalation by client | Checkout body is `extra=forbid`; plan/interval only pick a configured price; nothing changes until the signed webhook | Tested (`price_id`, `enterprise`, `pilot`) |
| Path injection via event | `fetch_subscription` used an event's id in a URL path | Fixed: strict id pattern (`sub_[A-Za-z0-9]`); tested |
| Open redirect (billing) | `return_path` allow-listed (`/account/`, `/plans/`, `/oauth/`, no `//`, no dots); origin from PUBLIC_BASE_URL; provider URLs must be https on the provider's own hosts | Tested incl. `checkout.stripe.com.evil.example` |
| Open redirect (OAuth) | Registered redirect URIs only, exact (loopback port only); errors never redirected before sign-in (RFC 9700) or for unknown clients/URIs | Tested |
| CSRF (billing, forms) | Billing POSTs require this site's Origin/Referer; consent, device and upgrade forms also need an HMAC token bound to the session (and to the request's parameters) | Tested |
| CSRF (existing account routes) | `_same_origin` let a request with neither Origin nor Referer through | Fixed: now refused; browsers always send Origin on POST/PATCH/DELETE; tested |
| PKCE downgrade | `plain`, missing method, missing challenge all refused; verifier required | Tested |
| Token audience | Token row stores the resource; `/mcp` refuses others; `resource` param checked at authorize and token | Tested |
| Refresh tokens | Rotation; reuse or a concurrent double refresh revokes the family; refresh token as bearer refused | Tested |
| Code reuse | Second redemption revokes the tokens it gave | Tested |
| CIMD SSRF | https name only (no IP literal, localhost, internal suffixes, port, credentials, dot segments), all resolved addresses public, pinned connection with SNI, no redirects, 5 s, 5 KB, JSON only, own client_id; fetches limited to 20 an hour per address | Tested (the literal check was broken, fixed) |
| Secrets in logs | Authlib logs issued tokens at DEBUG | Fixed: `authlib` logger pinned at INFO; tested. Stripe errors log type/code only; tokens stored as peppered hashes; no secret in URLs or argv |
| Clickjacking | Consent pages keep `frame-ancestors 'none'`/X-Frame-Options DENY; CSP form-action widened only to the client's redirect origin | Tested |
| Device-code phishing | A victim could be sent a `verification_uri_complete` link | Mitigated by the confirm page (client name, "only if you started this") and lookups limited 30/hour per address; residual risk inherent to RFC 8628 |
| DCR abuse | Open registration grows a table | 20 registrations an hour per address; public clients only; `OAUTH_DCR_ENABLED=false` turns it off |

## QA round (23 Dec): findings, fixes and tests

QA's review of `d3b6bd8` (provenance-review/2026-12-22/qa/findings.md, F-016 to F-026; repro
`qa/pay_attack.py`). Every test below was proved red without its fix: a harness put the old
behaviour back one fix at a time (PYTHONDONTWRITEBYTECODE=1), ran the test, saw it fail, and
restored the file (22 of 22 red; the first F-016 test stayed green because it watched the fixture's
engine, not the app's pool; it now reads `pool.checkedout()` and goes red).

| Finding | Fix | Test (red before, green after) |
|---|---|---|
| F-016 S1: CIMD fetch held a DB connection; 5 s per read | `prefetch_client` fetches before any session (short sessions only to read/store the cache); async `CimdFetcher` with one 5 s deadline (`asyncio.timeout`), at most 4 at once per process (refused, not queued), good answers cached 5 min, failures 1 min; per-address cap kept; Authlib's `query_client` never fetches | `test_oauth.py::test_slow_client_documents_hold_no_connection_and_stop_at_the_deadline` (8 slow documents: 0 connections out, an unrelated search answers, each authorize ends ≤ 2.5 s); `test_oauth_clients.py::test_one_deadline_for_the_whole_fetch_even_a_slow_drip`, `::test_reads_at_once_are_capped_and_answers_cached`; `test_oauth.py::test_a_failed_document_is_cached` |
| F-017 S2: same-second events undid each other | Every subscription/invoice/checkout event reads the subscription back from the provider and applies that; idempotency per event id kept | `test_billing.py::test_events_of_the_same_second_cannot_undo_each_other` (QA's B1, B2) |
| F-018 S2: rotated price id froze old subscribers | Known subscription with an unconfigured price keeps its stored plan and applies status; unknown price never creates a plan | `test_billing.py::test_a_rotated_price_id_still_applies_status_and_never_grants` (B3) |
| F-019 S2: quotas multiplied by clients | One agents' key per account (shared quota and rate limit), counted toward the plan's keys; consent refuses when no slot | `test_oauth.py::test_every_agent_of_an_account_shares_one_key_and_one_quota` (4 clients, one Free quota), `::test_the_agents_key_counts_toward_the_plans_keys` |
| F-020 S3: grace errors | Fixed by the read-back; grace only for a subscription that was paid (`was_entitled`) | `test_billing.py::test_invoice_events_in_any_order_keep_the_grace_right` (B4, B5) |
| F-021 S3: launch offer | Offer kept after an unfinished first checkout (`was_entitled`); shown only for plans with a coupon (`launch_offer_plans`); `billing_catalog.py` reports a missing coupon | `test_billing.py::test_launch_coupon_only_monthly_first_paid_subscription_inside_the_window` (B6), `::test_the_offer_is_not_shown_without_its_coupon` (B7); `test_billing_providers.py::test_the_catalog_check_finds_every_mismatch` |
| F-022 S3: revoked pilot plan lived on | The agents' key takes the account's plan at every MCP request and refresh | `test_oauth.py::test_the_agents_plan_follows_the_account_and_a_revoked_source_key` (O2, P2) |
| F-023 S3: two checkouts, two subscriptions | `billing_checkouts` table: same plan reuses the open checkout, another plan expires it first (409 if it cannot); one Stripe customer per account made before the first checkout; account row locked | `test_billing.py::test_one_open_checkout_per_account` (B6, B8) |
| F-024 S3: unfinished checkout downgraded an operator key | Keys rise to the entitled plan; fall only from a plan a paid subscription gave | `test_billing.py::test_an_unfinished_checkout_never_moves_a_key` (B9) |
| F-025 S3: device page showed no code | Code (XXXX-XXXX) and client_id on the page | `test_oauth.py::test_the_device_page_shows_the_code_and_the_client` (O6) |
| F-026 S4: odd input | `t=` longer than 12 digits refused (was 500); CSRF compared as bytes (non-ASCII was 500); redirect URIs: ASCII, no spaces/quotes/`;`/`,`/`<>`/backslash, plain host, and the CSP source rebuilt from checked parts (never a bare `https:`); billing-off 503 resolved before the sign-in check | `test_billing.py::test_webhook_signature_is_checked_before_anything`, `::test_billing_off_answers_503_everywhere_even_signed_out` (B10, B11); `test_oauth.py::test_odd_input_is_refused_not_an_error` (O4, O5) |
| PM: OAUTH_ENABLED | `bool | None`, `oauth_on` = not production when unset or blank (env_ignore_empty) | `test_oauth.py::test_oauth_is_off_in_production_unless_turned_on` (missing, blank, true, false) |
| PM: routes absent when off; upgrade link kept | OAuth router mounted only when on; `/account/upgrade` moved to `app/api/routes_upgrade.py`, always mounted | `test_oauth.py::test_oauth_off_keeps_mcp_on_api_keys` (GETs 404, POSTs 405, upgrade 200) |

Migration `1b8bf8fe9688` grew in this round (not yet applied anywhere): `billing_subscriptions.
was_entitled` and the `billing_checkouts` table. Still `down_revision = ae5ac19e543a`; the
re-parent note above stands.

Tests after the round, single files under `nice -n 19` on SQLite (no full suite, no PostgreSQL,
as instructed): test_billing 19, test_oauth 34, test_billing_providers 10, test_oauth_clients 22
(85 payment tests), plus test_accounts 13, test_mcp 12, test_mcp_v2 43, test_error_docs 2,
test_migrations 3, test_alerts 8, test_strict_parameters 2, test_key_material 1,
test_deploy_files 11, test_security_headers 12, test_site_pages 17, test_quality_and_retention 12,
test_schema_guard 3, test_operation_ids 2, test_sdks 4: all green. ruff format and check clean on
every touched file.

## QA round 3 (23 Dec): findings, fixes and tests

QA's re-review of `dc2f98a` passed F-016, F-018 to F-022, F-024 to F-026 and OAuth off by default.
Left: F-027, F-028 (S2), F-029 to F-031 (S3), F-033 (S4); F-032 (quota reset on key remake) is
in main code and pv's. Every test below was proved red without its fix (harness: the old
behaviour put back one fix at a time, PYTHONDONTWRITEBYTECODE=1, file restored after); 21 of 21
red, the device one after its mutation was corrected to remove the claim rather than its error.

| Finding | Fix | Test (red before, green after) |
|---|---|---|
| F-027 S2: a switch or cancel did not lower the key | `api_keys.billing_plan` (migration, same revision) records the plan billing set; billing moves only such keys and Free keys, both ways; hand-set keys never | `test_billing.py::test_a_switch_and_a_cancel_lower_the_key_and_hand_set_keys_stay` (QA N1: Team → Analyst → cancel ends on Free; a hand-set Builder key stays) |
| F-028 S2: an older read saved after a newer one | (1) the subscription row is locked (a no-op `UPDATE`: row lock on PostgreSQL, write lock on SQLite) and Stripe read inside the lock; (2) `billing_subscriptions.state_read_at` keeps when the saved read started, and an older read is `stale`; (3) a daily reconcile in the poller's purge (only while billing is on) and `scripts/billing_reconcile.py` read back every subscription not canceled | `::test_two_deliveries_at_once_end_on_what_stripe_holds` (red without the lock: the second read no longer waits); `::test_an_older_read_is_never_saved_over_a_newer_one`; `::test_the_daily_reconcile_corrects_a_lost_delivery` (also: no provider call while billing is off) |
| F-029 S3: checkout held a connection, no limit | The session is committed before every provider call (checkout and portal); one checkout at a time per account, 10 a minute per account, 8 at once per process; 429 beyond | `::test_no_connection_is_held_while_stripe_answers_a_checkout` (pool checked out = 0 at every Stripe call), `::test_checkouts_are_rate_limited_and_one_at_a_time_per_account` |
| F-030 S3: a failed switch left a dead "open" checkout | Before reuse or close, the provider's checkout status is read (expired: replaced; paid: 409); a closed checkout is saved closed at once, before the next call | `::test_a_failed_switch_never_leaves_a_dead_checkout` (QA N2) |
| F-031 S3: a new subscription while one is past due | Checkout refused (409, "pay or cancel it in the portal") while any subscription is `past_due` or `unpaid` | `::test_no_new_checkout_while_a_subscription_is_past_due` (QA N3) |
| F-033 S4: the hourly document limit skipped after the cache expired | The limit is skipped only for an unexpired cached answer | `test_oauth.py::test_the_hourly_document_limit_holds_after_the_cache_expires` (QA N6) |
| PM: Authlib 1.9.12 | Pinned; `resource` checked in `CodeGrant.validate_authorization_request` and at the token endpoint; PKCE S256 required by `S256Only.validate_code_challenge`; `iss` added by the route (`with_issuer`, 303); code reuse revokes in `query_authorization_code`, refresh reuse in `authenticate_refresh_token`, device codes claimed once in `DeviceGrant.validate_token_request`; errors not redirected before sign-in; the consent token bound to our own `authorization_key` | Mutations each red: `test_pkce_is_s256_and_always_required` (×2), `test_a_code_works_once_and_a_second_use_revokes_what_it_gave`, `test_refresh_rotates_and_a_reused_refresh_token_ends_the_grant`, `test_device_flow_for_clis`, `test_tokens_are_for_this_mcp_endpoint_only`, `test_code_flow_gives_a_short_resource_bound_token_that_mcp_accepts` (iss), `test_signed_out_unknown_clients_and_strange_redirects_never_redirect`, new `test_a_consent_form_changed_after_it_was_shown_is_refused` (QA O7) |

The migration `1b8bf8fe9688` changed again (not applied anywhere): `api_keys.billing_plan` (an
added column on an existing table, dropped in a batch on downgrade), and
`billing_subscriptions.state_read_at`. Still `down_revision = ae5ac19e543a`; the re-parent note
stands. `alembic upgrade head` and `downgrade base` pass on SQLite (test_migrations).

Tests after round 3, on Authlib 1.9.12, single files under `nice -n 19`, SQLite (no full suite,
no PostgreSQL, no `provenance_test`): test_billing 27, test_oauth 36, test_billing_providers 10,
test_oauth_clients 22 (95 payment tests); also test_accounts 13, test_mcp 12, test_mcp_v2 43,
test_error_docs 2, test_migrations 3, test_alerts 8, test_strict_parameters 2, test_key_material
1, test_deploy_files 11, test_security_headers 12, test_site_pages 17, test_quality_and_retention
12, test_schema_guard 3, test_operation_ids 2, test_sdks 4, test_revoke_api_key 1: all green.

## QA round 4 (23 Dec): findings, fixes and tests

QA passed round 3 on SQLite (F-027, F-029 to F-031, F-033, F-016 again, the F-028 races 3 of 3,
and the reconcile repairing a lost cancel). Three items left; each fix's test proved red without
it (5 of 5 red).

| Finding | Fix | Test (red before, green after) |
|---|---|---|
| F-034 S2: /oauth/revoke did nothing for a refresh token with no hint or the wrong hint (missed in the move to Authlib 1.9.12, whose revocation searches one token type) | `Revocation.query_token` searches access and refresh hashes whatever the hint says; the hint only orders the search (RFC 7009 2.1). Revoking either ends the grant's pair | `test_oauth.py::test_revocation_finds_either_token_whatever_the_hint` (6 cases: access and refresh, each with no hint, the wrong hint, the right hint; red on the 3 the old code missed) |
| F-035 S3: a billing-set key an operator moved to pilot was reverted by the next event | Billing moves a key only while `key.plan == key.billing_plan`; otherwise the marker is cleared and the key is the operator's from then on | `test_billing.py::test_a_billing_key_an_operator_moved_is_the_operators` |
| F-036 S4: DCR 500 on a number for `redirect_uris` | JSON types checked before Authlib reads them (lists of strings, strings): 400 `invalid_client_metadata` | `test_oauth.py::test_registration_checks_types_and_takes_native_app_schemes` |
| F-036 S4: reverse-domain schemes refused at DCR | Authlib 1.9's claims want a host; our claims class applies the contract's redirect policy instead | same test (registers `com.example.app:/cb`, consent page CSP names `com.example.app:`) |
| F-036 S4: a refresh naming another resource was accepted | `RefreshGrant.validate_token_request` checks `resource` against the token's own: `invalid_target` | `test_oauth.py::test_a_refresh_for_another_resource_is_refused` |

Tests after round 4 (Authlib 1.9.12, single files, `nice -n 19`, SQLite): test_oauth 44,
test_billing 28, test_oauth_clients 22, test_billing_providers 10 (104 payment tests), plus
test_accounts 13, test_mcp 12, test_error_docs 2, test_migrations 3: all green. ruff clean.

## QA round 5 (23 Dec): the last S4s

QA passed round 4 (no S1, S2 or S3 open). Last S4s, fixed before sign-in is ever switched on.
QA's repro `qa/pay_attack4.py` (T1, T3, T6, U1) was run against the fix: no 500 left (T3: 14
fields x 11 wrong values, answers only 201 and 400; T6: every raw body 400, 413 or 201; U1: every
broken address 400). Each new test proved red without its fix (5 of 6; the sixth, URL-safe
redirect matching, is a second layer behind the authorize pre-check, which is red on its own).

| Item | Fix | Test (red before, green after) |
|---|---|---|
| 1. An operator moves a billing-set key to Free and billing raises it again | Code kept (Free stays billable by design); billing.md corrected: "to pin a key, an operator uses a non-billable plan (pilot, enterprise or internal); a key on Free follows the account's subscription" | QA T1 confirms the documented behaviour (pilot, enterprise, internal, team, analyst stay; Free follows) |
| 2. /oauth/register 500s: jwks of the wrong type, "http://[bad/", a lone surrogate in client_name | Public clients register no key material: `jwks` and `jwks_uri` are refused (400; stricter than a type check, and they had no use); every URL through `safe_split` (ValueError caught); every text checked for control characters and lone surrogates | `test_oauth.py::test_registration_refuses_keys_unreadable_urls_and_control_characters` |
| 3. /oauth/authorize 500s signed in: an unclosed "[" in redirect_uri or client_id, a NUL, port 99999 in client_id | One helper, `clients.safe_split`, used by every URL parse in the OAuth code; `routes_oauth.unreadable` checks client_id, redirect_uri and resource before Authlib and answers a plain 400 `invalid_request` page (GET and the consent POST), never a redirect | `test_oauth.py::test_authorize_answers_400_to_an_unreadable_url_signed_in` |
| 4. Control characters and surrogates in text fields | Refused at registration in every text field (NUL and other C0 controls, DEL, lone surrogates), as the API does elsewhere (F-008); a client document's name too. Accented and CJK names stay accepted | same registration test; `::test_a_client_document_with_a_control_character_in_its_name_is_refused` |

Tests after round 5 (Authlib 1.9.12, single files, `nice -n 19`, SQLite): test_oauth 47,
test_billing 28, test_oauth_clients 22, test_billing_providers 10 (107 payment tests), plus
test_accounts 13, test_mcp 12, test_security_headers 12: all green. ruff clean.

## QA round 6 (23 Dec): null as absent

QA passed round 5 and closed F-036. Last item (S4): registration refused `"jwks": null`. A null
field now counts as absent, for `jwks`, `jwks_uri` and every optional field; a null required
field (`redirect_uris`) is still missing (400). Test
`test_oauth.py::test_registration_treats_null_as_absent`: red before the fix (400 "a public client
registers no keys"), green after. test_oauth 48 passed (Authlib 1.9.12, `nice -n 19`, SQLite).

## QA round 7 (23 Dec): F-039 on PostgreSQL

QA ran `47afe2d` on PostgreSQL: F-028 and F-029 pass. New S3, F-039: 20 concurrent deliveries for
one subscription with Stripe slow (3 s) took all 15 pooled connections (an unrelated search waited
17.7 s).

- **Fix:** at most `WEBHOOKS_AT_ONCE = 4` deliveries are processed at once per worker
  (`app/api/routes_billing.py`, a non-blocking semaphore). One more answers `503` with
  `Retry-After: 5` at once, before any database work (no connection is taken while refused), and
  Stripe delivers it again. The session is closed before the slot is freed.
- **Kept the row lock across the Stripe read (my call).** A re-check-after-read would compare our
  own clock's read times, and those cannot order two reads of Stripe's state: a read that starts
  first can be served later and be the newer one, and would then be thrown away as "older". The
  lock orders the reads themselves. With the cap, the lock holds at most 4 connections per
  worker. F-028's tests are unchanged and pass.
- **Test:** `test_billing.py::test_a_storm_of_deliveries_never_starves_the_pool`: 12 deliveries at
  once, Stripe at 0.3 s. At most 5 connections are out at any Stripe read (4 deliveries plus the
  probe), a keyless search answers in under a second, some deliveries get 503, and redelivering
  each 503 applies it once (`duplicate: false`; every event recorded once; the key ends on Team).
  Red without the cap (cap raised to 100: 11 connections out, no 503), green with it. On SQLite
  the probe is keyless: a keyed request also writes `last_used_at`, which SQLite serialises behind
  the deliveries' write lock (PostgreSQL locks rows only; QA measures that there).
- Runs (Authlib 1.9.12, single files, `nice -n 19`, SQLite): test_billing 29, test_oauth 48,
  test_billing_providers 10, test_accounts 13: all green; ruff clean.

## Known gaps

- **Polar is untested against a live sandbox** (field names from its docs; mocked only). The
  catalog check covers Stripe only.
- **MPP / per-call payments** are out of scope (later). x402 not touched.
- `TOOL_PLANS` is empty: every MCP tool is on every plan (plans differ in limits), so the 403
  step-up is built and tested but fires for no tool until the owner names gated tools.
- `MCP_ANONYMOUS_DEMO=true` by default keeps the published behaviour (no credential = demo key on
  /mcp). MCP clients only start OAuth on a 401, so set it **false at go-live** (owner/PM decision;
  /developers/ and llms.txt then need their "without a key, the demo limits apply" lines changed).
- Sign-in handoff is manual: the OAuth/upgrade pages ask the person to sign in on /account/ and
  reload (no `next=` return yet; UI work below).
- **OAuth is off in production** until the PM sets `OAUTH_ENABLED=true` after QA passes this round.
- Agents share one key per account: revoking it on /account/ ends every agent at once (individual
  agents are ended with `/oauth/revoke`, or by a future per-grant list in the UI).
- Billing moves only keys it set (`api_keys.billing_plan`) and Free keys. A Free key an operator
  meant to stay Free is raised when the account pays (it was Free; nobody can tell it apart).
- The webhook holds the subscription's row lock (and so a connection) while Stripe answers the
  read-back: Stripe is trusted, 10 s timeout, and these requests come from Stripe only.
- The checkout limits are per process (two workers: up to 2 checkouts at once per account, 16
  per server). Two checkouts racing in two workers could both create a session at Stripe; both
  share the account's one customer, and the next attempt closes the older one.
- The daily reconcile runs in the poller's purge (up to a day late); it skips nothing that has not
  ended, and a provider failure is counted and retried the next day.
- PostgreSQL never ran: the row lock (`UPDATE ... ` on the subscription), the account customer's
  unique constraint and the concurrent-delivery behaviour were tested on SQLite only, whose single
  writer serialises them; the gate's PostgreSQL run is their first.
- Polar has no documented early close for a checkout: a second checkout for another plan answers
  409 until the first expires.
- Grace-period expiry runs in the daily purge (up to a day late) and on every later event.
- Opaque tokens, not JWTs (stored hashed, as asked); the resource server is this app.

## UI spec (for ui)

1. **Pricing (home, /plans/):** each paid plan's button. Signed out: link to `/account/?next=`
   (needs `next` support) or straight to `/account/upgrade?plan=<plan>&interval=<monthly|yearly>`,
   which works signed in or not. Signed in: `POST /v1/account/billing/checkout {plan, interval,
   return_path: "/account/"}` from the page (same-origin fetch, JSON) and `location = url`.
   Enterprise stays "Contact us". Show the launch price only when `launch_offer_available` (from
   `GET /v1/account/billing`) or, signed out, from /v1/public/plans as today.
2. **Account page, Billing section:** `GET /v1/account/billing` (503 `billing_not_enabled`: hide
   the section). Show plan, interval, status, "Renews on {renews_at}" or "Ends on
   {current_period_end}" when `cancel_at_period_end`, launch price "until {launch_offer_ends_at}",
   a payment-problem banner with `grace_until`. Buttons: "Manage billing" (`can_manage`) →
   `POST /v1/account/billing/portal {return_path: "/account/"}` → `location = url`;
   "Upgrade" → checkout as above. Handle `?checkout=success` (message "Payment received; your
   plan updates in a few seconds", then poll `GET /v1/account/billing` a few times) and
   `?checkout=cancelled`.
3. **Keys list:** the key labelled "MCP sign-in (agents)" is shared by every signed-in agent; show
   it as "Connected agents" with a Revoke button (the existing `DELETE /v1/account/keys/{id}`,
   which ends every agent), never "copy key". It counts toward the plan's keys: when the account
   is at its limit the consent page says to revoke one. Use `launch_offer_plans` to badge the plans
   on offer.
4. **Upgrade flow from an agent:** `/account/upgrade?plan=` exists as a plain page; style it like
   the account page, and add `next` so sign-in returns to it (also for `/oauth/authorize` and
   `/oauth/device`, which today ask the person to sign in and reload).
5. **Consent and device pages** (`/oauth/authorize`, `/oauth/device`): plain server-rendered HTML
   with no script (`app/services/oauth/pages.py`); restyle in the site's shell, keep: escaped
   client name, the client_id and redirect host shown, Allow/Deny as one form with the hidden
   fields and `csrf`, no inline script (CSP hashes only cover site/ pages).
6. **Developers page / llms.txt:** an "Sign in with OAuth" section for MCP (Claude, ChatGPT and
   CLIs: add the server URL; the client opens the browser; device code for CLIs), and the change
   of the no-key sentence when `MCP_ANONYMOUS_DEMO` goes false.

## Runbook lines for go-live

The switch-on steps and each way back are in docs/runbook-hetzner.md, "Billing, MCP sign-in and
the keyless MCP demo" (QA F-081). At launch all three stay as shipped: billing off, OAuth off,
the keyless MCP demo on. The lines below are the Stripe set-up those steps refer to.

1. Owner: create the Stripe account (US/Delaware per the plan), complete activation; never paste
   keys in chat.
2. In Stripe (live mode), create products and prices from plans.py: Analyst 3900 USD/month and
   37200 USD/year; Builder 15900/month and 152400/year; Team 49900/month and 478800/year. Create
   launch coupons, amount_off in USD, duration repeating, 6 months, restricted to the product:
   Analyst 1600, Builder 6400, Team 20000. Turn on the customer portal (plan changes between these
   prices, cancel at period end, card update, invoices).
3. Register the webhook endpoint `https://<SITE_DOMAIN>/v1/billing/webhooks/stripe` with events
   `checkout.session.completed`, `customer.subscription.created`, `customer.subscription.updated`,
   `customer.subscription.deleted`, `customer.subscription.paused`,
   `customer.subscription.resumed`, `invoice.paid`, `invoice.payment_failed`. Copy its signing
   secret on the server only. (Polar fallback: `https://<SITE_DOMAIN>/v1/billing/webhooks/polar`
   with `checkout.updated`, `subscription.*`, `order.paid`.)
4. `deploy/.env.prod`: `BILLING_PROVIDER=stripe`, `STRIPE_SECRET_KEY` (sk_live),
   `STRIPE_WEBHOOK_SECRET`, the six `BILLING_PRICE_*`, the three `BILLING_LAUNCH_COUPON_*`,
   optionally `BILLING_GRACE_DAYS`; then `python scripts/billing_catalog.py` must exit 0.
   The scheduler's daily purge then also runs the reconcile; `python scripts/billing_reconcile.py`
   runs it at once (exit 0: all read back).
5. Set `LAUNCH_STARTS` in app/core/plans.py to the launch date (a code change, with the site's
   plans.json regenerated by scripts/sync_plans.py).
6. After QA passes: `OAUTH_ENABLED=true` (unset or blank is off in production). Then decide and set
   `MCP_ANONYMOUS_DEMO=false` (and update /developers/, llms.txt).
7. Migration `1b8bf8fe9688` applied (after re-parenting); `/readyz` with the admin token shows no
   billing configuration problem.
8. Smoke: one real checkout on the cheapest plan with the owner's card, the key's plan changes,
   cancel in the portal, refund by hand.
