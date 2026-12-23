"""Billing, stage 1 (22 Dec 2026; QA round, 23 Dec): checkout, portal and status for a signed-in
account, and the provider's signed webhooks driving the plan on the account's keys. Stripe is a
mock serving recorded-shape payloads (FakeStripe.subscriptions is what Stripe "holds now": every
subscription or invoice event makes the server read it back); no request leaves the process and
no real credential exists. QA's pay_attack.py cases (F-017 to F-026) are covered here."""

from __future__ import annotations

import json
import time
import uuid
from datetime import UTC, datetime, timedelta
from urllib.parse import parse_qs

import httpx
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select

from app.db.models import (
    Account,
    ApiKey,
    BillingCheckout,
    BillingCustomer,
    BillingSubscription,
    BillingWebhookEvent,
)
from app.services.api_keys import create_key_record
from app.services.billing import stripe as S

SITE = {"Origin": "http://testserver"}
WHSEC = "whsec_test_not_a_real_secret_0123456789"
PRICES = {
    "analyst_monthly": "price_analyst_m",
    "analyst_yearly": "price_analyst_y",
    "builder_monthly": "price_builder_m",
    "builder_yearly": "price_builder_y",
    "team_monthly": "price_team_m",
    "team_yearly": "price_team_y",
}


class FakeStripe:
    """Recorded-shape answers for the Stripe calls the provider makes."""

    def __init__(self):
        self.calls: list[httpx.Request] = []
        self.subscriptions: dict[str, dict] = {}  # what Stripe holds now
        self.sessions = 0
        self.expired: list[str] = []
        self.status: dict[str, str] = {}  # checkout session id -> open | complete | expired
        self.expire_fails = False
        self.checkout_host = "checkout.stripe.com"

    @property
    def checkout_url(self) -> str:
        return f"https://{self.checkout_host}/c/pay/cs_test_{self.sessions}"

    def handler(self, request: httpx.Request) -> httpx.Response:
        self.calls.append(request)
        path = request.url.path
        if path == "/v1/customers":
            return httpx.Response(200, json={"id": "cus_1", "object": "customer"})
        if path == "/v1/checkout/sessions":
            self.sessions += 1
            self.status[f"cs_test_{self.sessions}"] = "open"
            return httpx.Response(
                200,
                json={
                    "id": f"cs_test_{self.sessions}",
                    "object": "checkout.session",
                    "url": self.checkout_url,
                    "expires_at": int(time.time()) + 86400,
                },
            )
        if path.startswith("/v1/checkout/sessions/") and path.endswith("/expire"):
            if self.expire_fails:
                return httpx.Response(400, json={"error": {"type": "invalid_request_error"}})
            self.expired.append(path.split("/")[4])
            self.status[path.split("/")[4]] = "expired"
            return httpx.Response(200, json={"status": "expired"})
        if path.startswith("/v1/checkout/sessions/"):
            sid = path.split("/")[4]
            return httpx.Response(200, json={"id": sid, "status": self.status.get(sid, "open")})
        if path == "/v1/billing_portal/sessions":
            return httpx.Response(
                200,
                json={
                    "id": "bps_1",
                    "object": "billing_portal.session",
                    "url": "https://billing.stripe.com/p/session/t1",
                },
            )
        if path.startswith("/v1/subscriptions/"):
            sub = self.subscriptions.get(path.rsplit("/", 1)[1])
            if sub is None:
                return httpx.Response(404, json={"error": {"type": "invalid_request_error"}})
            return httpx.Response(200, json=sub)
        return httpx.Response(404, json={"error": {"type": "invalid_request_error"}})

    def form(self, path: str = "/v1/checkout/sessions") -> dict[str, str]:
        last = [c for c in self.calls if c.url.path == path][-1]
        return {k: v[0] for k, v in parse_qs(last.content.decode()).items()}

    def count(self, path: str) -> int:
        return sum(1 for c in self.calls if c.url.path == path)


@pytest.fixture
def stripe(settings, monkeypatch):
    monkeypatch.setattr(settings, "billing_provider", "stripe")
    monkeypatch.setattr(settings, "stripe_secret_key", "sk_test_fake_for_tests_only")
    monkeypatch.setattr(settings, "stripe_webhook_secret", WHSEC)
    for name, value in PRICES.items():
        monkeypatch.setattr(settings, f"billing_price_{name}", value)
    for plan in ("analyst", "builder", "team"):
        monkeypatch.setattr(settings, f"billing_launch_coupon_{plan}", f"coupon_launch_{plan}")
    return FakeStripe()


@pytest.fixture
def billing_client(stripe, client):
    from app.services.billing import service

    service.checkout_limiter.reset()
    client.app.state.billing_http = httpx.Client(transport=httpx.MockTransport(stripe.handler))
    return client


def signed_in(client, db, settings, email="buyer@example.com") -> Account:
    from app.services import accounts

    account = Account(email=email, created_at=datetime.now(UTC))
    db.add(account)
    db.flush()
    raw = accounts.start_session(db, settings, account)
    db.commit()
    client.cookies.set("prv_session", raw)
    return account


def free_key(db, settings, account, plan="free") -> ApiKey:
    key, _raw = create_key_record(db, settings, account.email, plan, "mine", actor="test")
    db.commit()
    return key


def plan_of(db, key) -> str:
    db.expire_all()
    return db.get(ApiKey, key.id).plan


