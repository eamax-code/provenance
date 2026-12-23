"""The billing providers' pure parts: webhook signatures (Stripe's scheme, Standard Webhooks for
Polar), the subscription shapes each serves, the provider URL check, and the catalog rules from
app/core/plans.py. Nothing here reaches a network."""

from __future__ import annotations

import json
import time
from datetime import UTC, date, datetime

import httpx
import pytest

from app.core import plans
from app.core.config import Settings
from app.services.billing import ProviderError, WebhookInvalid, catalog
from app.services.billing import polar as P
from app.services.billing import stripe as S
from app.services.billing.base import safe_https_url

SECRET = "whsec_unit_test_only"


def _settings(**kw) -> Settings:
    base = {
        "database_url": "sqlite://",
        "billing_provider": "stripe",
        "stripe_secret_key": "sk_test_unit",
        "stripe_webhook_secret": SECRET,
        "billing_price_builder_monthly": "price_b_m",
        "billing_price_builder_yearly": "price_b_y",
        "billing_launch_coupon_builder": "co_b",
    }
    return Settings(**{**base, **kw})


def test_stripe_signature_accepts_only_its_own_fresh_signature():
    body = b'{"id":"evt_1"}'
    now = 1_800_000_000
    good = f"t={now},v1={S.sign(SECRET, now, body)}"
    S.verify_signature(SECRET, good, body, 300, now=now)
    S.verify_signature(SECRET, good, body, 300, now=now + 300)  # at the edge of the tolerance
    cases = {
        "wrong secret": (f"t={now},v1={S.sign('whsec_other', now, body)}", body, now),
        "body changed": (good, body + b" ", now),
        "too old": (good, body, now + 301),
        "from the future": (good, body, now - 301),
        "no v1": (f"t={now},v0={S.sign(SECRET, now, body)}", body, now),
        "no timestamp": (f"v1={S.sign(SECRET, now, body)}", body, now),
        "empty": ("", body, now),
        "timestamp swapped": (f"t={now + 1},v1={S.sign(SECRET, now, body)}", body, now),
        "non-ascii": (f"t={now},v1=é", body, now),
    }
    for name, (header, b, at) in cases.items():
        with pytest.raises(WebhookInvalid):
            S.verify_signature(SECRET, header, b, 300, now=at)
        assert name
    with pytest.raises(WebhookInvalid):
        S.verify_signature("", good, body, 300, now=now)  # no secret configured: never accept


def test_polar_standard_webhooks_signature():
    body = b'{"type":"subscription.updated"}'
    now = 1_800_000_000
    sig = P.sign(SECRET, "msg_1", now, body)
    headers = {
        "webhook-id": "msg_1",
        "webhook-timestamp": str(now),
        "webhook-signature": f"v1,AAAA {sig}",
    }
    assert P.verify_signature(SECRET, headers, body, 300, now=now) == "msg_1"
    for bad in (
        {**headers, "webhook-id": "msg_2"},  # the id is signed: a replay under a new id fails
        {**headers, "webhook-signature": "v1,AAAA"},
        {**headers, "webhook-timestamp": str(now - 400)},
        {k: v for k, v in headers.items() if k != "webhook-id"},
    ):
        with pytest.raises(WebhookInvalid):
            P.verify_signature(SECRET, bad, body, 300, now=now)


def test_stripe_reads_both_subscription_shapes():
    provider = S.StripeProvider(
        _settings(), httpx.Client(transport=httpx.MockTransport(lambda r: httpx.Response(500)))
    )
    old = {  # before API 2025-03-31: the period at the top, one `discount` object
        "id": "sub_1",
        "customer": {"id": "cus_1"},
        "status": "active",
        "current_period_end": 1_800_000_000,
        "cancel_at_period_end": False,
        "discount": {"coupon": {"id": "co_b"}, "end": 1_815_000_000},
        "metadata": {"account_id": "a"},
        "items": {"data": [{"price": {"id": "price_b_m"}}]},
    }
    s = provider.subscription_state(old)
    assert s.customer_id == "cus_1" and s.price_id == "price_b_m"
    assert s.current_period_end == datetime.fromtimestamp(1_800_000_000, UTC)
    assert s.launch_offer is True and s.launch_offer_ends_at is not None
    new = {  # after: the period on the item, `discounts` as ids, our metadata flag
        "id": "sub_2",
        "customer": "cus_2",
        "status": "incomplete_expired",
        "cancel_at": 1,
        "discounts": ["di_1"],
        "metadata": {"account_id": "a", "launch_offer": "0"},
        "items": {"data": [{"current_period_end": 1_800_000_100, "price": {"id": "price_b_y"}}]},
    }
    s = provider.subscription_state(new)
    assert s.status == "canceled" and s.cancel_at_period_end is True
    assert s.current_period_end == datetime.fromtimestamp(1_800_000_100, UTC)
    assert s.launch_offer is False
    assert provider.subscription_state(old, deleted=True).status == "canceled"
    # a checkout in payment mode, or an invoice with no subscription, is not ours to act on
    ev = provider.parse_event(
        {
            "type": "checkout.session.completed",
            "created": 1,
            "data": {"object": {"mode": "payment"}},
        },
        "evt_1",
    )
    assert ev.kind == "ignored"
    ev = provider.parse_event(
        {"type": "invoice.paid", "created": 1, "data": {"object": {"id": "in_1"}}}, "evt_2"
    )
    assert ev.kind == "ignored"
    with pytest.raises(WebhookInvalid):
        provider.parse_event({"type": "invoice.paid", "data": {}}, "evt_3")  # no created


