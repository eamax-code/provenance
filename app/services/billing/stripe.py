"""Stripe, the primary provider, over its REST API with httpx (no Stripe SDK).

- Checkout: a Checkout Session in subscription mode for one price, with the launch coupon only
  when the account is eligible (decided by catalog.launch_eligible, never by the client).
- Portal: a Billing Portal session for the customer.
- Webhooks: the Stripe-Signature header is HMAC-SHA256 over "<t>.<raw body>" with the endpoint's
  signing secret; t must be within the tolerance, and each v1 signature is compared in constant
  time. https://docs.stripe.com/webhooks#verify-manually

The secret key goes in the Authorization header only: never in a URL, a log line or argv.
Subscription objects are read in both shapes Stripe has served: current_period_end at the top
(before API 2025-03-31) or on the subscription item (after), and `discount` or `discounts`.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import logging
import re
import secrets
import time
from collections.abc import Mapping
from datetime import UTC, datetime, timedelta

import httpx

from app.core.config import Settings

from .base import (
    CheckoutRequest,
    CheckoutSession,
    ProviderError,
    SubscriptionState,
    WebhookEvent,
    WebhookInvalid,
    from_unix,
    safe_https_url,
)

logger = logging.getLogger("app.billing")

API = "https://api.stripe.com"
CHECKOUT_HOSTS = ("checkout.stripe.com",)
PORTAL_HOSTS = ("billing.stripe.com",)
STATUS = {"incomplete_expired": "canceled"}  # the rest keep Stripe's name
SUBSCRIPTION_EVENTS = (
    "customer.subscription.created",
    "customer.subscription.updated",
    "customer.subscription.deleted",
    "customer.subscription.paused",
    "customer.subscription.resumed",
)


def parse_signature_header(header: str) -> tuple[int | None, list[str]]:
    """(t, [v1 signatures]) from 't=...,v1=...,v1=...,v0=...'; v0 and unknown parts ignored."""
    ts, sigs = None, []
    for part in (header or "").split(","):
        name, _, value = part.strip().partition("=")
        if name == "t" and value.isdigit() and len(value) <= 12:  # QA F-026: no huge numbers
            ts = int(value)
        elif name == "v1" and value:
            sigs.append(value)
    return ts, sigs


def sign(secret: str, timestamp: int, body: bytes) -> str:
    """The v1 signature Stripe sends (also what the tests sign their fixtures with)."""
    payload = str(timestamp).encode() + b"." + body
    return hmac.new(secret.encode("utf-8"), payload, hashlib.sha256).hexdigest()


def verify_signature(
    secret: str, header: str, body: bytes, tolerance: int, now: int | None = None
) -> None:
    if not secret:
        raise WebhookInvalid("no webhook secret configured")
    ts, sigs = parse_signature_header(header)
    if ts is None or not sigs:
        raise WebhookInvalid("no timestamp or v1 signature")
    current = int(time.time()) if now is None else now
    if abs(current - ts) > tolerance:
        raise WebhookInvalid("timestamp outside the tolerance")
    expected = sign(secret, ts, body).encode("ascii")
    # every candidate is compared (no early exit on the first match's position)
    ok = False
    for s in sigs:
        ok |= hmac.compare_digest(expected, s.encode("ascii", "replace"))
    if not ok:
        raise WebhookInvalid("signature mismatch")


def _id(value) -> str | None:
    """A Stripe reference: an id string, or an expanded object's id."""
    if isinstance(value, dict):
        value = value.get("id")
    return value if isinstance(value, str) and value else None


