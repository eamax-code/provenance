"""Entitlements: the provider's subscriptions decide the plan on an account's API keys.

The plan is never taken from a client. A checkout request only says which configured price the
account wants to buy; keys change when a signed webhook arrives and the subscription the
provider holds at that moment (read back from the provider, QA F-017: the event itself is only a
trigger, so events of the same second can arrive in any order) is active on a configured price.
Each event is recorded once (billing_webhook_events, unique per provider and event id) in the same
transaction as its effects, so a repeated or concurrent delivery changes nothing.

Keys follow the account's best entitled subscription: active or trialing, or past due / unpaid
within the grace period (BILLING_GRACE_DAYS from the first failed payment) of a subscription that
was paid before; else Free. Only self-serve plans move: a key is raised to the entitled plan when
below it, and lowered only from a plan one of the account's paid subscriptions gave (QA F-024: an
unfinished checkout, or a plan an operator set by hand, never moves a key down). Pilot,
enterprise and internal keys are never touched. A signed-in agent's key always holds the
account's plan (QA F-022).
"""

from __future__ import annotations

import logging
import threading
import uuid
from contextlib import contextmanager
from datetime import UTC, date, datetime, timedelta

from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core import plans
from app.core.config import Settings
from app.core.rate_limits import FixedWindowRateLimiter
from app.db.models import (
    Account,
    ApiKey,
    AuditEvent,
    BillingCheckout,
    BillingCustomer,
    BillingSubscription,
    BillingWebhookEvent,
)

from . import catalog
from .base import (
    ENTITLED_STATUSES,
    GRACE_STATUSES,
    CheckoutRequest,
    Provider,
    ProviderError,
    SubscriptionState,
    WebhookEvent,
)

logger = logging.getLogger("app.billing")

# the plans billing sells (a key on one of them that billing did not set was set by hand)
MANAGED_PLANS = ("free", *catalog.SELLABLE)


class DuplicateEvent(Exception):
    """This provider event was processed before."""


class CheckoutBusy(LookupError):
    """A checkout for another plan is open and the provider cannot close it early."""


def _now() -> datetime:
    return datetime.now(UTC)


def _rank(plan: str) -> int:
    return plans.PLAN_RANK.index(plan) if plan in plans.PLAN_RANK else 0


def _as_uuid(value) -> uuid.UUID | None:
    try:
        return uuid.UUID(str(value))
    except (TypeError, ValueError):
        return None


def subscriptions(db: Session, account: Account) -> list[BillingSubscription]:
    return list(
        db.scalars(
            select(BillingSubscription)
            .where(BillingSubscription.account_id == account.id)
            .order_by(BillingSubscription.created_at.desc())
        )
    )


def is_entitled(sub: BillingSubscription, now: datetime) -> bool:
    if sub.status in ENTITLED_STATUSES:
        return True
    return (
        sub.status in GRACE_STATUSES
        and sub.was_entitled
        and sub.grace_until is not None
        and sub.grace_until > now
    )


def current_subscription(
    db: Session, account: Account, now: datetime | None = None
) -> BillingSubscription | None:
    """The entitled subscription with the best plan, else the latest one."""
    now = now or _now()
    subs = subscriptions(db, account)
    live = [s for s in subs if is_entitled(s, now)]
    if live:
        return max(live, key=lambda s: _rank(s.plan))
    return subs[0] if subs else None


def entitled_plan(db: Session, account: Account, now: datetime | None = None) -> str:
    sub = current_subscription(db, account, now)
    return sub.plan if sub is not None and is_entitled(sub, now or _now()) else "free"


def first_subscription(db: Session, account: Account) -> bool:
    """No subscription of the account was ever paid: a checkout that never completed does not
    count (QA F-021: the launch offer is for anyone signing up in the window)."""
    return not any(s.was_entitled for s in subscriptions(db, account))


def _audit(db: Session, key: ApiKey, old: str, new: str, now: datetime) -> None:
    db.add(
        AuditEvent(
            actor="billing",
            action=f"api_key.plan:{old}->{new}",
            subject_type="api_key",
            subject_id=str(key.id),
            occurred_at=now,
        )
    )


