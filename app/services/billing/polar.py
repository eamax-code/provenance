"""Polar (a merchant of record), the fallback provider behind the same interface.

UNTESTED AGAINST A LIVE POLAR SANDBOX. Written from Polar's public API and webhook docs (22 Dec
2026) and tested only with recorded-shape fixtures and a mocked transport. Before switching
BILLING_PROVIDER=polar: run one sandbox checkout end to end, confirm the field names below
(products, external_customer_id, discount_id, customer_portal_url, recurring_interval) and the
webhook signature on a real delivery.

- Checkout: POST /v1/checkouts/ with the product (BILLING_PRICE_* holds Polar product ids), our
  account id as external_customer_id and in metadata, and the launch discount when eligible.
- Portal: POST /v1/customer-sessions/ for the customer; Polar returns customer_portal_url.
- Webhooks: Standard Webhooks. webhook-signature holds "v1,<base64 HMAC-SHA256>" entries over
  "<webhook-id>.<webhook-timestamp>.<raw body>"; Polar's own SDK keys the HMAC with the secret's
  UTF-8 bytes (it base64-encodes the secret before handing it to standardwebhooks, which decodes
  it again). The access token goes in the Authorization header only.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import logging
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
    from_iso,
    safe_https_url,
)

logger = logging.getLogger("app.billing")

API = {"production": "https://api.polar.sh", "sandbox": "https://sandbox-api.polar.sh"}
HOSTS = ("polar.sh", "buy.polar.sh", "sandbox.polar.sh")
SUBSCRIPTION_EVENTS = (
    "subscription.created",
    "subscription.updated",
    "subscription.active",
    "subscription.canceled",
    "subscription.uncanceled",
    "subscription.revoked",
    "subscription.past_due",
)


def sign(secret: str, msg_id: str, timestamp: int, body: bytes) -> str:
    """One Standard Webhooks signature entry, "v1,<base64>"."""
    content = f"{msg_id}.{timestamp}.".encode() + body
    mac = hmac.new(secret.encode("utf-8"), content, hashlib.sha256).digest()
    return "v1," + base64.b64encode(mac).decode("ascii")


def verify_signature(
    secret: str, headers: Mapping[str, str], body: bytes, tolerance: int, now: int | None = None
) -> str:
    """The delivery id when the signature verifies; WebhookInvalid otherwise."""
    if not secret:
        raise WebhookInvalid("no webhook secret configured")
    msg_id = headers.get("webhook-id", "")
    stamp = headers.get("webhook-timestamp", "")
    if not msg_id or not stamp.isdigit():
        raise WebhookInvalid("missing webhook-id or webhook-timestamp")
    current = int(time.time()) if now is None else now
    if abs(current - int(stamp)) > tolerance:
        raise WebhookInvalid("timestamp outside the tolerance")
    expected = sign(secret, msg_id, int(stamp), body).encode("ascii")
    ok = False
    for entry in headers.get("webhook-signature", "").split():
        ok |= hmac.compare_digest(expected, entry.encode("ascii", "replace"))
    if not ok:
        raise WebhookInvalid("signature mismatch")
    return msg_id


class PolarProvider:
    name = "polar"

    def __init__(self, settings: Settings, http: httpx.Client | None = None):
        self.settings = settings
        self.http = http or httpx.Client(timeout=10.0)
        self.api = API[settings.polar_server]

    def _call(self, method: str, path: str, body: dict | None = None):
        headers = {"Authorization": f"Bearer {self.settings.polar_access_token}"}
        try:
            r = self.http.request(method, self.api + path, json=body, headers=headers)
        except httpx.HTTPError as exc:
            logger.warning("polar request failed: %s %s (%s)", method, path, type(exc).__name__)
            raise ProviderError("Polar did not answer") from None
        if r.status_code >= 400:
            logger.warning("polar %s %s: %s", method, path, r.status_code)
            raise ProviderError(f"Polar answered {r.status_code}")
        try:
            return r.json()
        except ValueError:
            raise ProviderError("Polar answered without JSON") from None

    def create_customer(self, account_id: str, email: str) -> None:
        return None  # Polar keys the customer by our account id (external_customer_id)

    def expire_checkout(self, session_id: str) -> None:
        # no documented way to close a Polar checkout early: a second checkout for another plan
        # waits for this one to expire (the service answers 409)
        raise ProviderError("Polar checkouts cannot be closed early")

    def checkout_status(self, session_id: str) -> str:
        if not session_id.replace("-", "").replace("_", "").isalnum():
            raise ProviderError("not a Polar checkout id")
        status = self._call("GET", f"/v1/checkouts/{session_id}").get("status")
        if status in ("confirmed", "succeeded"):
            return "complete"
        return "open" if status == "open" else "expired"

    def create_checkout(self, req: CheckoutRequest) -> CheckoutSession:
        body = {
            "products": [req.price_id],
            "success_url": req.success_url,
            "external_customer_id": req.account_id,
            "metadata": {
                "account_id": req.account_id,
                "launch_offer": "1" if req.launch_offer else "0",
            },
            "allow_discount_codes": False,  # no stacking with the launch offer
        }
        if req.customer_id:
            body["customer_id"] = req.customer_id
        else:
            body["customer_email"] = req.email
        if req.coupon_id:
            body["discount_id"] = req.coupon_id
        out = self._call("POST", "/v1/checkouts/", body)
        sid = out.get("id")
        if not isinstance(sid, str) or not sid.replace("-", "").replace("_", "").isalnum():
            raise ProviderError("Polar returned no checkout")
        expires = from_iso(out.get("expires_at")) or datetime.now(UTC) + timedelta(hours=1)
        return CheckoutSession(sid, safe_https_url(out.get("url"), HOSTS), expires)

    def create_portal(self, customer_id: str, return_url: str) -> str:
        out = self._call("POST", "/v1/customer-sessions/", {"customer_id": customer_id})
        return safe_https_url(out.get("customer_portal_url"), HOSTS)

    def fetch_subscription(self, subscription_id: str) -> SubscriptionState:
        if not subscription_id.replace("-", "").isalnum():
            raise ProviderError("not a Polar subscription id")
        return self.subscription_state(self._call("GET", f"/v1/subscriptions/{subscription_id}"))

    def verify_webhook(self, body: bytes, headers: Mapping[str, str]) -> tuple[dict, str]:
        msg_id = verify_signature(
            self.settings.polar_webhook_secret,
            headers,
            body,
            self.settings.billing_webhook_tolerance_seconds,
        )
        try:
            payload = json.loads(body)
        except ValueError:
            raise WebhookInvalid("body is not JSON") from None
        if not isinstance(payload, dict) or not isinstance(payload.get("data"), dict):
            raise WebhookInvalid("not an event")
        return payload, msg_id

    def parse_event(self, payload: dict, delivery_id: str) -> WebhookEvent:
        etype = str(payload.get("type") or "")
        created = from_iso(payload.get("timestamp"))
        if created is None:
            raise WebhookInvalid("event without a timestamp")
        data = payload.get("data") or {}
        base = {"event_id": delivery_id, "event_type": etype, "created": created}
        if etype == "checkout.updated":
            if data.get("status") != "succeeded":
                return WebhookEvent(**base, kind="ignored")
            return WebhookEvent(
                **base,
                kind="checkout_completed",
                account_id=data.get("external_customer_id")
                or (data.get("metadata") or {}).get("account_id"),
                customer_id=data.get("customer_id"),
                subscription_id=data.get("subscription_id"),
                checkout_id=data.get("id"),
            )
        if etype in SUBSCRIPTION_EVENTS:
            state = self.subscription_state(data, revoked=etype == "subscription.revoked")
            return WebhookEvent(
                **base,
                kind="subscription",
                account_id=state.account_id,
                customer_id=state.customer_id,
                subscription_id=state.subscription_id,
                subscription=state,
            )
        if etype == "order.paid" and data.get("subscription_id"):
            return WebhookEvent(
                **base,
                kind="payment_succeeded",
                customer_id=data.get("customer_id"),
                subscription_id=data["subscription_id"],
            )
        return WebhookEvent(**base, kind="ignored")

    def subscription_state(self, data: dict, revoked: bool = False) -> SubscriptionState:
        sub_id = data.get("id")
        if not isinstance(sub_id, str) or not sub_id:
            raise WebhookInvalid("subscription without an id")
        meta = data.get("metadata") or {}
        customer = data.get("customer") or {}
        from .catalog import launch_coupon_ids

        discount = data.get("discount_id")
        launch = (
            (discount in launch_coupon_ids(self.settings))
            if discount
            else (meta.get("launch_offer") == "1")
        )
        status = "canceled" if revoked else str(data.get("status") or "incomplete")
        return SubscriptionState(
            subscription_id=sub_id,
            customer_id=data.get("customer_id") or customer.get("id"),
            account_id=customer.get("external_id") or meta.get("account_id"),
            price_id=data.get("product_id"),
            status={"incomplete_expired": "canceled"}.get(status, status),
            current_period_end=from_iso(data.get("current_period_end")),
            cancel_at_period_end=bool(data.get("cancel_at_period_end")),
            launch_offer=launch,
            launch_offer_ends_at=None,  # computed from the start (service.launch_end)
            started_at=from_iso(data.get("started_at")),
        )
