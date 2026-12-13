"""Write the static copies of the plan table (launch plan G-01) from app/core/plans.py.

- site/plans.json: the public plans, for the pricing section without an API call
- the "offers" list in the home page's JSON-LD (search engines read prices from it)

`--check` exits non-zero when either is out of date; the tests call `out_of_date()`. The
/developers/ limits table reads /v1/public/plans live, so it needs nothing here.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.core.config import Settings, plan_limits  # noqa: E402
from app.core.plans import (  # noqa: E402
    LAUNCH_MONTHS,
    LAUNCH_SIGNUP_WINDOW_MONTHS,
    LAUNCH_STARTS,
    PLANS,
    PUBLIC_PLAN_NAMES,
    launch_signup_ends,
    public_view,
)

sys.path.insert(0, str(Path(__file__).resolve().parent))
from _generated import Writer, add_args  # noqa: E402  (scripts/ is on the path)

# the static copy states the shipped defaults, never this machine's environment
DEFAULTS = Settings.model_construct()
SITE = ROOT / "site"
PLANS_JSON = SITE / "plans.json"
HOME = SITE / "index.html"
_OFFERS = re.compile(r'("offers": \[)(.*?)(\n  \])', re.S)


def plans_json(chat_on: bool = False) -> str:
    rows = []
    for name in PUBLIC_PLAN_NAMES:
        # production's defaults: chat off, the default settings' limits
        view = public_view(PLANS[name], chat_on=chat_on, limits=plan_limits(name, DEFAULTS))
        view["keys"] = view.pop("max_keys")
        rows.append(view)
    # every top-level field of /v1/public/plans but generated_at (13 Dec: without launch_months the
    # home page printed "for your first undefined months"); a test compares the keys
    from app.schemas.public import PublicPlans
    from app.services.public import DISCLAIMER

    top = {"max_export_rows": Settings.model_fields["max_export_rows"].default,
           "pricing_status": PublicPlans.model_fields["pricing_status"].default,
           "launch_months": LAUNCH_MONTHS,
           "launch_signup_window_months": LAUNCH_SIGNUP_WINDOW_MONTHS,
           "launch_starts": LAUNCH_STARTS,
           "launch_signup_ends": (launch_signup_ends(date.fromisoformat(LAUNCH_STARTS)).isoformat()
                                  if LAUNCH_STARTS else None),
           "disclaimer": DISCLAIMER}  # fmt: skip
    return json.dumps({"data": rows, **top, "source": "app/core/plans.py"}, indent=2) + "\n"


def offers() -> str:
    out = []
    for name in PUBLIC_PLAN_NAMES:
        p = PLANS[name]
        if p.price_usd_per_month is None:
            continue  # priced per contract: no list price to state
        offer = {"@type": "Offer", "name": p.label, "price": str(p.price_usd_per_month),
                 "priceCurrency": "USD"}  # fmt: skip
        if p.price_usd_per_month:
            offer["billingIncrement"] = "P1M"
        out.append("    " + json.dumps(offer))
    return "\n" + ",\n".join(out)


def _home(text: str) -> str:
    return _OFFERS.sub(lambda m: m.group(1) + offers() + m.group(3), text, count=1)


def out_of_date() -> list[str]:
    stale = []
    if not PLANS_JSON.exists() or PLANS_JSON.read_text() != plans_json():
        stale.append(str(PLANS_JSON.relative_to(SITE.parent)))
    text = HOME.read_text()
    if _OFFERS.search(text) and _home(text) != text:
        stale.append(str(HOME.relative_to(SITE.parent)))
    return stale


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--check", action="store_true")
    ap.add_argument("--chat", choices=("off", "on"), default="off",
                    help="off (production's default) or on: chat-only lines shown")  # fmt: skip
    add_args(ap)
    args = ap.parse_args()
    if args.check:
        stale = out_of_date()
        for path in stale:
            print(f"out of date: {path}")
        return 1 if stale else 0
    files = {PLANS_JSON: plans_json(args.chat == "on"), HOME: _home(HOME.read_text())}
    Writer.from_args(ROOT, args).write_all(files)
    print("plans written")
    return 0


if __name__ == "__main__":
    sys.exit(main())
