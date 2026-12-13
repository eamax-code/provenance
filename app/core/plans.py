"""Plans: the one source of truth for prices, limits and plan features (launch plan G-01).

The API's limits (`plan_limits`), `/v1/public/plans`, the pricing section, the JSON-LD offers on
the home page and the /developers/ limits table are all built from PLANS
(`scripts/sync_plans.py` writes the static parts; a test fails if they drift).

Enforced today: rate limit, monthly quota, export rows, watches, event streams, chat questions
a day, forecasts and keys per account. `commercial_use` is a label until the terms say more.
Overage and agent credits launch with billing (G-02) and stay out of public output until then.

Prices set by the owner on 13 Dec 2026: list prices, a launch price (40% off list, for each
customer's first LAUNCH_MONTHS months, for sign-ups in the LAUNCH_SIGNUP_WINDOW_MONTHS months
after LAUNCH_STARTS, which is set at go-live) and yearly billing (about 20% off list). The two
do not stack: the launch price is for monthly billing. Every percentage shown is computed here
and rounded down, so a saving is never overstated. Limits are unchanged.
"""

from __future__ import annotations

import calendar
from dataclasses import asdict, dataclass, field
from datetime import date, timedelta

LAUNCH_MONTHS = 6  # a launch customer pays the launch price for its first 6 months, then list
LAUNCH_SIGNUP_WINDOW_MONTHS = 3  # for sign-ups in the first 3 months after LAUNCH_STARTS
LAUNCH_STARTS: str | None = None  # the launch date (ISO), set at go-live; None until then


def launch_signup_ends(start: date | None,
                       months: int = LAUNCH_SIGNUP_WINDOW_MONTHS) -> date | None:  # fmt: skip
    """The last day a sign-up gets the launch price: the day before the same day of the month
    `months` later, clamped to that month's end (31 Jan -> 30 Apr, 15 Feb -> 14 May; a start on
    the 1st ends on the last day of the month before). None before the launch date is set.
    Served, so the page never computes a date (PM, 13 Dec: setUTCMonth overflowed 31 Jan)."""
    if start is None:
        return None
    m = start.month - 1 + months
    year, month = start.year + m // 12, m % 12 + 1
    if start.day == 1:
        return date(year, month, 1) - timedelta(days=1)
    return date(year, month, min(start.day - 1, calendar.monthrange(year, month)[1]))


class ChatOnly(str):
    """A feature line that is true only while chat is on: never shown while chat is off (PM 13 Dec;
    chat is off at launch, and a chat promise would be a broken one)."""


@dataclass(frozen=True)
class Plan:
    name: str
    label: str
    price_usd_per_month: int | None  # None: priced per contract
    annual_price_usd_per_month: int | None  # effective monthly price when billed yearly
    price_display: str
    audience: str
    use: str
    commercial_use: bool
    rate_limit_per_minute: int
    monthly_request_quota: int
    max_export_rows: int
    max_watches: int  # distinct companies (or type watches) watched
    max_active_watches: int  # watch rows across destinations
    max_event_streams: int  # concurrent SSE connections
    chat_questions_per_day: int
    forecasts: bool
    max_keys: int
    support: str
    type_watches: bool = False  # watches on event types across companies (T-01)
    # X-07 watchlists (PM, 2026-11-23): lists per key, companies and columns per list; the
    # pricing page does not list them until the copy is approved
    max_watchlists: int = 3
    max_watchlist_companies: int = 50
    max_watchlist_columns: int = 8
    featured: bool = False
    public: bool = True  # shown on the pricing page and /v1/public/plans
    features: tuple[str, ...] = ()
    with_billing: dict = field(default_factory=dict)  # hidden until billing (G-02)
    launch_price_usd_per_month: int | None = None  # monthly, the first LAUNCH_MONTHS months