def subscription(
    account_id,
    sub_id="sub_1",
    status="active",
    price="price_builder_m",
    cancel=False,
    period_end=None,
    launch="0",
    discounts=None,
    customer="cus_1",
) -> dict:
    """A Stripe subscription as API 2025-03-31 and later serve it (period on the item)."""
    start = int(time.time()) - 3600
    end = period_end or start + 30 * 86400
    return {
        "id": sub_id,
        "object": "subscription",
        "customer": customer,
        "status": status,
        "cancel_at_period_end": cancel,
        "cancel_at": None,
        "start_date": start,
        "metadata": {"account_id": str(account_id), "launch_offer": launch},
        "discounts": discounts or [],
        "items": {
            "object": "list",
            "data": [
                {
                    "id": "si_1",
                    "object": "subscription_item",
                    "current_period_start": start,
                    "current_period_end": end,
                    "price": {"id": price, "object": "price", "recurring": {"interval": "month"}},
                }
            ],
        },
    }


def event(etype: str, obj: dict, created: int | None = None, eid: str | None = None) -> dict:
    return {
        "id": eid or "evt_" + uuid.uuid4().hex[:12],
        "object": "event",
        "type": etype,
        "created": created or int(time.time()),
        "livemode": False,
        "data": {"object": obj},
    }


def post_event(client, payload: dict, secret: str = WHSEC, ts: int | None = None, body=None):
    raw = body if body is not None else json.dumps(payload).encode()
    ts = ts or int(time.time())
    header = f"t={ts},v1={S.sign(secret, ts, raw)}"
    return client.post(
        "/v1/billing/webhooks/stripe",
        content=raw,
        headers={"Stripe-Signature": header, "Content-Type": "application/json"},
    )


def deliver(client, stripe, etype, sub, created=None, eid=None, now_at_stripe=True):
    """Stripe changes the subscription (now_at_stripe) and sends the event about it."""
    if now_at_stripe:
        stripe.subscriptions[sub["id"]] = sub
    return post_event(client, event(etype, sub, created, eid))


def invoice(sub_id="sub_1") -> dict:
    return {
        "id": "in_1",
        "object": "invoice",
        "customer": "cus_1",
        "parent": {
            "type": "subscription_details",
            "subscription_details": {"subscription": sub_id},
        },
    }


def checkout(client, plan="builder", interval="monthly"):
    return client.post(
        "/v1/account/billing/checkout", json={"plan": plan, "interval": interval}, headers=SITE
    )


def test_billing_off_answers_503_everywhere_even_signed_out(client, db, settings):
    for r in (
        client.get("/v1/account/billing"),
        client.post("/v1/account/billing/checkout", json={"plan": "builder"}, headers=SITE),
        client.post("/v1/account/billing/portal", headers=SITE),
        client.post("/v1/billing/webhooks/stripe", content=b"{}"),
    ):  # QA F-026: signed out, billing off is still 503 as billing.md says
        assert r.status_code == 503 and r.json()["error"]["code"] == "billing_not_enabled", r.text
    signed_in(client, db, settings)
    assert client.get("/v1/account/billing").status_code == 503
    # a provider named without its keys is still off, and says why on /readyz's details
    settings.billing_provider = "stripe"
    assert not settings.billing_enabled and "STRIPE_SECRET_KEY" in settings.billing_problem()


def test_checkout_uses_server_side_values_and_one_customer(billing_client, stripe, db, settings):
    account = signed_in(billing_client, db, settings)
    r = checkout(billing_client, "builder", "yearly")
    assert r.status_code == 200, r.text
    assert r.json() == {"url": stripe.checkout_url}
    customer = stripe.form("/v1/customers")
    assert customer == {"email": "buyer@example.com", "metadata[account_id]": str(account.id)}
    sent = [c for c in stripe.calls if c.url.path == "/v1/checkout/sessions"][-1]
    form = stripe.form()
    assert sent.url == "https://api.stripe.com/v1/checkout/sessions"  # no secret in the URL
    assert sent.headers["authorization"] == "Bearer sk_test_fake_for_tests_only"
    assert form["mode"] == "subscription" and form["line_items[0][price]"] == "price_builder_y"
    assert form["client_reference_id"] == str(account.id)
    assert form["subscription_data[metadata][account_id]"] == str(account.id)
    assert form["customer"] == "cus_1" and "customer_email" not in form
    assert form["success_url"] == "http://testserver/account/?checkout=success"
    assert form["cancel_url"] == "http://testserver/account/?checkout=cancelled"
    assert not any(k.startswith("discounts") for k in form)  # yearly: never the launch coupon
    assert "Idempotency-Key" in sent.headers
    assert db.scalar(select(BillingCustomer)).provider_customer_id == "cus_1"
    # the plan does not change from a checkout request: only the signed webhook changes it
    assert db.scalar(select(func.count(BillingSubscription.id))) == 0


def test_checkout_refuses_cross_site_and_client_chosen_values(billing_client, stripe, db, settings):
    signed_in(billing_client, db, settings)
    url = "/v1/account/billing/checkout"
    assert billing_client.post(url, json={"plan": "builder"}).status_code == 403  # no Origin
    evil = {"Origin": "https://evil.example"}
    assert billing_client.post(url, json={"plan": "builder"}, headers=evil).status_code == 403
    for body in (
        {"plan": "enterprise"},  # by contract, never by checkout
        {"plan": "pilot"},
        {"plan": "builder", "interval": "weekly"},
        {"plan": "builder", "price_id": "price_team_m"},  # a client-chosen price
        {"plan": "builder", "return_path": "https://evil.example/"},  # open redirect
        {"plan": "builder", "return_path": "//evil.example/account"},
        {"plan": "builder", "return_path": "/account/../../evil"},
    ):
        r = billing_client.post(url, json=body, headers=SITE)
        assert r.status_code == 422, (body, r.text)
    assert stripe.calls == []
    ok = billing_client.post(url, json={"plan": "team", "return_path": "/plans/"}, headers=SITE)
    assert ok.status_code == 200
    assert stripe.form()["success_url"] == "http://testserver/plans/?checkout=success"


