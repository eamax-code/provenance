#!/usr/bin/env python
"""R-2 load smoke: a fixed request rate against a running API, with latency per endpoint.

  python scripts/load_smoke.py --base http://127.0.0.1:8771 --key-file PATH --rps 50 --seconds 300

The key comes from --key-file (a file holding only the key, mode 600) or PROVENANCE_LOAD_KEY,
never from the command line, where any process listing would show it.

Requests are spread over the endpoints below in turn (facts, screen, search, MCP, the public
overview, the keyed company overview, ownership, stats and coverage), at an open-loop rate:
a slow response never slows the rate. Per-company endpoints cycle through the server's showcase
and --random companies with filings drawn by --seed (default: from the clock); the seed and the
companies are printed with the results, so a run can be repeated.
Prints p50/p95/p99, errors and the targets (p95: facts < 500 ms, screen < 2 s, stats and
coverage < 100 ms, the overview < 300 ms) as JSON.
"""

from __future__ import annotations

import argparse
import json
import os
import statistics
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import date, timedelta

import httpx

# the companies every per-company endpoint cycles through; main() replaces both with the server's
# showcase plus a seeded random sample of companies with filings ingested (O-1, PM 11 Dec: a
# hand-picked six missed a cost that only some companies have). These are the fallbacks.
CIKS: tuple[str, ...] = ("320193", "789019", "19617", "1326160", "726728", "1067983")
SHOWCASE: tuple[str, ...] = ("320193", "789019", "19617", "1067983")  # the public overview's
TARGET_P95_MS = {
    "facts": 500,
    "screen": 2000,
    "stats": 100,
    "coverage": 100,
    "search names": 500,
    "search all": 500,
    "executive pay": 500,
    "insider plans": 500,
    "changes": 500,
    "calendar": 500,
    "calendar ciks": 500,
    "corporate tree": 500,
    "comment letters": 500,
    "filing search": 500,
    "insider screen": 500,
    "managers": 500,
    "insider screen cold": 500,
    "timeline": 500,
    "activists": 500,
    "activists all": 500,
    "fails to deliver": 500,
    "sections": 500,
    "dividends": 500,
    "screen inactive": 500,
    # P6 (PM, 11 Dec): the uncached keyless week was brought under 300 ms (p6_calendar.md)
    "market calendar": 300,
    "market calendar public": 300,
    "market ics": 300,
    # O-1 (PM, 11 Dec): the company page's main call, keyed and public (warm p95 < 300 ms)
    "overview": 300,
    "keyed overview": 300,
    # O-2 (PM, 11 Dec): the company page's fund holders and the Explorer's Ownership tab
    "fund holders": 300,
}
# the palette's names (ui's check, 2026-11-24) and the read set of 10-K changes
TERMS = (
    "Google",
    "Disney",
    "Coca-Cola",
    "Meta",
    "Lucid",
    "Honeywell",
    "Ford",
    "Target",
    "apple",
    "Pepsi",
)
READ = ("320193", "789019", "19617", "1067983", "1326801", "12927")


# Q-01: 15 query shapes (words, phrases, a quoted word, or-groups, exclusions, filters), each in
# both sorts: 30 shapes
FILING_QUERIES = (
    "tariffs", "%22going%20concern%22", "%22material%20weakness%22",
    "%22supply%20chain%22%20disruption", "%22artificial%20intelligence%22%20-crypto",
    "layoffs%20or%20restructuring", "%22reverse%20stock%20split%22", "revenue",
    "%22interest%20rate%22%20-inflation", "cybersecurity&section=annual_report",
    "%22going%20concern%22&form=S-1,F-1", "tariffs&filed_from=2026-01-01&filed_to=2026-06-30",
    "%22will%20be%20available%22", "guidance%20or%20outlook&section=earnings_release",
    "%22risk%20factors%22&cik=320193",
)  # fmt: skip
# Q-03: the default screen and filtered shapes (dates fixed, so every run reads the same data)
INSIDER_SCREENS = (
    "since=2026-10-25&until=2026-11-24",
    "type=buy&since=2026-08-26&until=2026-11-24&min_value=1000000&sort=value",
    "type=sell&since=2026-10-25&until=2026-11-24&title=chief%20executive,chief%20financial,ceo,cfo",
    "type=buy&cluster=true&since=2026-08-26&until=2026-11-24",
    "type=sell&since=2025-11-23&until=2026-11-24&plan_10b5_1=false&min_value=5000000&sort=value",
    "role=director&since=2026-10-25&until=2026-11-24&sort=filed",
    "cik=320193&since=2025-11-23&until=2026-11-24",
)  # fmt: skip
# Q-02: manager search, a small and a 5,500-position portfolio (both sorts) and the activity list
MANAGER_SHAPES = (
    "/v1/managers?q=berkshire",
    "/v1/managers/1067983",
    "/v1/managers/2012383?sort=value",
    "/v1/managers/2012383?sort=change",
    "/v1/managers/activity?direction=bought",
    "/v1/managers/activity?direction=sold",
)  # fmt: skip
# Q-09: both items of three read 10-Ks (latest filings of Microsoft, Berkshire, JPMorgan)
SECTIONS = ("0001193125-26-323660/sections/1A", "0001193125-26-323660/sections/7",
            "0001628280-26-008131/sections/1A", "0001628280-26-008131/sections/7",
            "0001193125-26-083899/sections/1A", "0001193125-26-083899/sections")  # fmt: skip