def test_polar_subscription_shape_and_checkout_body():
    sent = []

    def handler(request: httpx.Request) -> httpx.Response:
        sent.append(request)
        if request.url.path == "/v1/checkouts/":
            return httpx.Response(
                201,
                json={
                    "id": "co_1",
                    "url": "https://sandbox.polar.sh/checkout/x",
                    "expires_at": "2027-01-01T00:00:00Z",
                },
            )
        return httpx.Response(201, json={"customer_portal_url": "https://evil.example/p"})

    settings = _settings(
        billing_provider="polar", polar_access_token="polar_oat_unit", polar_webhook_secret=SECRET
    )
    provider = P.PolarProvider(settings, httpx.Client(transport=httpx.MockTransport(handler)))
    from app.services.billing.base import CheckoutRequest

    session = provider.create_checkout(
        CheckoutRequest(
            "acc-1", "a@example.com", None, "prod_b", "co_b", True, "https://s/ok", "https://s/no"
        )
    )
    assert session.url == "https://sandbox.polar.sh/checkout/x" and session.session_id == "co_1"
    body = json.loads(sent[-1].content)
    assert sent[-1].url.host == "sandbox-api.polar.sh"
    assert body["products"] == ["prod_b"] and body["external_customer_id"] == "acc-1"
    assert body["discount_id"] == "co_b" and body["allow_discount_codes"] is False
    assert sent[-1].headers["authorization"] == "Bearer polar_oat_unit"
    with pytest.raises(ProviderError):  # a portal link off Polar's hosts is refused
        provider.create_portal("cus_1", "https://s/back")
    ev = provider.parse_event(
        {
            "type": "subscription.revoked",
            "timestamp": "2026-12-22T10:00:00Z",
            "data": {
                "id": "s1",
                "status": "active",
                "product_id": "prod_b",
                "customer": {"id": "c1", "external_id": "acc-1"},
                "current_period_end": "2027-01-22T10:00:00Z",
                "discount_id": "co_b",
            },
        },
        "msg_1",
    )
    s = ev.subscription
    assert ev.kind == "subscription" and s.status == "canceled" and s.account_id == "acc-1"
    assert s.price_id == "prod_b" and s.launch_offer is True and s.customer_id == "c1"


def test_provider_urls_must_be_https_on_its_own_hosts():
    ok = "https://checkout.stripe.com/c/pay/cs_1"
    assert safe_https_url(ok, ("checkout.stripe.com",)) == ok
    for bad in (
        "http://checkout.stripe.com/x",
        "https://checkout.stripe.com.evil.example/x",
        "https://user@checkout.stripe.com/x",
        "javascript:alert(1)",
        None,
        5,
    ):
        with pytest.raises(ProviderError):
            safe_https_url(bad, ("checkout.stripe.com",))


def test_stripe_errors_never_echo_the_provider_body():
    def handler(request):
        return httpx.Response(
            400,
            json={
                "error": {"type": "invalid_request_error", "message": "No such price: sk_live_x"}
            },
        )

    provider = S.StripeProvider(_settings(), httpx.Client(transport=httpx.MockTransport(handler)))
    with pytest.raises(ProviderError) as exc:
        provider.fetch_subscription("sub_1")
    assert "sk_live" not in str(exc.value)
    paths = []

    def anything(request):
        paths.append(request.url.path)
        return httpx.Response(200, json={"id": "sub_x", "status": "active"})

    open_ = S.StripeProvider(_settings(), httpx.Client(transport=httpx.MockTransport(anything)))
    for bad in ("../v1/customers", "cus_1", "sub_1/../../v1/charges"):
        with pytest.raises(ProviderError):
            open_.fetch_subscription(bad)  # never a path an event chose
    assert paths == []


def test_catalog_follows_plans_py():
    assert catalog.SELLABLE == ("analyst", "builder", "team")  # Enterprise is by contract
    s = _settings()
    assert catalog.plan_for_price(s, "price_b_y") == ("builder", "yearly")
    assert catalog.plan_for_price(s, "price_unknown") is None
    assert catalog.plan_for_price(s, "") is None
    assert catalog.price_id(s, "enterprise", "monthly") is None
    for plan in catalog.SELLABLE:
        p = plans.PLANS[plan]
        want = catalog.expected_amounts(plan)
        assert want["monthly"] == p.price_usd_per_month * 100
        assert want["yearly"] == p.annual_price_usd_per_month * 12 * 100
        assert (
            want["launch_amount_off"]
            == (p.price_usd_per_month - p.launch_price_usd_per_month) * 100
        )
    assert catalog.expected_amounts("builder") == {
        "monthly": 15900,
        "yearly": 152400,
        "launch_amount_off": 6400,
    }