def test_signed_out_checkout_is_401(billing_client, stripe):
    r = billing_client.post("/v1/account/billing/checkout", json={"plan": "builder"}, headers=SITE)
    assert r.status_code == 401 and r.json()["error"]["code"] == "not_signed_in"


def test_one_open_checkout_per_account(billing_client, stripe, db, settings):
    """QA F-023: two tabs could open two checkouts and pay twice."""
    signed_in(billing_client, db, settings)
    first = checkout(billing_client).json()["url"]
    again = checkout(billing_client).json()["url"]
    assert again == first and stripe.sessions == 1  # the open one is reused
    other = checkout(billing_client, "team")
    assert other.status_code == 200 and stripe.expired == ["cs_test_1"] and stripe.sessions == 2
    assert stripe.count("/v1/customers") == 1  # one customer for every checkout
    assert {c.status for c in db.scalars(select(BillingCheckout))} == {"expired", "open"}
    stripe.expire_fails = True  # Stripe cannot close it (already being paid): no second one
    busy = checkout(billing_client, "analyst")
    assert busy.status_code == 409 and stripe.sessions == 2


def test_launch_coupon_only_monthly_first_paid_subscription_inside_the_window(
    billing_client, stripe, db, settings, monkeypatch
):
    from app.core import plans

    account = signed_in(billing_client, db, settings)
    monkeypatch.setattr(plans, "LAUNCH_STARTS", None)  # before go-live: no coupon
    checkout(billing_client, "analyst")
    assert "discounts[0][coupon]" not in stripe.form()
    db.execute(BillingCheckout.__table__.update().values(status="expired"))
    db.commit()
    monkeypatch.setattr(plans, "LAUNCH_STARTS", datetime.now(UTC).date().isoformat())
    checkout(billing_client, "analyst")
    assert stripe.form()["discounts[0][coupon]"] == "coupon_launch_analyst"
    assert stripe.form()["subscription_data[metadata][launch_offer]"] == "1"
    view = billing_client.get("/v1/account/billing").json()
    assert view["launch_offer_available"] is True
    assert view["launch_offer_plans"] == ["analyst", "builder", "team"]
    checkout(billing_client, "analyst", "yearly")
    assert "discounts[0][coupon]" not in stripe.form()  # no stacking with yearly
    # QA F-021: a first payment that never completed keeps the offer
    db.add(
        BillingSubscription(
            account_id=account.id,
            provider="stripe",
            status="canceled",
            provider_subscription_id="sub_unpaid",
            plan="analyst",
            interval="monthly",
            was_entitled=False,
        )
    )
    db.commit()
    checkout(billing_client, "builder")
    assert stripe.form()["discounts[0][coupon]"] == "coupon_launch_builder"
    # a returning customer (a subscription that was paid, now ended) never gets it again
    db.add(
        BillingSubscription(
            account_id=account.id,
            provider="stripe",
            status="canceled",
            provider_subscription_id="sub_old",
            plan="analyst",
            interval="monthly",
            was_entitled=True,
        )
    )
    db.commit()
    checkout(billing_client, "team")
    assert "discounts[0][coupon]" not in stripe.form()
    assert billing_client.get("/v1/account/billing").json()["launch_offer_available"] is False
    # the window has closed
    db.execute(BillingSubscription.__table__.delete())
    db.commit()
    monkeypatch.setattr(plans, "LAUNCH_STARTS", "2020-01-01")
    checkout(billing_client, "analyst", "monthly")
    assert "discounts[0][coupon]" not in stripe.form()


def test_the_offer_is_not_shown_without_its_coupon(
    billing_client, stripe, db, settings, monkeypatch
):
    """QA F-021: with no coupon configured the account said the offer was available."""
    from app.core import plans

    monkeypatch.setattr(plans, "LAUNCH_STARTS", datetime.now(UTC).date().isoformat())
    monkeypatch.setattr(settings, "billing_launch_coupon_builder", "")
    signed_in(billing_client, db, settings)
    view = billing_client.get("/v1/account/billing").json()
    assert view["launch_offer_plans"] == ["analyst", "team"]
    for plan in ("analyst", "team"):
        monkeypatch.setattr(settings, f"billing_launch_coupon_{plan}", "")
    view = billing_client.get("/v1/account/billing").json()
    assert view["launch_offer_available"] is False and view["launch_offer_plans"] == []