ACTIVISTS = ("since=2026-08-26&until=2026-11-24", "kind=all&since=2026-05-28&until=2026-11-24",
             "min_percent=10&since=2025-11-24&until=2026-11-24")  # fmt: skip
SHOWCASE_PAGES = ("overview", "statements/income", "timeline", "insiders", "holders", "ownership")


def demo_request_for(i: int, ciks: tuple[str, ...]) -> tuple[str, str, str, dict | None]:
    """The keyless burst: every showcase page for every showcase company, in turn."""
    page = SHOWCASE_PAGES[i % len(SHOWCASE_PAGES)]
    cik = ciks[(i // len(SHOWCASE_PAGES)) % len(ciks)]
    return f"demo {page.split('/')[0]}", "GET", f"/v1/companies/{cik}/{page}", None


def keyless_week(i: int, today: date | None = None) -> str:
    """One of the 31 seven-day ranges of the keyless window (7 days back to 30 ahead)."""
    start = (today or date.today()) - timedelta(days=7) + timedelta(days=i % 31)
    return f"from={start}&to={start + timedelta(days=6)}"


def requests_for(
    i: int, only: list[str] | None = None, watchlist: str | None = None
) -> tuple[str, str, str, dict | None]:
    """(name, method, path, json body) for the i-th request, over `only` endpoints if given.

    Each endpoint is called on every company in turn: the company advances once per round of
    the endpoints, so an endpoint count sharing a factor with len(CIKS) cannot pin an endpoint to
    a few companies (P6: 9 endpoints over 6 companies read only 2 companies each)."""
    n = len(_plan(0, CIKS[0], only, watchlist))
    plan = _plan(i, CIKS[(i // n) % len(CIKS)], only, watchlist)
    return plan[i % len(plan)]


def _plan(i: int, cik: str, only, watchlist) -> list[tuple[str, str, str, dict | None]]:
    plan = [
        ("facts", "GET", f"/v1/companies/{cik}/facts?metric=revenue&period=annual&limit=20", None),
        ("screen", "GET", "/v1/facts/screen?metric=revenue&year=2025&limit=50", None),
        ("search", "GET", "/v1/companies/search?q=apple&limit=10", None),
        ("mcp", "POST", "/mcp", {"jsonrpc": "2.0", "id": i, "method": "tools/call",
                                 "params": {"name": "get_figures",
                                            "arguments": {"cik": cik, "metric": "net_income"}}}),
        ("overview", "GET", f"/v1/public/companies/"
                            f"{cik if cik in SHOWCASE else SHOWCASE[i % len(SHOWCASE)]}/overview",
         None),
        ("company", "GET", f"/v1/companies/{cik}", None),
        ("ownership", "GET", f"/v1/companies/{cik}/ownership", None),
        ("stats", "GET", "/v1/stats", None),
        ("coverage", "GET", "/v1/public/coverage", None),
        ("timeline", "GET", f"/v1/companies/{cik}/timeline?limit=50", None),
        ("statements", "GET", f"/v1/companies/{cik}/statements/income?period=annual", None),
        ("keyed overview", "GET", f"/v1/companies/{cik}/overview", None),
        ("fund holders", "GET", f"/v1/companies/{cik}/fund-holders?sort=value&limit=10", None),
        ("search names", "GET", f"/v1/companies/search?q={TERMS[i % len(TERMS)]}&limit=8", None),
        ("search all", "GET", f"/v1/search?q={TERMS[i % len(TERMS)]}", None),
        ("executive pay", "GET", f"/v1/companies/{cik}/executive-pay", None),
        ("insider plans", "GET", f"/v1/companies/{cik}/insider-plans", None),
        ("changes", "GET", f"/v1/companies/{READ[i % len(READ)]}/changes", None),
        ("calendar", "GET", f"/v1/companies/{cik}/calendar", None),
        ("calendar ciks", "GET", "/v1/calendar?ciks=320193,789019,19617,1067983,1326801", None),
        ("corporate tree", "GET", f"/v1/companies/{cik}/corporate-tree", None),
        ("comment letters", "GET", f"/v1/companies/{cik}/comment-letters", None),
        ("managers", "GET", MANAGER_SHAPES[i % 6], None),
        ("insider screen", "GET", f"/v1/insider-transactions?{INSIDER_SCREENS[i % 7]}", None),
        ("filing search", "GET", f"/v1/search/filings?q={FILING_QUERIES[i % 15]}"
                                 f"&sort={('date', 'relevance')[i // 15 % 2]}", None),
        ("activists", "GET", f"/v1/companies/{cik}/activists", None),
        ("activists all", "GET", f"/v1/activists?{ACTIVISTS[i % 3]}", None),
        ("fails to deliver", "GET", f"/v1/companies/{cik}/fails-to-deliver", None),
        ("sections", "GET", f"/v1/filings/{SECTIONS[i % 6]}", None),
        ("dividends", "GET", f"/v1/companies/{cik}/dividends?period="
                             f"{('annual', 'quarterly')[i // 6 % 2]}", None),
        ("screen inactive", "GET", "/v1/facts/screen?metric=revenue&year=2025&limit=50"
                                   "&include_inactive=true", None),
        # P6 (PM, 11 Dec): filings, the graph at both depths and the market calendar, keyed and
        # keyless (the public page and the .ics feed share the 10-minute body cache)
        ("filings", "GET", f"/v1/companies/{cik}/filings?limit=20", None),
        ("graph depth 1", "GET", f"/v1/graph/neighborhood?node=company:{int(cik):010d}&depth=1",
         None),
        ("graph depth 2", "GET", f"/v1/graph/neighborhood?node=company:{int(cik):010d}&depth=2",
         None),
        ("market calendar", "GET", f"/v1/calendar/market?{keyless_week(i)}", None),
        ("market calendar public", "GET", f"/v1/public/calendar/market?{keyless_week(i)}", None),
        ("market ics", "GET", f"/v1/calendar/market.ics?{keyless_week(i)}", None),
    ]  # fmt: skip
    if watchlist:
        plan.append(("watchlist rows", "GET", f"/v1/watchlists/{watchlist}/rows", None))
    if only and "insider screen cold" in only:
        # Q-03e: the same screens, each request a new cache key (limit and offset vary; the
        # whole screen is built before paging), so every one is a cache miss: the cold cost
        plan.append(("insider screen cold", "GET", f"/v1/insider-transactions?"
                     f"{INSIDER_SCREENS[i % 7]}&limit={1 + i % 100}&offset={(i // 100) % 3}",
                     None))  # fmt: skip
    if only:
        plan = [p for p in plan if p[0] in only]
    return plan


def pick_companies(client: httpx.Client, n: int, seed: int) -> tuple[list[str], list[str]]:
    """(showcase, sample): the server's public showcase, and `n` companies with filings ingested
    drawn by random.Random(seed) from GET /v1/companies?ingested=true&sort=cik (one offset each,
    without repeats, showcase excluded)."""
    import random

    show = [str(int(c["cik"])) for c in client.get("/v1/public/companies").json()["data"]]
    first = client.get("/v1/companies", params={"ingested": "true", "sort": "cik", "limit": 1})
    first.raise_for_status()
    total = first.json()["meta"]["total_matched"]
    rng, sample, seen = random.Random(seed), [], set()
    while len(sample) < min(n, max(0, total - len(show))) and len(seen) < total:
        off = rng.randrange(total)
        if off in seen:
            continue
        seen.add(off)
        r = client.get("/v1/companies", params={"ingested": "true", "sort": "cik", "limit": 1,
                                                "offset": off})  # fmt: skip
        cik = str(int(r.json()["data"][0]["cik"]))
        if cik not in show:
            sample.append(cik)
    return show, sample


def pct(values: list[float], q: float) -> float | None:
    if not values:
        return None
    values = sorted(values)
    return round(values[min(len(values) - 1, int(q * len(values)))], 1)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--base", default="http://127.0.0.1:8771")
    ap.add_argument("--key-file", default="",
                    help="a file holding the API key (not the demo key: it is capped); "
                    "or set PROVENANCE_LOAD_KEY")  # fmt: skip
    ap.add_argument("--rps", type=float, default=50)
    ap.add_argument("--seconds", type=float, default=300)
    ap.add_argument("--workers", type=int, default=64)
    ap.add_argument("--endpoints", default="", help="comma-separated names (default: all)")
    ap.add_argument("--watchlist", default=None, help="a watchlist id of --key, for its /rows")
    ap.add_argument(
        "--random",
        type=int,
        default=20,
        help="companies with filings drawn at random, besides the showcase",
    )
    ap.add_argument(
        "--seed",
        type=int,
        default=None,
        help="the draw's seed (default: from the clock; printed in the output)",
    )
    ap.add_argument(
        "--demo",
        default="",
        help="keyless burst: comma-separated showcase CIKs, "
        "read with the demo key (repeat views are served from the server's cache)",
    )
    args = ap.parse_args()
    if args.key_file:
        with open(args.key_file, encoding="utf-8") as fh:
            key = fh.read().strip()
    else:
        key = os.environ.get("PROVENANCE_LOAD_KEY", "")
    demo_ciks = tuple(c for c in args.demo.split(",") if c)
    only = [e for e in args.endpoints.split(",") if e] or None
    results: dict[str, list[float]] = {}
    errors: dict[str, dict[str, int]] = {}
    lock = threading.Lock()
    client = httpx.Client(base_url=args.base, timeout=30,
                          headers={"X-API-Key": "demo" if demo_ciks else key},
                          limits=httpx.Limits(max_connections=args.workers))  # fmt: skip

    global CIKS, SHOWCASE
    seed = args.seed if args.seed is not None else int(time.time())
    if not demo_ciks:
        show, sample = pick_companies(client, args.random, seed)
        if show:
            SHOWCASE = tuple(show)
        # interleaved, then the rest
        mixed = [c for pair in zip(show, sample, strict=False) for c in pair]
        mixed += show[len(sample) :] + sample[len(show) :]
        CIKS = tuple(mixed) or CIKS

    def one(i: int) -> None:
        name, method, path, body = (
            demo_request_for(i, demo_ciks) if demo_ciks else requests_for(i, only, args.watchlist)
        )
        start = time.perf_counter()
        try:
            r = client.request(method, path, json=body)
            status = str(r.status_code)
        except httpx.HTTPError as exc:
            status = type(exc).__name__
        ms = (time.perf_counter() - start) * 1000
        with lock:
            results.setdefault(name, []).append(ms)
            if not status.startswith("2"):
                errors.setdefault(name, {})[status] = errors.setdefault(name, {}).get(status, 0) + 1

    total = int(args.rps * args.seconds)
    t0 = time.perf_counter()
    with ThreadPoolExecutor(max_workers=args.workers) as pool:
        for i in range(total):
            due = t0 + i / args.rps
            delay = due - time.perf_counter()
            if delay > 0:
                time.sleep(delay)
            pool.submit(one, i)
    elapsed = time.perf_counter() - t0
    out = {"requests": total, "seconds": round(elapsed, 1),
           "achieved_rps": round(total / elapsed, 1), "seed": None if demo_ciks else seed,
           "companies": {"showcase": list(SHOWCASE), "all": list(CIKS)},
           "endpoints": {}}  # fmt: skip
    for name, ms in sorted(results.items()):
        p95 = pct(ms, 0.95)
        target = TARGET_P95_MS.get(name)
        out["endpoints"][name] = {
            "n": len(ms), "p50": pct(ms, 0.5), "p95": p95, "p99": pct(ms, 0.99),
            "mean": round(statistics.fmean(ms), 1), "errors": errors.get(name, {}),
            "target_p95": target, "pass": None if target is None else bool(p95 and p95 < target),
        }  # fmt: skip
    print(json.dumps(out, indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
