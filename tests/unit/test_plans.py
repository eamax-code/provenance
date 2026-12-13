import pytest

from app.core.config import PLAN_LIMITS, Settings, plan_limits
from app.core.plans import PLANS, PUBLIC_PLAN_NAMES, public_view


def _settings():
    return Settings(
        sec_user_agent="x contact=a@b.test", api_key_pepper="p" * 20,
        webhook_signing_secret="w" * 20,
    )  # fmt: skip


def test_limits_come_from_the_one_plan_table():
    s = _settings()
    assert set(PLAN_LIMITS) == set(PLANS) == {
        "free", "analyst", "builder", "team", "enterprise", "internal", "pilot"
    }  # fmt: skip
    assert PUBLIC_PLAN_NAMES == ("free", "analyst", "builder", "team", "enterprise")
    assert plan_limits("pilot", s) == plan_limits("builder", s)  # legacy keys keep Builder
    expected = {  # launch plan section 4, approved 2026-11-22
        "free": (60, 10_000, 3, 100, 20, 2),
        "analyst": (120, 50_000, 25, 1000, 200, 2),
        "builder": (300, 500_000, 100, 1000, 500, 5),
        "team": (1000, 3_000_000, 1000, 1000, 2000, 20),
    }
    for name, want in expected.items():
        lim = plan_limits(name, s)
        got = tuple(lim[k] for k in ("rate_limit_per_minute", "monthly_request_quota",
                                     "max_watches", "max_export_rows",
                                     "chat_questions_per_day", "max_keys"))  # fmt: skip
        assert got == want, name
    # the owner's prices of 13 Dec 2026: list, launch (first 6 months), yearly per month
    prices = {n: (PLANS[n].price_usd_per_month, PLANS[n].launch_price_usd_per_month,
                  PLANS[n].annual_price_usd_per_month) for n in PUBLIC_PLAN_NAMES}  # fmt: skip
    assert prices == {"free": (0, None, 0), "analyst": (39, 23, 31), "builder": (159, 95, 127),
                      "team": (499, 299, 399), "enterprise": (None, None, None)}  # fmt: skip
    assert PLANS["enterprise"].price_display == "From $3,000"
    assert [n for n in PUBLIC_PLAN_NAMES if PLANS[n].featured] == ["builder"]
    assert [n for n in PUBLIC_PLAN_NAMES if PLANS[n].commercial_use] == [
        "builder", "team", "enterprise"
    ]  # fmt: skip
    assert not PLANS["free"].forecasts and PLANS["analyst"].forecasts
    assert plan_limits("unknown-plan", s) == plan_limits("free", s)


def test_billing_only_parts_never_reach_public_output():
    for name in PUBLIC_PLAN_NAMES:
        view = public_view(PLANS[name])
        assert "with_billing" not in view and "overage" not in str(view).lower()


def test_static_plan_copies_match_the_table():
    import sys
    from pathlib import Path

    sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts"))
    import sync_plans

    assert sync_plans.out_of_date() == [], "run: python scripts/sync_plans.py"
    # structured data states the list price only: search engines would show a launch price with
    # no dates or conditions (PM, 13 Dec), at least until launch_starts is set
    offers = sync_plans.offers()
    assert '"Builder", "price": "159"' in offers and '"price": "95"' not in offers
    assert all(f'"price": "{PLANS[n].launch_price_usd_per_month}"' not in offers
               for n in PUBLIC_PLAN_NAMES if PLANS[n].launch_price_usd_per_month)  # fmt: skip


def test_launch_and_yearly_figures_are_computed_and_never_overstated():
    # pricing of 13 Dec 2026: every percentage is the floor of the true value; the launch price
    # is below list; the yearly price a month is below the monthly list price
    from fractions import Fraction
    from math import floor

    from app.core.plans import LAUNCH_MONTHS, LAUNCH_SIGNUP_WINDOW_MONTHS, LAUNCH_STARTS

    assert (LAUNCH_MONTHS, LAUNCH_SIGNUP_WINDOW_MONTHS, LAUNCH_STARTS) == (6, 3, None)
    got = {}
    for name in PUBLIC_PLAN_NAMES:
        p, v = PLANS[name], public_view(PLANS[name])
        if not p.price_usd_per_month:  # Free and Enterprise: nothing to compute
            assert v["launch_discount_pct"] is None and v["yearly_saving_pct"] is None, name
            assert v["yearly_total_usd"] is None and v["yearly_saving_usd"] is None, name
            assert v["launch_saving_usd"] is None, name
            continue
        monthly, launch, yearly = (p.price_usd_per_month, p.launch_price_usd_per_month,
                                   p.annual_price_usd_per_month)  # fmt: skip
        assert launch < monthly and yearly < monthly, name
        assert v["launch_discount_pct"] == floor(Fraction(monthly - launch, monthly) * 100)
        assert v["launch_saving_usd"] == (monthly - launch) * LAUNCH_MONTHS
        assert v["yearly_total_usd"] == yearly * 12
        assert v["yearly_saving_usd"] == (monthly - yearly) * 12
        assert v["yearly_saving_pct"] == floor(Fraction(monthly - yearly, monthly) * 100)
        got[name] = (v["launch_discount_pct"], v["launch_saving_usd"], v["yearly_total_usd"],
                     v["yearly_saving_usd"], v["yearly_saving_pct"])  # fmt: skip
    assert got == {"analyst": (41, 96, 372, 96, 20), "builder": (40, 384, 1524, 384, 20),
                   "team": (40, 1200, 4788, 1200, 20)}  # fmt: skip