def test_webhook_signature_is_checked_before_anything(billing_client, stripe, db, settings):
    account = signed_in(billing_client, db, settings)
    key = free_key(db, settings, account)
    sub = subscription(account.id)
    stripe.subscriptions["sub_1"] = sub
    payload = event("customer.subscription.created", sub)
    raw = json.dumps(payload).encode()
    forged = post_event(billing_client, payload, secret="whsec_attacker")
    stale = post_event(billing_client, payload, ts=int(time.time()) - 3600)  # a replay
    future = post_event(billing_client, payload, ts=int(time.time()) + 3600)
    ts = int(time.time())
    header = f"t={ts},v1={S.sign(WHSEC, ts, raw)}"
    # a genuine signature on a body changed in transit (a plan escalation attempt)
    changed = billing_client.post(
        "/v1/billing/webhooks/stripe",
        content=raw.replace(b"price_builder_m", b"price_team_m"),
        headers={"Stripe-Signature": header},
    )
    no_header = billing_client.post("/v1/billing/webhooks/stripe", content=raw)
    v0_only = billing_client.post(
        "/v1/billing/webhooks/stripe", content=raw, headers={"Stripe-Signature": f"t={ts},v0=abc"}
    )
    raw_client = TestClient(billing_client.app, raise_server_exceptions=False)
    huge = raw_client.post(
        "/v1/billing/webhooks/stripe",
        content=raw,  # QA F-026: was a 500
        headers={"Stripe-Signature": "t=" + "9" * 5000 + ",v1=a"},
    )
    for r in (forged, stale, future, changed, no_header, v0_only, huge):
        assert r.status_code == 400 and r.json()["error"]["code"] == "invalid_signature", r.text
    assert plan_of(db, key) == "free"
    assert db.scalar(select(func.count(BillingWebhookEvent.id))) == 0
    # the genuine delivery, with a second (stale-secret) v1 beside it as Stripe sends while
    # rotating secrets, applies
    two = f"t={ts},v1={S.sign('whsec_old', ts, raw)},v1={S.sign(WHSEC, ts, raw)}"
    ok = billing_client.post(
        "/v1/billing/webhooks/stripe", content=raw, headers={"Stripe-Signature": two}
    )
    assert ok.status_code == 200, ok.text
    assert plan_of(db, key) == "builder"
    wrong = billing_client.post("/v1/billing/webhooks/polar", content=raw)
    assert wrong.status_code == 404


def test_subscription_lifecycle_drives_the_keys(billing_client, stripe, db, settings):
    account = signed_in(billing_client, db, settings)
    key = free_key(db, settings, account)
    pilot = free_key(db, settings, account, plan="pilot")  # an operator's grant: never touched
    t0 = int(time.time()) - 100
    r = deliver(
        billing_client, stripe, "customer.subscription.created", subscription(account.id), t0
    )
    assert r.json() == {"received": True, "duplicate": False}
    assert plan_of(db, key) == "builder"
    view = billing_client.get("/v1/account/billing").json()
    assert view["plan"] == "builder" and view["interval"] == "monthly"
    assert view["status"] == "active" and view["renews_at"] is not None
    assert view["can_manage"] is True and view["launch_offer"] is False
    # a key made now starts on the paid plan
    made = billing_client.post("/v1/account/keys", json={"label": "new"}, headers=SITE).json()
    assert made["plan"] == "builder"
    # cancel at the period end: still Builder, no renewal date
    deliver(
        billing_client,
        stripe,
        "customer.subscription.updated",
        subscription(account.id, cancel=True),
        t0 + 10,
    )
    view = billing_client.get("/v1/account/billing").json()
    assert view["plan"] == "builder" and view["cancel_at_period_end"] is True
    assert view["renews_at"] is None
    # the period ends: deleted
    deliver(
        billing_client,
        stripe,
        "customer.subscription.deleted",
        subscription(account.id, status="canceled"),
        t0 + 20,
    )
    assert plan_of(db, key) == "free" and plan_of(db, pilot) == "pilot"
    assert billing_client.get("/v1/account/billing").json()["plan"] == "free"


def test_events_of_the_same_second_cannot_undo_each_other(billing_client, stripe, db, settings):
    """QA F-017: the server applies what Stripe holds now, whatever order events arrive in."""
    account = signed_in(billing_client, db, settings)
    key = free_key(db, settings, account)
    t = int(time.time()) - 5
    paid = subscription(account.id)
    deliver(billing_client, stripe, "customer.subscription.updated", paid, t)
    # the "created: incomplete" of the same second, delivered late (Stripe now says active)
    late = subscription(account.id, status="incomplete")
    deliver(billing_client, stripe, "customer.subscription.created", late, t, now_at_stripe=False)
    assert plan_of(db, key) == "builder"
    # cancelled, then a same-second update delivered late (Stripe now says canceled)
    deliver(
        billing_client,
        stripe,
        "customer.subscription.deleted",
        subscription(account.id, status="canceled"),
        t + 1,
    )
    deliver(
        billing_client, stripe, "customer.subscription.updated", paid, t + 1, now_at_stripe=False
    )
    assert plan_of(db, key) == "free"


def test_a_repeated_event_applies_once(billing_client, stripe, db, settings):
    account = signed_in(billing_client, db, settings)
    free_key(db, settings, account)
    sub = subscription(account.id)
    stripe.subscriptions["sub_1"] = sub
    payload = event("customer.subscription.created", sub, eid="evt_same")
    first = post_event(billing_client, payload)
    second = post_event(billing_client, payload)
    assert first.json()["duplicate"] is False and second.json()["duplicate"] is True
    assert stripe.count("/v1/subscriptions/sub_1") == 1  # a redelivery reads nothing
    assert db.scalar(select(func.count(BillingWebhookEvent.id))) == 1
    assert db.scalar(select(func.count(BillingSubscription.id))) == 1