def sync_account_keys(db: Session, account: Account, now: datetime | None = None) -> str:
    """Move the account's keys to its entitled plan (see the module notes); returns it."""
    from app.services.accounts import account_keys
    from app.services.oauth.tokens import account_plan, is_oauth_key

    now = now or _now()
    plan = entitled_plan(db, account, now)
    keys = [k for k in account_keys(db, account) if k.is_active]
    for key in keys:
        if is_oauth_key(key):
            continue
        # billing moves a key it set and still holds the plan it set (key.plan ==
        # key.billing_plan), or a Free one; a plan set by hand is never touched (QA F-024,
        # F-027). A billing-set key an operator moved since (pilot, enterprise, ...) is the
        # operator's from then on: its marker is cleared (QA F-035).
        if key.billing_plan is not None and key.plan != key.billing_plan:
            key.billing_plan = None
            continue
        ours = key.billing_plan is not None or key.plan == "free"
        target = plan if ours else key.plan
        if ours and key.plan != target:
            _audit(db, key, key.plan, target, now)
            key.plan = target
        if ours:
            key.billing_plan = None if target == "free" else target
    db.flush()
    agents = account_plan(db, account)  # after the keys above moved
    for key in keys:
        if is_oauth_key(key) and key.plan != agents:
            _audit(db, key, key.plan, agents, now)
            key.plan = agents
    db.flush()
    return plan


def new_key_plan(db: Session, account: Account) -> str:
    """The plan a key the account creates starts on."""
    return entitled_plan(db, account)


# ---- checkout and portal ----------------------------------------------------------------------


def customer_id(db: Session, account: Account, provider: str) -> str | None:
    row = db.scalar(
        select(BillingCustomer).where(
            BillingCustomer.account_id == account.id, BillingCustomer.provider == provider
        )
    )
    return row.provider_customer_id if row else None


def launch_plans(settings: Settings, db: Session, account: Account, today: date) -> list[str]:
    """The plans a new monthly checkout would get the launch price on, now (QA F-021: only
    plans whose coupon is configured)."""
    first = first_subscription(db, account)
    return [
        p for p in catalog.SELLABLE if catalog.launch_eligible(settings, p, "monthly", today, first)
    ]


class PaymentDue(LookupError):
    """A subscription of the account is past due or unpaid: pay or cancel it first (F-031)."""


class CheckoutThrottled(Exception):
    """Too many checkouts for this account, or at once on this server (QA F-029)."""


CHECKOUTS_AT_ONCE = 8  # provider calls for checkouts at once, per process
CHECKOUTS_PER_MINUTE = 10  # per account
_inflight: set[uuid.UUID] = set()
_inflight_lock = threading.Lock()
_slots = threading.BoundedSemaphore(CHECKOUTS_AT_ONCE)
checkout_limiter = FixedWindowRateLimiter(window_seconds=60, name="billing-checkout")


@contextmanager
def checkout_slot(account_id: uuid.UUID):
    """One checkout at a time per account, CHECKOUTS_PER_MINUTE a minute per account, and
    CHECKOUTS_AT_ONCE at once per process; over any of them, CheckoutThrottled at once."""
    if not checkout_limiter.check(f"checkout:{account_id}", CHECKOUTS_PER_MINUTE).allowed:
        raise CheckoutThrottled("too many checkouts for this account; try again in a minute")
    with _inflight_lock:
        if account_id in _inflight:
            raise CheckoutThrottled("a checkout for this account is being made")
        _inflight.add(account_id)
    try:
        if not _slots.acquire(blocking=False):
            raise CheckoutThrottled("checkout is busy; try again in a moment")
        try:
            yield
        finally:
            _slots.release()
    finally:
        with _inflight_lock:
            _inflight.discard(account_id)


def _open_checkout(db: Session, account: Account, provider: str, now: datetime):
    return db.scalar(
        select(BillingCheckout)
        .where(
            BillingCheckout.account_id == account.id,
            BillingCheckout.provider == provider,
            BillingCheckout.status == "open",
            BillingCheckout.expires_at > now,
        )
        .order_by(BillingCheckout.created_at.desc())
        .limit(1)
    )


def _mark(db: Session, checkout_id: uuid.UUID, status: str) -> None:
    db.execute(
        update(BillingCheckout).where(BillingCheckout.id == checkout_id).values(status=status)
    )
    db.commit()