def test_the_founding_offer_is_gone_and_pilot_is_not_sold():
    import inspect

    from app.core import plans

    assert "founding" not in inspect.getsource(plans).lower()
    assert not hasattr(plans, "PILOT_UNTIL")
    assert "pilot" in PLANS and not PLANS["pilot"].public  # kept for keys granted by hand
    assert "pilot" not in PUBLIC_PLAN_NAMES


def test_chat_is_never_sold_while_chat_is_off():
    # PM, 13 Dec (launch blocker: the legal review counts chat promises as broken while chat is
    # off): chat-only feature lines and limits are left out of the public plans with chat off
    from app.core.plans import ChatOnly

    rendered = [public_view(PLANS[n], chat_on=True) for n in PUBLIC_PLAN_NAMES]
    chat_lines = {f for v in rendered for f, r in zip(v["features"], v["feature_requires"],
                                                      strict=True) if r == "chat"}  # fmt: skip
    assert {"Forecasts in chat", "200 chat questions a day"} <= chat_lines
    for name in PUBLIC_PLAN_NAMES:
        off, on = public_view(PLANS[name], chat_on=False), public_view(PLANS[name], chat_on=True)
        assert not any("chat" in f.lower() for f in off["features"]), name
        assert off["chat_questions_per_day"] is None and off["forecasts"] is None, name
        assert on["chat_questions_per_day"] == PLANS[name].chat_questions_per_day, name
        assert len(on["features"]) == len(PLANS[name].features), name  # every line, in order
        assert set(off) == set(on), name  # the same keys either way
        # ui's marker: one entry per feature line, "chat" on a chat-only line, else null
        assert len(on["feature_requires"]) == len(on["features"]), name
        assert [r == "chat" for r in on["feature_requires"]] == [
            isinstance(f, ChatOnly) for f in PLANS[name].features], name  # fmt: skip
        assert off["feature_requires"] == [None] * len(off["features"]), name
    assert public_view(PLANS["analyst"], chat_on=True)["features"][1] == "Forecasts in chat"


def test_every_number_in_a_feature_line_is_that_plans_own_limit():
    # PM, 13 Dec: feature lines state the plan's real limits, rendered from them so they cannot
    # drift; a number in a line that is not one of the plan's own values fails here
    import re

    s = _settings()
    for name in PUBLIC_PLAN_NAMES:
        for chat in (False, True):
            limits = plan_limits(name, s)
            v = public_view(PLANS[name], chat_on=chat, limits=limits)
            own = {x for x in {**v, **limits}.values() if isinstance(x, int) and x is not True}
            for line in v["features"]:
                for num in re.findall(r"\d[\d,]*", line):
                    assert int(num.replace(",", "")) in own, (name, line)
    analyst = public_view(PLANS["analyst"], chat_on=False, limits=plan_limits("analyst", s))
    assert analyst["features"] == [
        "Everything in Free", "50,000 requests a month", "120 requests a minute",
        "25 watches by webhook", "CSV export, 1,000 rows", "Email support",
    ]  # fmt: skip
    # a deployment that lowers Free's limits shows the lowered figure, never the table's
    low = Settings(sec_user_agent="x contact=a@b.test", api_key_pepper="p" * 20,
                   webhook_signing_secret="w" * 20, max_export_rows=50)  # fmt: skip
    free = public_view(PLANS["free"], limits=plan_limits("free", low))
    assert "CSV export, 50 rows" in free["features"]


@pytest.mark.parametrize("start,last", [
    ("2027-01-31", "2027-04-30"),  # day 30 of April: no overflow into May
    ("2027-02-15", "2027-05-14"),
    ("2027-01-01", "2027-03-31"),  # the 1st: the window ends the month before
    ("2027-11-30", "2028-02-29"),  # a leap February, clamped
    ("2026-11-30", "2027-02-28"),
    ("2027-03-31", "2027-06-30"),
    ("2027-10-10", "2028-01-09"),  # across the year
])  # fmt: skip
def test_the_launch_signup_window_ends_on_its_last_qualifying_day(start, last):
    # PM, 13 Dec: served, not computed in the page (setUTCMonth overflowed 31 Jan to 1 May)
    from datetime import date

    from app.core.plans import launch_signup_ends

    assert launch_signup_ends(date.fromisoformat(start)) == date.fromisoformat(last)
    assert launch_signup_ends(None) is None