def test_a_failed_payment_keeps_the_plan_for_the_grace_period_then_free(
    billing_client, stripe, db, settings
):
    from app.services.billing.service import expire_grace

    account = signed_in(billing_client, db, settings)
    key = free_key(db, settings, account)
    t0 = int(time.time()) - 100
    deliver(billing_client, stripe, "customer.subscription.created", subscription(account.id), t0)
    # the payment fails: Stripe moves it to past_due; the invoice event reads that back
    stripe.subscriptions["sub_1"] = subscription(account.id, status="past_due")
    post_event(billing_client, event("invoice.payment_failed", invoice(), t0 + 5))
    db.expire_all()
    assert db.scalar(select(BillingSubscription)).grace_until is not None
    assert plan_of(db, key) == "builder"
    view = billing_client.get("/v1/account/billing").json()
    assert view["status"] == "past_due" and view["grace_until"] is not None
    # the grace runs out with no payment: the daily sweep moves the keys to Free
    assert expire_grace(db, datetime.now(UTC) + timedelta(days=settings.billing_grace_days + 1))
    db.commit()
    assert plan_of(db, key) == "free"
    # paid after all: invoice.paid reads back an active subscription; plan back, grace cleared
    stripe.subscriptions["sub_1"] = subscription(account.id)
    post_event(billing_client, event("invoice.paid", invoice(), t0 + 7))
    assert plan_of(db, key) == "builder"
    assert db.scalar(select(BillingSubscription)).grace_until is None


def test_invoice_events_in_any_order_keep_the_grace_right(billing_client, stripe, db, settings):
    """QA F-020: invoice.paid before the subscription update dropped a payer to Free; an old
    payment_failed delivered late set a grace date on a paid subscription."""
    account = signed_in(billing_client, db, settings)
    key = free_key(db, settings, account)
    t = int(time.time()) - 50
    deliver(
        billing_client,
        stripe,
        "customer.subscription.updated",
        subscription(account.id, status="past_due"),
        t,
    )
    # never paid yet: a past_due subscription that was never active gives no plan
    assert plan_of(db, key) == "free"
    stripe.subscriptions["sub_1"] = subscription(account.id)  # paid; update not delivered yet
    post_event(billing_client, event("invoice.paid", invoice(), t + 1))
    assert plan_of(db, key) == "builder"
    post_event(billing_client, event("invoice.payment_failed", invoice(), t - 10))  # old, late
    db.expire_all()
    sub = db.scalar(select(BillingSubscription))
    assert sub.status == "active" and sub.grace_until is None


def test_a_rotated_price_id_still_applies_status_and_never_grants(
    billing_client, stripe, db, settings, monkeypatch
):
    """QA F-018: after BILLING_PRICE_* changed, unpaid and deleted did nothing."""
    account = signed_in(billing_client, db, settings)
    key = free_key(db, settings, account)
    deliver(billing_client, stripe, "customer.subscription.updated", subscription(account.id))
    assert plan_of(db, key) == "builder"
    monkeypatch.setattr(settings, "billing_price_builder_monthly", "price_builder_m_NEW")
    deliver(
        billing_client,
        stripe,
        "customer.subscription.updated",
        subscription(account.id, status="active", cancel=True),
    )
    assert plan_of(db, key) == "builder"  # the stored plan, the price no longer configured
    assert db.scalar(select(BillingSubscription)).cancel_at_period_end is True
    deliver(
        billing_client,
        stripe,
        "customer.subscription.deleted",
        subscription(account.id, status="canceled"),
    )
    assert plan_of(db, key) == "free"
    # an unknown price on a new subscription never grants a plan
    other = signed_in(billing_client, db, settings, "other@example.com")
    okey = free_key(db, settings, other)
    for price in ("price_someone_elses", "price_builder_m"):  # the old id is no longer ours
        deliver(
            billing_client,
            stripe,
            "customer.subscription.created",
            subscription(other.id, sub_id="sub_" + price, price=price, customer="cus_9"),
        )
    assert plan_of(db, okey) == "free"
    # nor does a subscription naming an account that does not exist
    deliver(
        billing_client,
        stripe,
        "customer.subscription.created",
        subscription(uuid.uuid4(), sub_id="sub_x", customer="cus_x"),
    )
    assert db.scalar(select(func.count(BillingSubscription.id))) == 1


def test_an_unfinished_checkout_never_moves_a_key(billing_client, stripe, db, settings):
    """QA F-024: an incomplete subscription took an operator's team key down to Free."""
    account = signed_in(billing_client, db, settings)
    team = free_key(db, settings, account, "team")
    pilot = free_key(db, settings, account, "pilot")
    ent = free_key(db, settings, account, "enterprise")
    deliver(
        billing_client,
        stripe,
        "customer.subscription.created",
        subscription(account.id, status="incomplete", price="price_analyst_m"),
    )
    deliver(
        billing_client,
        stripe,
        "customer.subscription.updated",
        subscription(account.id, status="incomplete_expired", price="price_analyst_m"),
    )
    assert [plan_of(db, k) for k in (team, pilot, ent)] == ["team", "pilot", "enterprise"]
    # a paid Analyst subscription raises Free keys only; when it ends only Analyst keys come down
    free = free_key(db, settings, account)
    deliver(
        billing_client,
        stripe,
        "customer.subscription.created",
        subscription(account.id, sub_id="sub_2", price="price_analyst_m"),
    )
    assert plan_of(db, free) == "analyst" and plan_of(db, team) == "team"
    deliver(
        billing_client,
        stripe,
        "customer.subscription.deleted",
        subscription(account.id, sub_id="sub_2", status="canceled", price="price_analyst_m"),
    )
    assert plan_of(db, free) == "free" and plan_of(db, team) == "team"


