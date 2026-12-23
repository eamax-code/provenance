"""Which provider price is which plan, and who gets the launch offer. Every price and rule comes
from app/core/plans.py; the provider ids come from the environment (BILLING_PRICE_*,
BILLING_LAUNCH_COUPON_*). A price id that is not configured here never grants a plan."""

from __future__ import annotations

from datetime import date

from app.core import plans
from app.core.config import Settings

from .base import INTERVALS

# Plans sold by checkout: public, with a monthly list price. Enterprise is priced by contract.
SELLABLE = tuple(n for n, p in plans.PLANS.items() if p.public and p.price_usd_per_month)


def intervals_of(plan: str) -> tuple[str, ...]:
    p = plans.PLANS[plan]
    return tuple(i for i in INTERVALS if i == "monthly" or p.annual_price_usd_per_month)


def price_id(settings: Settings, plan: str, interval: str) -> str | None:
    if plan not in SELLABLE or interval not in intervals_of(plan):
        return None
    return getattr(settings, f"billing_price_{plan}_{interval}", "") or None


def plan_for_price(settings: Settings, price: str | None) -> tuple[str, str] | None:
    """(plan, interval) for a configured price id; None for anything else."""
    if not price:
        return None
    for plan in SELLABLE:
        for interval in intervals_of(plan):
            if price_id(settings, plan, interval) == price:
                return plan, interval
    return None


def launch_coupon(settings: Settings, plan: str) -> str | None:
    if plan not in SELLABLE or not plans.PLANS[plan].launch_price_usd_per_month:
        return None
    return getattr(settings, f"billing_launch_coupon_{plan}", "") or None


def launch_coupon_ids(settings: Settings) -> set[str]:
    return {c for p in SELLABLE if (c := launch_coupon(settings, p))}


def launch_window(starts: str | None = None) -> tuple[date, date] | None:
    """The sign-up window of the launch offer, from plans.LAUNCH_STARTS; None until it is set."""
    starts = plans.LAUNCH_STARTS if starts is None else starts
    if not starts:
        return None
    start = date.fromisoformat(starts)
    return start, plans.launch_signup_ends(start)


def launch_eligible(
    settings: Settings, plan: str, interval: str, today: date, first_subscription: bool
) -> bool:
    """The launch offer: monthly billing only (no stacking with yearly), a first subscription,
    signed up inside the window, and a coupon configured for the plan."""
    window = launch_window()
    return (
        interval == "monthly"
        and first_subscription
        and window is not None
        and window[0] <= today <= window[1]
        and launch_coupon(settings, plan) is not None
    )


def check_stripe_catalog(settings: Settings, fetch) -> list[str]:
    """Each configured Stripe price and launch coupon against plans.py; `fetch(kind, id)` reads
    one ("prices" or "coupons"). Returns the mismatches, naming ids and plans only."""
    problems = []
    for plan in SELLABLE:
        want = expected_amounts(plan)
        for interval in intervals_of(plan):
            pid = price_id(settings, plan, interval)
            if not pid:
                problems.append(f"{plan} {interval}: no BILLING_PRICE_{plan}_{interval} set")
                continue
            p = fetch("prices", pid)
            recurring = p.get("recurring") or {}
            unit = {"monthly": "month", "yearly": "year"}[interval]
            if p.get("unit_amount") != want[interval] or p.get("currency") != "usd":
                problems.append(
                    f"{plan} {interval} ({pid}): {p.get('unit_amount')} "
                    f"{p.get('currency')}, plans.py says {want[interval]} usd"
                )
            if recurring.get("interval") != unit or recurring.get("interval_count", 1) != 1:
                problems.append(f"{plan} {interval} ({pid}): not billed every {unit}")
            if not p.get("active", False):
                problems.append(f"{plan} {interval} ({pid}): the price is archived")
        cid = launch_coupon(settings, plan)
        if "launch_amount_off" in want and not cid:
            # QA F-021: plans.py promises a launch price; without its coupon list is charged
            problems.append(f"{plan}: no BILLING_LAUNCH_COUPON_{plan.upper()} set")
        if "launch_amount_off" in want and cid:
            c = fetch("coupons", cid)
            if c.get("amount_off") != want["launch_amount_off"] or c.get("currency") != "usd":
                problems.append(
                    f"{plan} launch coupon ({cid}): {c.get('amount_off')} off, "
                    f"plans.py says {want['launch_amount_off']} usd"
                )
            if (
                c.get("duration") != "repeating"
                or c.get("duration_in_months") != plans.LAUNCH_MONTHS
            ):
                problems.append(
                    f"{plan} launch coupon ({cid}): must repeat for {plans.LAUNCH_MONTHS} months"
                )
            if not c.get("valid", False):
                problems.append(f"{plan} launch coupon ({cid}): not valid")
    return problems


def expected_amounts(plan: str) -> dict[str, int]:
    """What the provider's catalog must hold for a plan, in cents, from plans.py: the monthly and
    yearly prices and the launch coupon's amount off (list minus launch price)."""
    p = plans.PLANS[plan]
    out = {"monthly": p.price_usd_per_month * 100}
    if p.annual_price_usd_per_month:
        out["yearly"] = p.annual_price_usd_per_month * 12 * 100
    if p.launch_price_usd_per_month:
        out["launch_amount_off"] = (p.price_usd_per_month - p.launch_price_usd_per_month) * 100
    return out
