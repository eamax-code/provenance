"""Billing endpoints (payments stage 1): checkout, portal and status for a signed-in account, and
the provider's webhook. Off (no provider configured), each answers 503 billing_not_enabled.

The account routes use the /account/ session cookie (SameSite=Lax) and, being state-changing,
require an Origin or Referer from this site: a request without either is refused (CSRF). Return
URLs are built here from PUBLIC_BASE_URL and an allow-listed path, never taken from the client.
The webhook reads the raw body, checks the provider's signature before anything else, and is
idempotent per provider event id. See docs/contracts/billing.md.
"""

from __future__ import annotations

import logging
import threading
from urllib.parse import urlsplit

from fastapi import APIRouter, Depends, Request
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.api.dependencies import db_session, public_origin, settings_dep
from app.api.routes_account import _signed_in
from app.core.config import Settings
from app.core.errors import APIError
from app.schemas.billing import BillingOut, BillingUrl, CheckoutIn, PortalIn, WebhookAck
from app.schemas.common import ErrorEnvelope
from app.services.billing import Provider, ProviderError, WebhookInvalid, get_provider
from app.services.billing import service as billing

logger = logging.getLogger("app.billing")
# Not in the public reference, like every /v1/account route (cookie-only, site-internal; the
# generated SDKs send X-API-Key and could not call them) and the provider-only webhook. The
# contract is docs/contracts/billing.md; the models below are what the routes return.
router = APIRouter(tags=["billing"], include_in_schema=False)

MAX_WEBHOOK_BYTES = 256 * 1024
# QA F-039: deliveries processed at once per worker. Each holds one pooled connection (and its
# subscription's row lock) while the provider answers the read-back, so a storm of deliveries
# could take the whole pool. Over the cap: 503 at once, before any database work; the provider
# delivers the event again. The lock stays across the read (F-028): our clock cannot order two
# reads of the provider's state, the lock can.
WEBHOOKS_AT_ONCE = 4
_webhook_slots = threading.BoundedSemaphore(WEBHOOKS_AT_ONCE)
_ERRORS = {s: {"model": ErrorEnvelope} for s in (400, 401, 403, 404, 409, 413, 422, 503)}
NOT_ENABLED = "Billing is not enabled on this deployment."


def provider_for(request: Request, settings: Settings) -> Provider:
    provider = get_provider(settings, getattr(request.app.state, "billing_http", None))
    if provider is None:
        raise APIError(503, "billing_not_enabled", NOT_ENABLED)
    return provider


def require_same_origin(request: Request) -> None:
    """A cookie-authenticated change must name this site in Origin (or Referer): browsers send
    Origin on every POST, so a missing one is a forged or non-browser request."""
    origin = request.headers.get("origin") or request.headers.get("referer")
    if not origin or urlsplit(origin).netloc != request.url.netloc:
        raise APIError(403, "forbidden", "Requests must come from this site.")


def enabled(request: Request, settings: Settings = Depends(settings_dep)) -> Provider:
    """The provider, resolved before the sign-in check: off answers 503 even signed out."""
    return provider_for(request, settings)


def _urls(request: Request, settings: Settings, path: str | None) -> tuple[str, str]:
    base = public_origin(request, settings) + (path or "/account/")
    return base + "?checkout=success", base + "?checkout=cancelled"


@router.get(
    "/v1/account/billing",
    response_model=BillingOut,
    responses={200: {"model": BillingOut}, **_ERRORS},
    summary="Your plan and subscription",
    description="The plan the account's keys are on, the subscription's interval and status, "
    "the renewal date and the launch offer's end. Needs the /account/ sign-in cookie.",
)
def subscription(
    request: Request,
    provider: Provider = Depends(enabled),
    found=Depends(_signed_in),
    db: Session = Depends(db_session),
    settings: Settings = Depends(settings_dep),
):
    return billing.billing_view(db, settings, found[0])