def test_checkout_completed_reads_the_subscription_and_opens_the_portal(
    billing_client, stripe, db, settings
):
    account = signed_in(billing_client, db, settings)
    key = free_key(db, settings, account)
    portal = billing_client.post("/v1/account/billing/portal", headers=SITE)
    assert portal.status_code == 404 and portal.json()["error"]["code"] == "no_billing_account"
    checkout(billing_client, "analyst")
    stripe.subscriptions["sub_9"] = subscription(
        account.id, sub_id="sub_9", price="price_analyst_m"
    )
    session = {
        "id": "cs_test_1",
        "object": "checkout.session",
        "mode": "subscription",
        "client_reference_id": str(account.id),
        "customer": "cus_1",
        "subscription": "sub_9",
        "metadata": {"account_id": str(account.id)},
    }
    r = post_event(billing_client, event("checkout.session.completed", session))
    assert r.status_code == 200
    assert stripe.calls[-1].url.path == "/v1/subscriptions/sub_9"
    assert plan_of(db, key) == "analyst"
    assert db.scalar(select(BillingCheckout)).status == "done"
    # a second checkout is refused: change plans in the portal
    again = checkout(billing_client, "team")
    assert again.status_code == 409 and again.json()["error"]["code"] == "conflict"
    portal = billing_client.post(
        "/v1/account/billing/portal", json={"return_path": "/account/"}, headers=SITE
    )
    assert portal.json() == {"url": "https://billing.stripe.com/p/session/t1"}
    assert stripe.form("/v1/billing_portal/sessions") == {
        "customer": "cus_1",
        "return_url": "http://testserver/account/",
    }
    assert billing_client.post("/v1/account/billing/portal").status_code == 403  # no Origin


def test_a_provider_failure_records_nothing_so_the_delivery_is_retried(
    billing_client, stripe, db, settings
):
    account = signed_in(billing_client, db, settings)
    session = {
        "id": "cs_1",
        "object": "checkout.session",
        "mode": "subscription",
        "client_reference_id": str(account.id),
        "customer": "cus_1",
        "subscription": "sub_missing",
    }
    payload = event("checkout.session.completed", session, eid="evt_retry")
    r = post_event(billing_client, payload)
    assert r.status_code == 503
    assert db.scalar(select(func.count(BillingWebhookEvent.id))) == 0
    stripe.subscriptions["sub_missing"] = subscription(account.id, sub_id="sub_missing")
    assert post_event(billing_client, payload).json()["duplicate"] is False


def test_a_checkout_url_off_stripe_is_never_handed_to_the_browser(
    billing_client, stripe, db, settings
):
    signed_in(billing_client, db, settings)
    stripe.checkout_host = "checkout.stripe.com.evil.example"
    r = checkout(billing_client)
    assert r.status_code == 503 and "evil" not in r.text
    assert db.scalar(select(func.count(BillingCheckout.id))) == 0


def test_secrets_never_reach_the_logs(billing_client, stripe, db, settings, caplog):
    import logging

    caplog.set_level(logging.DEBUG)
    account = signed_in(billing_client, db, settings)
    checkout(billing_client)
    post_event(
        billing_client,
        event("customer.subscription.created", subscription(account.id)),
        secret="whsec_wrong",
    )
    text = caplog.text
    assert "sk_test_fake" not in text and WHSEC not in text and "whsec_wrong" not in text


# ---- QA round 3, 23 Dec (F-027 to F-031) ----------------------------------------------------


def test_a_switch_and_a_cancel_lower_the_key_and_hand_set_keys_stay(
    billing_client, stripe, db, settings
):
    """QA F-027: Team, then Analyst in the portal, then cancel left the key on Team."""
    account = signed_in(billing_client, db, settings)
    key = free_key(db, settings, account)
    by_hand = free_key(db, settings, account, "builder")  # an operator's grant
    seen = []
    for status, price, etype in (
        ("active", "price_team_m", "created"),
        ("active", "price_analyst_m", "updated"),
        ("canceled", "price_analyst_m", "deleted"),
    ):
        deliver(
            billing_client,
            stripe,
            f"customer.subscription.{etype}",
            subscription(account.id, status=status, price=price),
        )
        seen.append((plan_of(db, key), plan_of(db, by_hand)))
    assert seen == [("team", "builder"), ("analyst", "builder"), ("free", "builder")]
    assert billing_client.get("/v1/account/billing").json()["plan"] == "free"
    assert db.get(ApiKey, key.id).billing_plan is None


def test_two_deliveries_at_once_end_on_what_stripe_holds(billing_client, stripe, db, settings):
    """QA F-028: an older read of Stripe saved after a newer one left the wrong plan. The
    subscription row is locked and Stripe read inside the lock, so the second delivery reads
    after the first saved."""
    import threading

    account = signed_in(billing_client, db, settings)
    key = free_key(db, settings, account)
    deliver(billing_client, stripe, "customer.subscription.created", subscription(account.id))
    assert plan_of(db, key) == "builder"
    reads, first_done, gate = [], [], threading.Event()
    handler = stripe.handler

    def slow_first(request):
        if request.url.path == "/v1/subscriptions/sub_1":
            reads.append(time.monotonic())  # when each read starts
            if len(reads) == 1:  # the first delivery reads an older state, slowly
                gate.set()
                time.sleep(0.6)
                first_done.append(time.monotonic())
                return httpx.Response(200, json=subscription(account.id))
            return httpx.Response(200, json=subscription(account.id, status="canceled"))
        return handler(request)

    billing_client.app.state.billing_http = httpx.Client(transport=httpx.MockTransport(slow_first))
    out = []
    first = threading.Thread(
        target=lambda: out.append(
            post_event(
                billing_client, event("customer.subscription.updated", subscription(account.id))
            ).status_code
        )
    )
    first.start()
    gate.wait(5)
    second = post_event(
        billing_client,
        event("customer.subscription.deleted", subscription(account.id, status="canceled")),
    )
    first.join()
    assert out == [200] and second.status_code == 200
    assert len(reads) == 2 and reads[1] >= first_done[0]  # the second waited (the lock)
    assert plan_of(db, key) == "free"  # what Stripe holds now