def test_launch_window_and_eligibility(monkeypatch):
    s = _settings()
    today = date(2027, 2, 10)
    monkeypatch.setattr(plans, "LAUNCH_STARTS", None)
    assert catalog.launch_window() is None  # null until go-live
    assert not catalog.launch_eligible(s, "builder", "monthly", today, True)
    monkeypatch.setattr(plans, "LAUNCH_STARTS", "2027-01-31")
    assert catalog.launch_window() == (date(2027, 1, 31), date(2027, 4, 30))
    assert catalog.launch_eligible(s, "builder", "monthly", today, True)
    assert not catalog.launch_eligible(s, "builder", "yearly", today, True)  # no stacking
    assert not catalog.launch_eligible(s, "builder", "monthly", today, False)  # first only
    assert not catalog.launch_eligible(s, "builder", "monthly", date(2027, 5, 1), True)
    assert not catalog.launch_eligible(s, "builder", "monthly", date(2027, 1, 30), True)
    assert not catalog.launch_eligible(s, "analyst", "monthly", today, True)  # no coupon set


def test_the_catalog_check_finds_every_mismatch():
    s = _settings()
    good = {
        ("prices", "price_b_m"): {
            "unit_amount": 15900,
            "currency": "usd",
            "active": True,
            "recurring": {"interval": "month", "interval_count": 1},
        },
        ("prices", "price_b_y"): {
            "unit_amount": 152400,
            "currency": "usd",
            "active": True,
            "recurring": {"interval": "year", "interval_count": 1},
        },
        ("coupons", "co_b"): {
            "amount_off": 6400,
            "currency": "usd",
            "duration": "repeating",
            "duration_in_months": 6,
            "valid": True,
        },
    }
    problems = catalog.check_stripe_catalog(s, lambda k, i: good[(k, i)])
    assert [p for p in problems if p.startswith("builder")] == []
    assert any(p.startswith("analyst monthly: no BILLING_PRICE") for p in problems)
    # QA F-021: a plan with a launch price and no coupon configured is a mismatch too
    assert "team: no BILLING_LAUNCH_COUPON_TEAM set" in problems
    bad = {
        **good,
        ("prices", "price_b_m"): {**good[("prices", "price_b_m")], "unit_amount": 9500},
        ("coupons", "co_b"): {**good[("coupons", "co_b")], "percent_off": 40, "amount_off": None},
    }
    problems = catalog.check_stripe_catalog(s, lambda k, i: bad[(k, i)])
    assert any("builder monthly (price_b_m): 9500" in p for p in problems)
    assert any("builder launch coupon (co_b)" in p for p in problems)


def test_billing_needs_its_keys_and_a_price():
    assert Settings(database_url="sqlite://").billing_enabled is False
    assert _settings(**ALL_SIX).billing_enabled is True  # F-079: all six prices
    assert "STRIPE_WEBHOOK_SECRET" in _settings(stripe_webhook_secret="").billing_problem()
    assert "BILLING_PRICE_ANALYST_MONTHLY" in _settings().billing_problem()  # builder's only
    none = {
        f"billing_price_{p}_{i}": ""
        for p in ("analyst", "builder", "team")
        for i in ("monthly", "yearly")
    }
    assert "BILLING_PRICE" in _settings(**none).billing_problem()
    assert "POLAR_ACCESS_TOKEN" in _settings(billing_provider="polar").billing_problem()
    prod = _settings(**ALL_SIX, app_env="production", public_base_url="https://x.example")
    assert any("test-mode" in w for w in prod.startup_warnings())
    assert time.time() > 0


ALL_SIX = {f"billing_price_{p}_{i}": f"price_{p}_{i}" for p in ("analyst", "builder", "team")
           for i in ("monthly", "yearly")}  # fmt: skip
COUPONS = {f"billing_launch_coupon_{p}": f"co_{p}" for p in ("analyst", "builder", "team")}


def test_f079_billing_needs_all_six_prices_not_any_one():
    # QA F-079: billing switched on with one price configured; checkout then 4xx'd for the rest
    assert _settings(**ALL_SIX).billing_enabled is True
    for missing in ALL_SIX:
        s = _settings(**{**ALL_SIX, missing: ""})
        assert s.billing_enabled is False, missing
        assert missing.upper() in s.billing_problem(), s.billing_problem()  # names, no values
    assert "price_" not in (_settings(**{**ALL_SIX, "billing_price_team_yearly": ""})
                            .billing_problem())  # fmt: skip


def test_f079_a_missing_launch_coupon_warns_at_startup():
    prod = {"app_env": "production", "public_base_url": "https://x.example"}
    full = _settings(**ALL_SIX, **COUPONS, **prod).startup_warnings()
    assert not any("LAUNCH_COUPON" in w for w in full), full
    gap = _settings(**ALL_SIX, **{**COUPONS, "billing_launch_coupon_team": ""}, **prod)
    warned = [w for w in gap.startup_warnings() if "LAUNCH_COUPON" in w]
    assert warned and "BILLING_LAUNCH_COUPON_TEAM" in warned[0] and "co_" not in warned[0]
