#!/usr/bin/env python
"""The keyless market calendar, uncached (PM, 11 Dec: p95 under 300 ms per week). Builds every
7-day week the public route serves, from 7 days back to 30 ahead, each one uncached, against the
configured database. Prints the p50, p95 and max. With --out it writes each week's body, so two
runs (before and after a change) can be compared for identical output.

  python scripts/calendar_timing.py [--rounds 3] [--out bodies.json] [--target-ms 300]

Exit 1 when the p95 is at or over the target."""

from __future__ import annotations

import argparse
import json
import statistics
import sys
import time
from datetime import date, timedelta

from _bootstrap import bootstrap

from app.services import market_calendar as mc


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--rounds", type=int, default=3)
    ap.add_argument("--out")
    ap.add_argument("--target-ms", type=float, default=300.0)
    args = ap.parse_args()
    _, Session = bootstrap()
    db = Session()
    today = date.today()
    weeks = [today + timedelta(days=d) for d in range(-7, 31 - 6)]
    times, bodies = [], {}
    try:
        for _ in range(args.rounds):
            for start in weeks:
                end = start + timedelta(days=6)
                db.expire_all()
                t = time.perf_counter()
                body = mc.build(db, start, end, tuple(mc.KINDS), today)
                times.append((time.perf_counter() - t) * 1000)
                bodies[start.isoformat()] = body
    finally:
        db.close()
    times.sort()
    p95 = times[max(0, int(round(0.95 * len(times))) - 1)]
    out = {"weeks": len(weeks), "builds": len(times), "p50_ms": round(statistics.median(times)),
           "p95_ms": round(p95), "max_ms": round(times[-1]), "target_ms": args.target_ms,
           "items": sum(len(b["data"]) for b in bodies.values())}  # fmt: skip
    print(json.dumps(out))
    if args.out:
        with open(args.out, "w") as fh:
            json.dump(bodies, fh, sort_keys=True, default=str)
    return 0 if p95 < args.target_ms else 1


if __name__ == "__main__":
    sys.exit(main())