def test_an_older_read_is_never_saved_over_a_newer_one(billing_client, stripe, db, settings):
    """QA F-028: the read time is kept; a read that started earlier is never saved later."""
    from app.services.billing import get_provider
    from app.services.billing.base import WebhookEvent
    from app.services.billing.service import _apply_state

    account = signed_in(billing_client, db, settings)
    key = free_key(db, settings, account)
    deliver(
        billing_client,
        stripe,
        "customer.subscription.created",
        subscription(account.id, status="canceled", price="price_builder_m"),
    )
    deliver(
        billing_client,
        stripe,
        "customer.subscription.updated",
        subscription(account.id, status="canceled"),
    )
    provider = get_provider(settings, billing_client.app.state.billing_http)
    old = provider.subscription_state(subscription(account.id))  # active, read long ago
    ev = WebhookEvent(
        "evt_old",
        "customer.subscription.updated",
        datetime.now(UTC),
        "subscription",
        subscription_id="sub_1",
    )
    long_ago = datetime.now(UTC) - timedelta(minutes=5)
    assert _apply_state(db, settings, "stripe", ev, old, long_ago) == "stale"
    db.commit()
    assert plan_of(db, key) == "free"


def test_the_daily_reconcile_corrects_a_lost_delivery(
    billing_client, stripe, db, settings, monkeypatch
):
    """QA F-028: a cancellation whose webhook never came is found by the daily read-back."""
    from app.jobs.poll_sec import maybe_purge

    account = signed_in(billing_client, db, settings)
    key = free_key(db, settings, account)
    deliver(billing_client, stripe, "customer.subscription.created", subscription(account.id))
    stripe.subscriptions["sub_1"] = subscription(account.id, status="canceled")  # no event sent
    assert plan_of(db, key) == "builder"
    monkeypatch.setattr(
        "app.services.billing.get_provider",
        lambda s, http=None: __import__(
            "app.services.billing.stripe", fromlist=["x"]
        ).StripeProvider(s, billing_client.app.state.billing_http),
    )
    import app.services.retention as retention

    monkeypatch.setattr(retention, "purge", lambda db, settings: {})
    maybe_purge(db, settings, None)
    assert plan_of(db, key) == "free"
    # off while billing is off: no provider call at all
    calls = len(stripe.calls)
    monkeypatch.setattr(settings, "billing_provider", "none")
    stripe.subscriptions["sub_1"] = subscription(account.id)
    maybe_purge(db, settings, None)
    assert len(stripe.calls) == calls and plan_of(db, key) == "free"


def test_no_connection_is_held_while_stripe_answers_a_checkout(
    billing_client, stripe, db, settings
):
    """QA F-029: the checkout held a database connection during each Stripe call."""
    from app.db.session import get_engine

    pool = get_engine().pool
    held = []
    handler = stripe.handler

    def watch(request):
        held.append((request.url.path, pool.checkedout()))
        return handler(request)

    billing_client.app.state.billing_http = httpx.Client(transport=httpx.MockTransport(watch))
    signed_in(billing_client, db, settings)
    db.close()  # the test's own session holds nothing either
    assert checkout(billing_client, "builder").status_code == 200
    assert checkout(billing_client, "team").status_code == 200  # status, expire, create
    paths = [p for p, _ in held]
    assert "/v1/customers" in paths and "/v1/checkout/sessions" in paths
    assert any(p.endswith("/expire") for p in paths)
    assert all(n == 0 for _, n in held), held


def test_checkouts_are_rate_limited_and_one_at_a_time_per_account(
    billing_client, stripe, db, settings, monkeypatch
):
    """QA F-029: 30 checkouts at once from one Free account took every connection."""
    import threading

    from app.services.billing import service

    signed_in(billing_client, db, settings)
    handler = stripe.handler
    entered = threading.Event()

    def slow(request):
        if request.url.path == "/v1/checkout/sessions":
            entered.set()
            time.sleep(0.5)
        return handler(request)

    billing_client.app.state.billing_http = httpx.Client(transport=httpx.MockTransport(slow))
    out = []
    t = threading.Thread(target=lambda: out.append(checkout(billing_client).status_code))
    t.start()
    entered.wait(5)
    second = checkout(billing_client, "team")
    t.join()
    assert out == [200] and second.status_code == 429  # one at a time per account
    assert "being made" in second.json()["error"]["message"]
    service.checkout_limiter.reset()
    monkeypatch.setattr(service, "CHECKOUTS_PER_MINUTE", 3)
    codes = [checkout(billing_client).status_code for _ in range(4)]
    assert codes == [200, 200, 200, 429]
    # and a process-wide cap on checkouts in flight
    service.checkout_limiter.reset()
    monkeypatch.setattr(service, "_slots", threading.BoundedSemaphore(1))
    assert service._slots.acquire(blocking=False)
    try:
        r = checkout(billing_client)
        assert r.status_code == 429 and "busy" in r.json()["error"]["message"]
    finally:
        service._slots.release()