@router.post(
    "/v1/account/billing/checkout",
    response_model=BillingUrl,
    responses=_ERRORS,
    summary="Start a checkout for a paid plan",
    description="Returns the provider's hosted checkout page. The plan changes only when the "
    "provider confirms the payment (by signed webhook), never from this request. The launch "
    "price is applied when the account is eligible (monthly, first subscription, sign-up "
    "window open).",
)
def checkout(
    body: CheckoutIn,
    request: Request,
    provider: Provider = Depends(enabled),
    found=Depends(_signed_in),
    db: Session = Depends(db_session),
    settings: Settings = Depends(settings_dep),
):
    require_same_origin(request)
    success, cancel = _urls(request, settings, body.return_path)
    try:
        with billing.checkout_slot(found[0].id):
            url = billing.start_checkout(
                db, settings, provider, found[0], body.plan, body.interval, success, cancel
            )
    except billing.CheckoutThrottled as exc:
        db.rollback()
        raise APIError(
            429, "rate_limited", f"Checkout: {exc}.", headers={"Retry-After": "60"}
        ) from None
    except billing.PaymentDue:
        db.rollback()
        raise APIError(
            409,
            "conflict",
            "A subscription of this account is past due: pay or "
            "cancel it in the billing portal first.",
        ) from None
    except billing.CheckoutBusy:
        db.rollback()
        raise APIError(
            409,
            "conflict",
            "A checkout for another plan is still open; finish it or try again when it expires.",
        ) from None
    except LookupError:
        db.rollback()
        raise APIError(
            409,
            "conflict",
            "This account already has a subscription; change or cancel it in the billing portal.",
        ) from None
    except ValueError as exc:
        db.rollback()
        raise APIError(422, "invalid_parameter", str(exc), details={"param": "plan"}) from None
    except ProviderError:
        db.rollback()
        raise APIError(
            503,
            "service_unavailable",
            "The payment provider is not answering; try again in a minute.",
        ) from None
    return BillingUrl(url=url)


@router.post(
    "/v1/account/billing/portal",
    response_model=BillingUrl,
    responses=_ERRORS,
    summary="Open the billing portal",
    description="Returns the provider's hosted portal: change plan or card, cancel, invoices.",
)
def portal(
    request: Request,
    body: PortalIn | None = None,
    provider: Provider = Depends(enabled),
    found=Depends(_signed_in),
    db: Session = Depends(db_session),
    settings: Settings = Depends(settings_dep),
):
    require_same_origin(request)
    customer = billing.customer_id(db, found[0], provider.name)
    db.commit()  # no connection held while the provider answers (QA F-029)
    if customer is None:
        raise APIError(404, "no_billing_account", "This account has not subscribed yet.")
    _, back = _urls(request, settings, body.return_path if body else None)
    try:
        url = provider.create_portal(customer, back.rsplit("?", 1)[0])
    except ProviderError:
        raise APIError(
            503,
            "service_unavailable",
            "The payment provider is not answering; try again in a minute.",
        ) from None
    return BillingUrl(url=url)


async def raw_body(request: Request) -> bytes:
    declared = request.headers.get("content-length", "")
    if declared.isdigit() and int(declared) > MAX_WEBHOOK_BYTES:
        raise APIError(413, "payload_too_large", "The webhook body is too large.")
    body = b""
    async for chunk in request.stream():
        body += chunk
        if len(body) > MAX_WEBHOOK_BYTES:
            raise APIError(413, "payload_too_large", "The webhook body is too large.")
    return body


@router.post(
    "/v1/billing/webhooks/{provider}",
    response_model=WebhookAck,
    responses=_ERRORS,
    summary="Billing provider webhook",
    description="Called by the payment provider (stripe or polar), not by API clients. The raw "
    "body's signature is checked first; each event is applied once.",
)
def webhook(
    provider: str,
    request: Request,
    body: bytes = Depends(raw_body),
    db: Session = Depends(db_session),
    settings: Settings = Depends(settings_dep),
):
    active = provider_for(request, settings)
    if provider != active.name:
        raise APIError(404, "not_found", "No webhook for that provider on this deployment.")
    headers = {k.lower(): v for k, v in request.headers.items()}
    try:
        payload, delivery_id = active.verify_webhook(body, headers)
        event = active.parse_event(payload, delivery_id)
    except WebhookInvalid as exc:
        logger.warning("billing webhook refused: %s", exc)
        raise APIError(400, "invalid_signature", "The webhook signature does not verify.") from None
    if not _webhook_slots.acquire(blocking=False):
        raise APIError(
            503,
            "service_unavailable",
            "Busy; deliver the event again later.",
            headers={"Retry-After": "5"},
        )
    try:
        outcome = billing.apply_event(db, settings, active, event)
        db.commit()
    except billing.DuplicateEvent:
        db.rollback()
        return WebhookAck(duplicate=True)
    except (ProviderError, IntegrityError):
        # nothing recorded: the provider retries the delivery (IntegrityError: the same new
        # subscription saved by a concurrent delivery; the retry reads it back again)
        db.rollback()
        raise APIError(
            503, "service_unavailable", "Could not read the subscription; retry later."
        ) from None
    finally:
        db.close()  # the connection back to the pool before the slot is freed
        _webhook_slots.release()
    logger.info("billing event %s %s: %s", event.event_type, event.event_id, outcome)
    return WebhookAck()
