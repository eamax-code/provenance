"""/account/upgrade: the "checkout URL" for a paid plan. Pricing links to it, and an MCP agent
whose plan is too low is given it (routes_mcp's 403). A person signed in on /account/ sees the
price (from app/core/plans.py) and continues to the provider's checkout; the plan changes when the
payment's webhook arrives. Mounted whatever OAUTH_ENABLED says (QA, 23 Dec: with billing on and
OAuth off the link must still work); with billing off it says paid plans are not open yet.
Plain server-rendered page, styled later by ui (see the hand-off)."""

from __future__ import annotations

from html import escape
from urllib.parse import urlencode

from fastapi import APIRouter, Depends, Request
from fastapi.responses import RedirectResponse, Response
from sqlalchemy.orm import Session

from app.api.dependencies import db_session, public_origin, settings_dep
from app.api.forms import csrf, csrf_ok, in_thread, read_form, same_origin, signed_in
from app.core import plans
from app.core.config import Settings
from app.services.billing import ProviderError, get_provider
from app.services.billing import service as billing
from app.services.billing.catalog import SELLABLE, launch_eligible
from app.services.billing.polar import HOSTS as POLAR_HOSTS
from app.services.billing.stripe import CHECKOUT_HOSTS as STRIPE_HOSTS
from app.services.oauth import pages

router = APIRouter(include_in_schema=False)


def checkout_page_url(origin: str, plan: str) -> str:
    return f"{origin}/account/upgrade?{urlencode({'plan': plan})}"


def _checkout_hosts(settings: Settings) -> tuple[str, ...]:
    hosts = STRIPE_HOSTS if settings.billing_provider == "stripe" else POLAR_HOSTS
    return tuple(f"https://{h}/" for h in hosts)


@router.get("/account/upgrade")
def upgrade_page(
    request: Request,
    plan: str = "",
    interval: str = "monthly",
    db: Session = Depends(db_session),
    settings: Settings = Depends(settings_dep),
):
    if plan not in SELLABLE or interval not in ("monthly", "yearly"):
        return pages.error("Choose a plan on the pricing page.", 404)
    p = plans.PLANS[plan]
    if not settings.billing_enabled:
        return pages.page(
            f"Upgrade to {p.label}",
            "<p>Paid plans are not open for sign-up yet. You keep the Free plan; write to us "
            "from the contact page to be told when they open.</p>",
        )
    found = signed_in(db, request)
    if found is None:
        return pages.sign_in(f"Sign in to upgrade to {p.label}.")
    account, session = found
    today = billing._now().date()
    launch = launch_eligible(
        settings, plan, interval, today, billing.first_subscription(db, account)
    )
    if interval == "yearly" and p.annual_price_usd_per_month:
        price = f"${p.annual_price_usd_per_month * 12:,} a year"
    elif launch:
        price = (
            f"${p.launch_price_usd_per_month} a month for your first {plans.LAUNCH_MONTHS} "
            f"months (launch price), then ${p.price_usd_per_month} a month"
        )
    else:
        price = f"${p.price_usd_per_month} a month"
    fields = (
        pages.hidden("plan", plan)
        + pages.hidden("interval", interval)
        + pages.hidden("csrf", csrf(settings, session.id, "upgrade"))
    )
    body = (
        f"<p>{escape(p.label)}: {escape(price)}, for <b>{escape(account.email)}</b>.</p>"
        "<p>You pay on the payment provider's page. Your keys and signed-in agents move to "
        f"{escape(p.label)} once the payment is confirmed.</p>"
        f'<form method="post" action="/account/upgrade">{fields}'
        '<button type="submit">Continue to payment</button></form>'
    )
    return pages.page(f"Upgrade to {p.label}", body, form_targets=_checkout_hosts(settings))


def _upgrade_answer(db: Session, request: Request, settings: Settings, params) -> Response:
    if not same_origin(request):
        return pages.error("This form must be sent from this site.", 403)
    found = signed_in(db, request)
    if found is None:
        return pages.sign_in("Your sign-in ended before you answered.", 401)
    account, session = found
    values = dict(params)
    if not csrf_ok(settings, session.id, "upgrade", values.get("csrf")):
        return pages.error("This form expired. Reload the page and try again.", 403)
    provider = get_provider(settings, getattr(request.app.state, "billing_http", None))
    if provider is None:
        return pages.error("Paid plans are not open for sign-up yet.", 503)
    origin = public_origin(request, settings)
    try:
        with billing.checkout_slot(account.id):
            url = billing.start_checkout(
                db,
                settings,
                provider,
                account,
                values.get("plan", ""),
                values.get("interval", "monthly"),
                origin + "/account/?checkout=success",
                origin + "/account/?checkout=cancelled",
            )
    except billing.CheckoutThrottled:
        db.rollback()
        return pages.error("Too many checkouts just now; try again in a minute.", 429)
    except billing.PaymentDue:
        db.rollback()
        return pages.error(
            "A subscription is past due: pay or cancel it from your account page first.", 409
        )
    except billing.CheckoutBusy:
        db.rollback()
        return pages.error("A checkout for another plan is still open; finish it first.", 409)
    except LookupError:
        db.rollback()
        return pages.error(
            "You already have a subscription; change it from your account page.", 409
        )
    except ValueError:
        db.rollback()
        return pages.error("That plan cannot be bought here.", 422)
    except ProviderError:
        db.rollback()
        return pages.error("The payment provider is not answering; try again in a minute.", 503)
    return RedirectResponse(url, status_code=303)


@router.post("/account/upgrade")
async def upgrade_answer(request: Request, settings: Settings = Depends(settings_dep)):
    params = await read_form(request)
    return await in_thread(_upgrade_answer, request, settings, params)