def start_checkout(
    db: Session,
    settings: Settings,
    provider: Provider,
    account: Account,
    plan: str,
    interval: str,
    success_url: str,
    cancel_url: str,
    today: date | None = None,
) -> str:
    """The URL of the account's checkout for this plan. At most one checkout is open per account
    (QA F-023): the same plan and interval reuse the open one, after checking with the provider
    that it is still open (QA F-030); another plan closes it first. Every checkout of the account
    uses its one customer at the provider, so the portal sees all.

    The session is committed (its connection returned) before every provider call and each
    result is saved at once (QA F-029, F-030); the caller holds checkout_slot around this.
    Raises ValueError (not sold here, or no price configured), LookupError (already subscribed,
    PaymentDue, CheckoutBusy) and ProviderError."""
    price = catalog.price_id(settings, plan, interval)
    if price is None:
        raise ValueError(f"{plan} billed {interval} is not available")
    now = _now()
    subs = subscriptions(db, account)
    if any(is_entitled(s, now) for s in subs):
        raise LookupError("already subscribed")
    if any(s.status in GRACE_STATUSES for s in subs):
        raise PaymentDue("a subscription is past due")
    open_ = _open_checkout(db, account, provider.name, now)
    db.commit()  # no connection held while the provider answers
    if open_ is not None:
        status = provider.checkout_status(open_.session_id)
        if status == "complete":  # paid: the subscription's webhook is on its way
            _mark(db, open_.id, "done")
            raise LookupError("already subscribed")
        if status == "expired":
            _mark(db, open_.id, "expired")
        elif (open_.plan, open_.interval) == (plan, interval):
            return open_.url
        else:
            try:
                provider.expire_checkout(open_.session_id)
            except ProviderError:
                if provider.checkout_status(open_.session_id) != "expired":
                    raise CheckoutBusy("a checkout is open") from None
            _mark(db, open_.id, "expired")  # saved now, whatever happens next (QA F-030)
    customer = customer_id(db, account, provider.name)
    first = first_subscription(db, account)
    db.commit()
    if customer is None:
        customer = provider.create_customer(str(account.id), account.email)
        if customer:
            try:
                db.add(
                    BillingCustomer(
                        account_id=account.id, provider=provider.name, provider_customer_id=customer
                    )
                )
                db.commit()
            except IntegrityError:  # saved by a request in another process meanwhile
                db.rollback()
                customer = customer_id(db, account, provider.name) or customer
                db.commit()
    launch = catalog.launch_eligible(settings, plan, interval, today or now.date(), first)
    session = provider.create_checkout(
        CheckoutRequest(
            account_id=str(account.id),
            email=account.email,
            customer_id=customer,
            price_id=price,
            coupon_id=catalog.launch_coupon(settings, plan) if launch else None,
            launch_offer=launch,
            success_url=success_url,
            cancel_url=cancel_url,
        )
    )
    db.add(
        BillingCheckout(
            account_id=account.id,
            provider=provider.name,
            session_id=session.session_id,
            url=session.url,
            plan=plan,
            interval=interval,
            status="open",
            expires_at=session.expires_at,
        )
    )
    db.commit()
    return session.url


def billing_view(db: Session, settings: Settings, account: Account) -> dict:
    now = _now()
    sub = current_subscription(db, account, now)
    entitled = sub is not None and is_entitled(sub, now)
    offer = launch_plans(settings, db, account, now.date())
    return {
        "provider": settings.billing_provider,
        "plan": sub.plan if entitled else "free",
        "interval": sub.interval if entitled else None,
        "status": sub.status if sub is not None else "none",
        "renews_at": sub.current_period_end
        if entitled and sub.current_period_end and not sub.cancel_at_period_end
        else None,
        "current_period_end": sub.current_period_end if sub is not None else None,
        "cancel_at_period_end": bool(sub and sub.cancel_at_period_end),
        "grace_until": sub.grace_until if entitled and sub.status in GRACE_STATUSES else None,
        "launch_offer": bool(entitled and sub.launch_offer),
        "launch_offer_ends_at": sub.launch_offer_ends_at if entitled and sub.launch_offer else None,
        "launch_offer_available": bool(offer) and not entitled,
        "launch_offer_plans": offer if not entitled else [],
        "can_manage": customer_id(db, account, settings.billing_provider) is not None,
    }


# ---- webhooks ---------------------------------------------------------------------------------


