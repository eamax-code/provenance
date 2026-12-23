# Billing (payments stage 1, 22 Dec 2026)

Status: **contract**. Not live at launch, ready to be: with no provider configured every route
below answers `503 billing_not_enabled`. Code: `app/api/routes_billing.py`,
`app/services/billing/`. Errors follow [errors.md](errors.md).

Like every `/v1/account` route these are cookie-only (the `/account/` sign-in) and site-internal,
so they are not in `/openapi.json` or the generated SDKs (`tests/integration/test_accounts.py`
keeps `/v1/account` out of the reference); this file is their reference. The webhook is called by
the payment provider, not by API clients.

## Who decides the plan

The plan is never taken from a client. A checkout request only names which configured price the
account wants to buy. The account's API keys change plan when a **signed webhook** arrives and the
subscription **as the provider holds it at that moment** (read back from the provider: every
subscription, invoice and checkout event is only a trigger, so events of one second arriving in
any order cannot undo each other; QA F-017, F-020) is active on a configured price. A price id not
configured here (`BILLING_PRICE_*`) never grants a plan to a new subscription; a subscription we
already hold keeps its stored plan when its price is no longer configured, and its status changes
(unpaid, canceled) still apply (QA F-018). An event for an unknown account is recorded and ignored.

Keys follow the account's best entitled subscription: `active` or `trialing`; or `past_due` /
`unpaid` within the grace period (`BILLING_GRACE_DAYS`, default 7, from the first failed payment)
of a subscription that was paid before; otherwise Free. Billing moves only keys that are on Free
or that billing itself set (`api_keys.billing_plan` records the plan billing set): such keys
follow the entitled plan up and down, through plan switches and cancellations (QA F-027). A key
an operator set by hand to a paid plan (`billing_plan` null) is never touched, and an unfinished
checkout moves nothing (QA F-024). Billing moves a key it set only while the key still holds the
plan billing set: once an operator changes it to another plan, the marker is cleared and billing
leaves it there (QA F-035). **Free stays billable by design:** a key on Free, however it got
there, follows the account's subscription. To pin a key, an operator uses a non-billable plan
(pilot, enterprise or internal); a key on Free follows the account's subscription. The agents' key
(MCP sign-in) always holds the account's plan. A key the account creates starts on its billed plan.
Each change is in the audit trail (`actor=billing`).

## Prices

From `app/core/plans.py` only (`app/services/billing/catalog.py`): Analyst $39, Builder $159,
Team $499 a month; yearly $372, $1,524, $4,788. Enterprise is by contract (no checkout). The
provider holds one price per plan and interval (`BILLING_PRICE_<PLAN>_<INTERVAL>`), and one launch
coupon per plan (`BILLING_LAUNCH_COUPON_<PLAN>`) taking list minus launch price off
($16 / $64 / $200) for `LAUNCH_MONTHS` (6) months. `scripts/billing_catalog.py` checks the Stripe
catalog against plans.py.

**Launch offer:** applied at checkout only when all hold: monthly billing (no stacking with
yearly), no earlier subscription of the account was ever paid (an unfinished first checkout keeps
the offer; QA F-021), today inside the sign-up window (`plans.LAUNCH_STARTS`, null until go-live,
plus `LAUNCH_SIGNUP_WINDOW_MONTHS`), and a coupon configured for the plan. A plan with a launch
price and no coupon configured is reported by `scripts/billing_catalog.py` and is never shown as
on offer.

## `GET /v1/account/billing`

```json
{"provider": "stripe", "plan": "builder", "interval": "monthly", "status": "active",
 "renews_at": "2027-01-22T10:00:00Z", "current_period_end": "2027-01-22T10:00:00Z",
 "cancel_at_period_end": false, "grace_until": null, "launch_offer": true,
 "launch_offer_ends_at": "2027-06-22T10:00:00Z", "launch_offer_available": false,
 "launch_offer_plans": [], "can_manage": true}
```

- `plan`: what the keys are on through billing (`free` without an entitled subscription).
- `status`: the subscription's (normalised: `active`, `trialing`, `past_due`, `unpaid`,
  `canceled`, `incomplete`, `paused`), or `none`.
- `renews_at`: null when it will not renew (cancelled at period end, or not entitled).
- `grace_until`: set while a failed payment is inside the grace period.
- `launch_offer_available`: a new monthly subscription would get the launch price now, on the
  plans in `launch_offer_plans` (only plans whose coupon is configured).
- `can_manage`: the account has a customer at the provider (the portal can open).
- Errors: `503 billing_not_enabled` (checked first, signed in or not), `401 not_signed_in`.

## `POST /v1/account/billing/checkout`