PLANS: dict[str, Plan] = {
    "free": Plan(
        "free",
        "Free",
        0,
        0,
        "$0",
        "Trying it out",
        "Personal, non-commercial",
        False,
        rate_limit_per_minute=60,
        monthly_request_quota=10_000,
        max_export_rows=100,
        max_watches=3,
        max_active_watches=3,
        max_event_streams=1,
        chat_questions_per_day=20,
        forecasts=False,
        max_keys=2,
        support="Docs",
        features=(
            "All metrics with citations",
            "Point in time (as_of)",
            "MCP server",
            "{max_watches} watches by webhook",
            "CSV export, {max_export_rows:,} rows",
            "Attribution required",
        ),
    ),
    "analyst": Plan(
        "analyst",
        "Analyst",
        39,
        31,
        "$39",
        "Analysts, students and researchers",
        "Personal",
        False,
        rate_limit_per_minute=120,
        monthly_request_quota=50_000,
        max_export_rows=1000,
        max_watches=25,
        max_active_watches=50,
        max_event_streams=1,
        max_watchlists=25,
        chat_questions_per_day=200,
        forecasts=True,
        max_keys=2,
        support="Email",
        launch_price_usd_per_month=23,
        features=(
            "Everything in Free",
            ChatOnly("Forecasts in chat"),
            "{monthly_request_quota:,} requests a month",
            "{rate_limit_per_minute:,} requests a minute",
            "{max_watches} watches by webhook",
            "CSV export, {max_export_rows:,} rows",
            ChatOnly("{chat_questions_per_day:,} chat questions a day"),
            "{support} support",
        ),
    ),
    "builder": Plan(
        "builder",
        "Builder",
        159,
        127,
        "$159",
        "AI apps, fintech and dashboards",
        "Commercial display with attribution",
        True,
        rate_limit_per_minute=300,
        monthly_request_quota=500_000,
        max_export_rows=1000,
        max_watches=100,
        max_active_watches=200,
        max_event_streams=3,
        max_watchlists=25,
        chat_questions_per_day=500,
        forecasts=True,
        max_keys=5,
        support="Email within two business days",
        type_watches=True,
        featured=True,
        launch_price_usd_per_month=95,
        features=(
            "Commercial use in your product",
            "{max_watches} watches, webhooks and live stream",
            "Alerts on event types across companies",
            "{monthly_request_quota:,} requests a month",
            "{max_keys} keys",
        ),
        with_billing={"overage_usd_per_1000": 0.50},
    ),
    "team": Plan(
        "team",
        "Team",
        499,
        399,
        "$499",
        "Data teams and funds",
        "Commercial, internal and display",
        True,
        rate_limit_per_minute=1000,
        monthly_request_quota=3_000_000,
        max_export_rows=1000,
        max_watches=1000,
        max_active_watches=2000,
        max_event_streams=10,
        max_watchlists=25,
        chat_questions_per_day=2000,
        forecasts=True,
        max_keys=20,
        support="Priority, one business day",
        type_watches=True,
        launch_price_usd_per_month=299,
        features=(
            "Everything in Builder",
            "{max_watches:,} watches, {max_event_streams} live streams",
            "{monthly_request_quota:,} requests a month",
            "{max_keys} keys",
            "Graph export",
        ),
        with_billing={"overage_usd_per_1000": 0.30},
    ),
    "enterprise": Plan(
        "enterprise",
        "Enterprise",
        None,
        None,
        "From $3,000",
        "Resellers and platforms",
        "Redistribution and resale by contract",
        True,
        rate_limit_per_minute=3000,
        monthly_request_quota=50_000_000,
        max_export_rows=1000,
        max_watches=5000,
        max_active_watches=10_000,
        max_event_streams=50,
        max_watchlists=25,
        chat_questions_per_day=5000,
        forecasts=True,
        max_keys=100,
        support="SLA",
        type_watches=True,
        features=(
            "Custom limits and terms",
            "Bulk snapshots after legal review",
            "SSO",
            "Annual contract",
        ),
    ),
    # Not sold: operator keys, and "pilot" keys (below), granted by hand with Builder limits.
    "internal": Plan(
        "internal",
        "Internal",
        None,
        None,
        "-",
        "Operators",
        "Internal",
        True,
        rate_limit_per_minute=1000,
        monthly_request_quota=10_000_000,
        max_export_rows=1000,
        max_watches=5000,
        max_active_watches=10_000,
        max_event_streams=50,
        max_watchlists=25,
        chat_questions_per_day=5000,
        forecasts=True,
        max_keys=100,
        support="-",
        type_watches=True,
        public=False,
    ),
}
PLANS["pilot"] = Plan(**{**asdict(PLANS["builder"]), "name": "pilot", "label": "Pilot",
                         "public": False, "featured": False})  # fmt: skip

PUBLIC_PLAN_NAMES = tuple(n for n, p in PLANS.items() if p.public)
# Plans a visitor can ask for on the key request form (Enterprise is a conversation).
REQUESTABLE_PLANS = ("free", "analyst", "builder", "team", "enterprise")
# Ordering for "the best plan among an account's keys".
PLAN_RANK = ("free", "analyst", "builder", "pilot", "team", "enterprise", "internal")
LIMIT_FIELDS = (
    "rate_limit_per_minute", "monthly_request_quota", "max_export_rows", "max_watches",
    "max_active_watches", "max_event_streams", "chat_questions_per_day", "max_keys",
)  # fmt: skip


def limits_of(name: str) -> dict[str, int]:
    plan = PLANS.get(name, PLANS["free"])
    return {f: getattr(plan, f) for f in LIMIT_FIELDS}


def _pct_down(part: int, whole: int) -> int:
    """part / whole as a whole percentage, rounded down (a saving is never overstated)."""
    return part * 100 // whole


def public_view(plan: Plan, chat_on: bool = False, limits: dict | None = None) -> dict:
    """What a visitor may see: everything except the billing-only parts, with the launch and
    yearly figures computed from the prices (null where the plan has no such price). With chat
    off, chat-only feature lines are left out and the chat limits are null; feature_requires
    marks each line ("chat" or null), one entry per feature. A feature line may name the plan's
    fields ("{monthly_request_quota:,} requests a month"): it is filled from `limits` (the
    deployment's, plan_limits) over the plan's own, so a stated limit never drifts."""
    d = asdict(plan)
    for hidden in ("with_billing", "public"):
        d.pop(hidden)
    shown = [f for f in plan.features if chat_on or not isinstance(f, ChatOnly)]
    values = {**asdict(plan), **(limits or {})}
    d["features"] = [str(f).format(**values) for f in shown]
    d["feature_requires"] = ["chat" if isinstance(f, ChatOnly) else None for f in shown]
    if not chat_on:
        d["chat_questions_per_day"] = None
        d["forecasts"] = None
    monthly, launch, yearly = (plan.price_usd_per_month, plan.launch_price_usd_per_month,
                               plan.annual_price_usd_per_month)  # fmt: skip
    paid = bool(monthly)
    d["launch_discount_pct"] = _pct_down(monthly - launch, monthly) if paid and launch else None
    d["launch_saving_usd"] = (monthly - launch) * LAUNCH_MONTHS if paid and launch else None
    d["yearly_total_usd"] = yearly * 12 if paid and yearly else None
    d["yearly_saving_usd"] = (monthly - yearly) * 12 if paid and yearly else None
    d["yearly_saving_pct"] = _pct_down(monthly - yearly, monthly) if paid and yearly else None
    return d