def record_event(db: Session, provider: str, event: WebhookEvent, outcome: str) -> None:
    """Claim the event: a second claim (a redelivery, or the same event at the same moment in
    another worker) raises DuplicateEvent and the caller rolls back."""
    db.add(
        BillingWebhookEvent(
            provider=provider,
            event_id=event.event_id,
            event_type=event.event_type[:100],
            outcome=outcome,
        )
    )
    try:
        db.flush()
    except IntegrityError:
        raise DuplicateEvent(event.event_id) from None


def apply_event(db: Session, settings: Settings, provider: Provider, event: WebhookEvent) -> str:
    """Apply one verified event; returns the outcome recorded with it. The caller commits.
    ProviderError (the subscription could not be read back) propagates: nothing is recorded,
    and the provider delivers the event again later."""
    seen = db.scalar(
        select(BillingWebhookEvent.id).where(
            BillingWebhookEvent.provider == provider.name,
            BillingWebhookEvent.event_id == event.event_id,
        )
    )
    if seen is not None:  # a redelivery: nothing to do (record_event still guards the race)
        raise DuplicateEvent(event.event_id)
    account = None
    if event.kind == "checkout_completed":
        account = _account_for(db, provider.name, event.account_id, event.customer_id)
        if account is None:
            logger.warning("billing event %s: no account for the checkout", event.event_id)
        else:
            _remember_customer(db, provider.name, account, event.customer_id)
            if event.checkout_id:
                done = db.scalar(
                    select(BillingCheckout).where(
                        BillingCheckout.provider == provider.name,
                        BillingCheckout.session_id == event.checkout_id,
                    )
                )
                if done is not None:
                    done.status = "done"
    if event.kind == "ignored" or not event.subscription_id:
        outcome = "ignored" if account is None else "applied"
    elif event.kind == "checkout_completed" and account is None:
        outcome = "ignored"
    else:
        # every subscription, invoice and checkout event: apply what the provider holds now
        hint = event.subscription
        outcome = refresh_subscription(
            db,
            settings,
            provider,
            event.subscription_id,
            event,
            account,
            hint.account_id if hint else event.account_id,
        )
    record_event(db, provider.name, event, outcome)
    return outcome


def lock_subscription(db: Session, provider: str, subscription_id: str) -> None:
    """Take the subscription's row lock for the rest of the transaction (QA F-028): a no-op
    UPDATE, which is a row lock on PostgreSQL and the database's write lock on SQLite, so a second
    delivery for the same subscription waits here, then reads the provider after the first saved."""
    db.execute(
        update(BillingSubscription)
        .where(
            BillingSubscription.provider == provider,
            BillingSubscription.provider_subscription_id == subscription_id,
        )
        .values(updated_at=BillingSubscription.updated_at)
    )


def refresh_subscription(
    db: Session,
    settings: Settings,
    provider: Provider,
    subscription_id: str,
    event: WebhookEvent,
    account: Account | None = None,
    account_hint: str | None = None,
) -> str:
    """Lock the subscription, read it from the provider inside the lock, and apply that read
    unless a newer read was saved already. ProviderError propagates."""
    lock_subscription(db, provider.name, subscription_id)
    read_at = _now()  # before the read: a read that started later is newer
    state = provider.fetch_subscription(subscription_id)
    return _apply_state(db, settings, provider.name, event, state, read_at, account, account_hint)


def reconcile(db: Session, settings: Settings, provider: Provider) -> dict[str, int]:
    """Read every subscription that has not ended back from the provider and apply it (QA F-028:
    the daily job, so a lost or misordered delivery is corrected within a day). One commit per
    subscription; a provider failure is counted and the next one is tried."""
    ids = db.scalars(
        select(BillingSubscription.provider_subscription_id).where(
            BillingSubscription.provider == provider.name, BillingSubscription.status != "canceled"
        )
    ).all()
    db.commit()
    counts = {"checked": 0, "applied": 0, "failed": 0}
    for sid in ids:
        event = WebhookEvent(
            event_id="reconcile",
            event_type="reconcile",
            created=_now(),
            kind="subscription",
            subscription_id=sid,
        )
        counts["checked"] += 1
        try:
            if refresh_subscription(db, settings, provider, sid, event) == "applied":
                counts["applied"] += 1
            db.commit()
        except ProviderError:
            db.rollback()
            counts["failed"] += 1
    return counts