Body `{"plan": "analyst" | "builder" | "team", "interval": "monthly" | "yearly",
"return_path": "/account/"}` (extra fields refused). Answers `{"url": "https://checkout.stripe.com/..."}`
(the provider's hosted page; the server refuses any URL off the provider's own hosts).

**One checkout at a time** (QA F-023): the account's first checkout creates its one customer at
the provider (Stripe), and every checkout and subscription uses it, so the portal sees them all.
While a checkout is open, asking again for the same plan and interval returns the same URL; asking
for another closes the open one first (Stripe's expire), or answers `409` if it cannot be closed
(being paid, or Polar, which has no early close). Before reusing or closing an open checkout the
server asks the provider for its status: one the provider has expired is replaced, one already
paid answers `409` (the subscription is on its way) (QA F-030). A closed checkout is saved as closed
at once, whatever happens after. No database connection is held while the provider answers, and
checkouts are limited: one at a time per account, 10 a minute per account, 8 at once per server
process; over a limit, `429 rate_limited` (QA F-029). While a subscription of the account is
`past_due` or `unpaid`, a new checkout answers `409`: pay or cancel it in the portal (QA F-031).

- `Origin` (or `Referer`) must be this site: a request without one is `403 forbidden` (CSRF).
- `return_path`: optional, a path on this site under `/account/`, `/plans/` or `/oauth/`
  (default `/account/`). The provider returns to `PUBLIC_BASE_URL + return_path +
  "?checkout=success"` or `"?checkout=cancelled"`; never to another site.
- Errors: `503 billing_not_enabled` (first), `401 not_signed_in`, `403 forbidden`, `409 conflict`
  (already subscribed: use the portal; or a checkout for another plan cannot be closed), `422 invalid_parameter` (a plan or interval not sold, or no price configured),
  `503 billing_not_enabled`, `503 service_unavailable` (the provider did not answer).

## `POST /v1/account/billing/portal`

Body optional `{"return_path": "/account/"}`. Answers `{"url": "https://billing.stripe.com/..."}`:
change plan or card, cancel (at period end), invoices. Same origin rule. Errors as above plus
`404 no_billing_account` (never subscribed).

## `POST /v1/billing/webhooks/{provider}`

`provider` is `stripe` or `polar` and must be the configured one (else `404 not_found`). The raw
body (at most 256 KB, else `413`) is verified before it is parsed:

- **Stripe**: `Stripe-Signature: t=<unix>,v1=<hex>[,v1=...]`, HMAC-SHA256 of `"<t>.<body>"` with
  `STRIPE_WEBHOOK_SECRET`; `t` within `BILLING_WEBHOOK_TOLERANCE_SECONDS` (300) of now; each `v1`
  compared in constant time.
- **Polar** (Standard Webhooks): `webhook-id`, `webhook-timestamp`, `webhook-signature:
  v1,<base64>`, HMAC-SHA256 of `"<id>.<timestamp>.<body>"`, same tolerance.

A failure is `400 invalid_signature` and changes nothing. A verified event answers
`{"received": true, "duplicate": false}`; the same event id again answers `"duplicate": true` and
changes nothing (the event row is unique per provider and id and is written in the same
transaction as its effects, so concurrent deliveries apply once). The subscription's row is then
locked, the subscription read back from the provider inside the lock, and that state applied; a
second delivery for the same subscription waits for the first and reads after it. The time each
read started is stored, and a read older than the one saved is never saved over it (QA F-028).
If the subscription cannot be read, the answer is `503` and nothing is recorded, so the provider
delivers the event again. At most 4 deliveries are processed at once per server process (each
holds one database connection and its subscription's lock while the provider answers): one more
is answered `503` with `Retry-After` at once, before any database work, and the provider delivers
it again (QA F-039). Once a day (the poller's daily purge, only while billing is on) every
subscription not yet canceled is read back and applied, so a lost delivery is corrected within a
day; `scripts/billing_reconcile.py` runs the same on demand.

| Stripe event | Effect |
|---|---|
| `checkout.session.completed` (subscription mode) | The checkout is done; the customer is the account's (if it had none); read the subscription and apply it |
| `customer.subscription.created` / `updated` / `deleted` / `paused` / `resumed` | Read the subscription and apply it: plan from the price, status, period end, cancel at period end, launch offer; keys follow |
| `invoice.payment_failed` / `invoice.paid` / `invoice.payment_succeeded` | Read the invoice's subscription and apply it: `past_due` or `unpaid` starts the grace period (plan kept until `grace_until`), `active` clears it |

Polar: `checkout.updated` (succeeded), `subscription.created|updated|active|canceled|uncanceled|
past_due|revoked`, `order.paid`: each reads the subscription back (`GET /v1/subscriptions/{id}`). **Polar is untested against
a live sandbox.**

The daily purge (`app/jobs/poll_sec.maybe_purge`) also moves accounts whose grace ran out to Free.
