#!/usr/bin/env python
"""NP-5: run the nonprofit search golden set (scripts/data/nonprofit_search_golden.json) against
the database: top-1 and top-3 hits, misses named, and latency (each query 3 times, warm).

  python scripts/eval_nonprofit_search_golden.py
"""

from __future__ import annotations

import json
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


def main() -> int:
    from app.core.config import Settings
    from app.db.session import configure_engine, session_factory
    from app.services import nonprofits_api as A
    from app.services.nonprofit_search import fold

    configure_engine(Settings().database_url)
    db = session_factory()()
    golden = json.loads((ROOT / "scripts" / "data" / "nonprofit_search_golden.json").read_text())

    def good(e, hit):
        if "expect_id" in e:
            return hit["np_key"] == e["expect_id"]
        if "expect_any" in e:
            return hit["np_key"] in e["expect_any"]
        names = [fold(hit["name"])]
        if "expect_name" in e:
            want = fold(e["expect_name"])
            return any(n == want or n == "the " + want or "the " + n == want for n in names)
        return fold(e["expect_contains"]) in names[0]

    top1 = top3 = scored = 0
    times, misses, excluded = [], [], []
    for e in golden["queries"]:
        for _ in range(3):
            t = time.perf_counter()
            body = A.search(db, e["q"], None, None, None, None, 20, 0)
            times.append((time.perf_counter() - t) * 1000)
        hits = body["data"][:3]
        r1 = bool(hits) and good(e, hits[0])
        r3 = any(good(e, h) for h in hits)
        line = (e["q"], [(h["np_key"], h["name"][:40]) for h in hits])
        if "excluded" in e:
            excluded.append((*line, r3, e["excluded"]))
            continue
        scored += 1
        top1 += r1
        top3 += r3
        if not r1:
            misses.append((*line, "top-3" if r3 else "MISS"))
    times.sort()
    p50, p95 = times[len(times) // 2], times[int(len(times) * 0.95) - 1]
    print(f"scored {scored}: top-1 {top1} ({100 * top1 / scored:.1f}%), top-3 {top3} "
          f"({100 * top3 / scored:.1f}%); p50 {p50:.0f} ms, p95 {p95:.0f} ms")  # fmt: skip
    for m in misses:
        print("not first:", m)
    for x in excluded:
        print("excluded (data gap), found in top-3:" if x[2] else "excluded (data gap):", x)
    return 0


if __name__ == "__main__":
    sys.exit(main())