def _account_for(
    db: Session, provider: str, account_id: str | None, customer: str | None
) -> Account | None:
    if customer:
        row = db.scalar(
            select(BillingCustomer).where(
                BillingCustomer.provider == provider,
                BillingCustomer.provider_customer_id == customer,
            )
        )
        if row is not None:
            return db.get(Account, row.account_id)
    aid = _as_uuid(account_id)
    return db.get(Account, aid) if aid else None


def _remember_customer(db: Session, provider: str, account: Account, customer: str | None) -> None:
    """The account's first customer at the provider stays its customer (the portal's)."""
    if not customer or customer_id(db, account, provider) is not None:
        return
    taken = db.scalar(
        select(BillingCustomer).where(
            BillingCustomer.provider == provider, BillingCustomer.provider_customer_id == customer
        )
    )
    if taken is None:
        db.add(
            BillingCustomer(account_id=account.id, provider=provider, provider_customer_id=customer)
        )
        db.flush()


def launch_end(state: SubscriptionState) -> datetime | None:
    if not state.launch_offer:
        return None
    if state.launch_offer_ends_at:
        return state.launch_offer_ends_at
    if state.started_at:
        import calendar

        start = state.started_at
        m = start.month - 1 + plans.LAUNCH_MONTHS
        year, month = start.year + m // 12, m % 12 + 1
        day = min(start.day, calendar.monthrange(year, month)[1])
        return start.replace(year=year, month=month, day=day)
    return None


def _apply_state(
    db: Session,
    settings: Settings,
    provider: str,
    event: WebhookEvent,
    state: SubscriptionState,
    now: datetime,
    account: Account | None = None,
    account_hint: str | None = None,
) -> str:
    row = db.scalar(
        select(BillingSubscription)
        .where(
            BillingSubscription.provider == provider,
            BillingSubscription.provider_subscription_id == state.subscription_id,
        )
        .execution_options(populate_existing=True)
    )
    if row is not None and row.state_read_at is not None and now <= row.state_read_at:
        return "stale"  # QA F-028: a newer read of the provider was saved first
    mapped = catalog.plan_for_price(settings, state.price_id)
    if row is not None:
        account = db.get(Account, row.account_id)  # a subscription never moves between accounts
    elif account is None:
        account = _account_for(db, provider, state.account_id or account_hint, state.customer_id)
    if account is None:
        logger.warning("billing event %s: no account for the subscription", event.event_id)
        return "ignored"
    if row is None and mapped is None:
        # a price this deployment does not sell: never a plan (logged for the operator)
        logger.warning("billing event %s: unknown price on the subscription", event.event_id)
        return "ignored"
    _remember_customer(db, provider, account, state.customer_id)
    if row is None:
        row = BillingSubscription(
            account_id=account.id,
            provider=provider,
            provider_subscription_id=state.subscription_id,
            created_at=now,
        )
        db.add(row)
    row.provider_customer_id = state.customer_id or row.provider_customer_id
    if mapped is not None:
        row.plan, row.interval = mapped
    # (QA F-018) a price no longer configured keeps the stored plan; the status still applies
    row.status = state.status
    row.current_period_end = state.current_period_end
    row.cancel_at_period_end = state.cancel_at_period_end
    row.launch_offer = state.launch_offer
    row.launch_offer_ends_at = launch_end(state)
    if state.status in ENTITLED_STATUSES:
        row.was_entitled = True
        row.grace_until = None
    elif state.status in GRACE_STATUSES:
        row.grace_until = row.grace_until or now + timedelta(days=settings.billing_grace_days)
    else:
        row.grace_until = None
    row.last_event_at = max(filter(None, (row.last_event_at, event.created)))
    row.state_read_at = now
    row.updated_at = now
    db.flush()
    sync_account_keys(db, account, now)
    return "applied"


def expire_grace(db: Session, now: datetime | None = None) -> int:
    """Downgrade the accounts whose grace period ran out without a payment (the daily purge
    runs it); returns how many accounts were checked. The provider's own later events (unpaid,
    canceled) do the same when they come."""
    now = now or _now()
    rows = db.scalars(
        select(BillingSubscription).where(
            BillingSubscription.grace_until.is_not(None), BillingSubscription.grace_until <= now
        )
    ).all()
    seen = set()
    for row in rows:
        if row.account_id in seen:
            continue
        seen.add(row.account_id)
        account = db.get(Account, row.account_id)
        if account is not None:
            sync_account_keys(db, account, now)
    return len(seen)