def test_a_failed_switch_never_leaves_a_dead_checkout(billing_client, stripe, db, settings):
    """QA F-030: Stripe failing once while switching plan left a closed checkout "open" here,
    so every later checkout was 409 (or the closed page) for a day."""
    signed_in(billing_client, db, settings)
    first = checkout(billing_client, "builder").json()["url"]
    handler, down = stripe.handler, {"on": True}

    def flaky(request):
        if request.url.path == "/v1/checkout/sessions" and down["on"]:
            return httpx.Response(500, json={})
        return handler(request)

    billing_client.app.state.billing_http = httpx.Client(transport=httpx.MockTransport(flaky))
    assert checkout(billing_client, "team").status_code == 503  # builder closed, team failed
    down["on"] = False
    retry = checkout(billing_client, "team")
    assert retry.status_code == 200
    again = checkout(billing_client, "builder").json()["url"]
    assert again != first  # never the closed page
    # an open row whose session Stripe has expired meanwhile: a new one, not a 409
    stripe.status[f"cs_test_{stripe.sessions}"] = "expired"
    fresh = checkout(billing_client, "builder")
    assert fresh.status_code == 200 and fresh.json()["url"] != again
    # and one Stripe says was paid: the subscription is coming, no second checkout
    stripe.status[f"cs_test_{stripe.sessions}"] = "complete"
    assert checkout(billing_client, "team").status_code == 409


def test_no_new_checkout_while_a_subscription_is_past_due(billing_client, stripe, db, settings):
    """QA F-031: a second subscription could start while the first was past due at Stripe."""
    from app.services.billing.service import expire_grace

    account = signed_in(billing_client, db, settings)
    free_key(db, settings, account)
    deliver(billing_client, stripe, "customer.subscription.created", subscription(account.id))
    deliver(
        billing_client,
        stripe,
        "customer.subscription.updated",
        subscription(account.id, status="past_due"),
    )
    expire_grace(db, datetime.now(UTC) + timedelta(days=30))
    db.execute(
        BillingSubscription.__table__.update().values(
            grace_until=datetime.now(UTC) - timedelta(days=1)
        )
    )
    db.commit()
    assert billing_client.get("/v1/account/billing").json()["plan"] == "free"
    r = checkout(billing_client, "builder")
    assert r.status_code == 409 and "past due" in r.json()["error"]["message"]
    assert stripe.sessions == 0


def test_a_billing_key_an_operator_moved_is_the_operators(billing_client, stripe, db, settings):
    """QA F-035: an operator moved a billing-set key to pilot; the next event put it back."""
    account = signed_in(billing_client, db, settings)
    key = free_key(db, settings, account)
    deliver(billing_client, stripe, "customer.subscription.created", subscription(account.id))
    assert plan_of(db, key) == "builder"
    db.get(ApiKey, key.id).plan = "pilot"  # by hand
    db.commit()
    deliver(
        billing_client,
        stripe,
        "customer.subscription.updated",
        subscription(account.id, price="price_team_m"),
    )
    assert plan_of(db, key) == "pilot" and db.get(ApiKey, key.id).billing_plan is None
    deliver(
        billing_client,
        stripe,
        "customer.subscription.deleted",
        subscription(account.id, status="canceled", price="price_team_m"),
    )
    assert plan_of(db, key) == "pilot"  # never touched again


def test_a_storm_of_deliveries_never_starves_the_pool(billing_client, stripe, db, settings):
    """QA F-039: 20 deliveries at once for one subscription with Stripe slow took every pooled
    connection (an unrelated search waited 17.7 s). At most WEBHOOKS_AT_ONCE deliveries run per
    process; one more is a 503 at once, before any database work, and Stripe delivers it again."""
    import threading

    from app.api import routes_billing
    from app.db.session import get_engine

    pool = get_engine().pool
    account = signed_in(billing_client, db, settings)
    key = free_key(db, settings, account)
    deliver(billing_client, stripe, "customer.subscription.created", subscription(account.id))
    db.close()
    handler, held = stripe.handler, []

    def slow(request):
        if request.url.path == "/v1/subscriptions/sub_1":
            held.append(pool.checkedout())  # connections out while Stripe is slow
            time.sleep(0.3)
        return handler(request)

    billing_client.app.state.billing_http = httpx.Client(transport=httpx.MockTransport(slow))
    stripe.subscriptions["sub_1"] = subscription(account.id, price="price_team_m")
    events = [
        event(
            "customer.subscription.updated",
            subscription(account.id, price="price_team_m"),
            eid=f"evt_storm_{n}",
        )
        for n in range(12)
    ]
    answers: dict[str, int] = {}

    def send(e):
        answers[e["id"]] = post_event(billing_client, e).status_code

    threads = [threading.Thread(target=send, args=(e,)) for e in events]
    for t in threads:
        t.start()
    time.sleep(0.2)
    started = time.monotonic()
    # a keyless read (a keyed one also writes last_used_at, which SQLite serialises behind the
    # deliveries' write lock; PostgreSQL locks rows only: QA measures that there)
    search = billing_client.get("/v1/public/companies/search", params={"q": "apple"})
    latency = time.monotonic() - started
    for t in threads:
        t.join()
    assert routes_billing.WEBHOOKS_AT_ONCE == 4
    assert search.status_code == 200 and latency < 1.0
    assert max(held) <= 5, held  # 4 deliveries at most, plus the search
    refused = [eid for eid, code in answers.items() if code == 503]
    assert refused and set(answers.values()) <= {200, 503}
    # Stripe delivers the refused ones again later: each is applied once
    for e in events:
        if e["id"] in refused:
            assert post_event(billing_client, e).json() == {"received": True, "duplicate": False}
    assert db.scalar(select(func.count(BillingWebhookEvent.id))) == 1 + len(events)
    assert plan_of(db, key) == "team"