class StripeProvider:
    name = "stripe"

    def __init__(self, settings: Settings, http: httpx.Client | None = None):
        self.settings = settings
        self.http = http or httpx.Client(timeout=10.0)

    # ---- API calls --------------------------------------------------------------------------

    def _headers(self, idempotency_key: str | None = None) -> dict[str, str]:
        h = {"Authorization": f"Bearer {self.settings.stripe_secret_key}"}
        if self.settings.stripe_api_version:
            h["Stripe-Version"] = self.settings.stripe_api_version
        if idempotency_key:
            h["Idempotency-Key"] = idempotency_key
        return h

    def _call(self, method: str, path: str, data: dict | None = None, idem: str | None = None):
        try:
            r = self.http.request(method, API + path, data=data, headers=self._headers(idem))
        except httpx.HTTPError as exc:
            logger.warning("stripe request failed: %s %s (%s)", method, path, type(exc).__name__)
            raise ProviderError("Stripe did not answer") from None
        if r.status_code >= 400:
            try:
                err = r.json().get("error") or {}
            except ValueError:
                err = {}
            # type and code only: Stripe's message can quote what was sent
            logger.warning(
                "stripe %s %s: %s %s/%s",
                method,
                path,
                r.status_code,
                err.get("type"),
                err.get("code"),
            )
            raise ProviderError(f"Stripe answered {r.status_code}")
        try:
            return r.json()
        except ValueError:
            raise ProviderError("Stripe answered without JSON") from None

    def create_customer(self, account_id: str, email: str) -> str:
        data = {"email": email, "metadata[account_id]": account_id}
        out = self._call("POST", "/v1/customers", data, "cus-" + account_id)  # one per account
        cid = out.get("id")
        if not isinstance(cid, str) or not re.fullmatch(r"cus_[A-Za-z0-9]{1,64}", cid):
            raise ProviderError("Stripe returned no customer")
        return cid

    def create_checkout(self, req: CheckoutRequest) -> CheckoutSession:
        data = {
            "mode": "subscription",
            "line_items[0][price]": req.price_id,
            "line_items[0][quantity]": "1",
            "client_reference_id": req.account_id,
            "metadata[account_id]": req.account_id,
            # on the subscription too, so its own events name the account
            "subscription_data[metadata][account_id]": req.account_id,
            "subscription_data[metadata][launch_offer]": "1" if req.launch_offer else "0",
            "success_url": req.success_url,
            "cancel_url": req.cancel_url,
        }
        if req.customer_id:
            data["customer"] = req.customer_id
        else:
            data["customer_email"] = req.email
        if req.coupon_id:
            data["discounts[0][coupon]"] = req.coupon_id  # never with promotion codes
        session = self._call("POST", "/v1/checkout/sessions", data, secrets.token_hex(16))
        sid = session.get("id")
        if not isinstance(sid, str) or not re.fullmatch(r"cs_[A-Za-z0-9_]{1,200}", sid):
            raise ProviderError("Stripe returned no checkout session")
        expires = from_unix(session.get("expires_at")) or datetime.now(UTC) + timedelta(hours=1)
        return CheckoutSession(sid, safe_https_url(session.get("url"), CHECKOUT_HOSTS), expires)

    def checkout_status(self, session_id: str) -> str:
        if not re.fullmatch(r"cs_[A-Za-z0-9_]{1,200}", session_id):
            raise ProviderError("not a Stripe checkout session id")
        status = self._call("GET", f"/v1/checkout/sessions/{session_id}").get("status")
        return status if status in ("open", "complete", "expired") else "expired"

    def expire_checkout(self, session_id: str) -> None:
        if not re.fullmatch(r"cs_[A-Za-z0-9_]{1,200}", session_id):
            raise ProviderError("not a Stripe checkout session id")
        self._call("POST", f"/v1/checkout/sessions/{session_id}/expire", {})

    def create_portal(self, customer_id: str, return_url: str) -> str:
        data = {"customer": customer_id, "return_url": return_url}
        session = self._call("POST", "/v1/billing_portal/sessions", data, secrets.token_hex(16))
        return safe_https_url(session.get("url"), PORTAL_HOSTS)

    def fetch_subscription(self, subscription_id: str) -> SubscriptionState:
        if not re.fullmatch(r"sub_[A-Za-z0-9]{1,64}", subscription_id):
            raise ProviderError("not a Stripe subscription id")
        return self.subscription_state(self._call("GET", f"/v1/subscriptions/{subscription_id}"))

    def retrieve(self, kind: str, object_id: str) -> dict:
        """A price or coupon, for the catalog check (scripts/billing_catalog.py)."""
        if kind not in ("prices", "coupons") or "/" in object_id or not object_id.isascii():
            raise ProviderError("not a catalog object")
        return self._call("GET", f"/v1/{kind}/{object_id}")

    # ---- webhooks ---------------------------------------------------------------------------

    def verify_webhook(self, body: bytes, headers: Mapping[str, str]) -> tuple[dict, str]:
        verify_signature(
            self.settings.stripe_webhook_secret,
            headers.get("stripe-signature", ""),
            body,
            self.settings.billing_webhook_tolerance_seconds,
        )
        try:
            payload = json.loads(body)
        except ValueError:
            raise WebhookInvalid("body is not JSON") from None
        if not isinstance(payload, dict) or not isinstance(payload.get("id"), str):
            raise WebhookInvalid("not an event")
        return payload, payload["id"]

    def parse_event(self, payload: dict, delivery_id: str) -> WebhookEvent:
        etype = str(payload.get("type") or "")
        created = from_unix(payload.get("created"))
        if created is None:
            raise WebhookInvalid("event without a creation time")
        obj = (payload.get("data") or {}).get("object") or {}
        base = {"event_id": delivery_id, "event_type": etype, "created": created}
        if etype == "checkout.session.completed":
            if obj.get("mode") != "subscription":
                return WebhookEvent(**base, kind="ignored")
            return WebhookEvent(
                **base,
                kind="checkout_completed",
                account_id=obj.get("client_reference_id")
                or (obj.get("metadata") or {}).get("account_id"),
                customer_id=_id(obj.get("customer")),
                subscription_id=_id(obj.get("subscription")),
                checkout_id=_id(obj),
            )
        if etype in SUBSCRIPTION_EVENTS:
            state = self.subscription_state(obj, deleted=etype.endswith(".deleted"))
            return WebhookEvent(
                **base,
                kind="subscription",
                account_id=state.account_id,
                customer_id=state.customer_id,
                subscription_id=state.subscription_id,
                subscription=state,
            )
        if etype in ("invoice.paid", "invoice.payment_succeeded", "invoice.payment_failed"):
            sub = _id(obj.get("subscription")) or _id(
                ((obj.get("parent") or {}).get("subscription_details") or {}).get("subscription")
            )
            if not sub:
                return WebhookEvent(**base, kind="ignored")
            kind = "payment_failed" if etype.endswith("failed") else "payment_succeeded"
            return WebhookEvent(
                **base, kind=kind, customer_id=_id(obj.get("customer")), subscription_id=sub
            )
        return WebhookEvent(**base, kind="ignored")

    def subscription_state(self, obj: dict, deleted: bool = False) -> SubscriptionState:
        sub_id = _id(obj)
        if not sub_id:
            raise WebhookInvalid("subscription without an id")
        items = ((obj.get("items") or {}).get("data")) or [{}]
        item = items[0] if isinstance(items[0], dict) else {}
        status = "canceled" if deleted else str(obj.get("status") or "incomplete")
        period_end = obj.get("current_period_end") or item.get("current_period_end")
        meta = obj.get("metadata") or {}
        coupons, ends = self._discounts(obj)
        launch_ids = self._launch_ids()
        launch = bool(coupons & launch_ids) if coupons else meta.get("launch_offer") == "1"
        return SubscriptionState(
            subscription_id=sub_id,
            customer_id=_id(obj.get("customer")),
            account_id=meta.get("account_id"),
            price_id=_id(item.get("price") or {}) or _id(item.get("plan")),
            status=STATUS.get(status, status),
            current_period_end=from_unix(period_end),
            cancel_at_period_end=bool(obj.get("cancel_at_period_end") or obj.get("cancel_at")),
            launch_offer=launch,
            launch_offer_ends_at=ends if launch else None,
            started_at=from_unix(obj.get("start_date")),
        )

    def _launch_ids(self) -> set[str]:
        from .catalog import launch_coupon_ids

        return launch_coupon_ids(self.settings)

    @staticmethod
    def _discounts(obj: dict):
        """Coupon ids on the subscription and the launch discount's end, when Stripe sent the
        discount objects (unexpanded ids say nothing; then our own metadata flag is used)."""
        found = [obj.get("discount")] + list(obj.get("discounts") or [])
        coupons, ends = set(), None
        for d in found:
            if not isinstance(d, dict):
                continue
            coupon = d.get("coupon") or (d.get("source") or {}).get("coupon")
            if cid := _id(coupon):
                coupons.add(cid)
            ends = from_unix(d.get("end")) or ends
        return coupons, ends
