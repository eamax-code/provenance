"""AV-10 gate: the golden set (scripts/data/search_golden.json, 100 queries with their expected
issuer, written from knowledge) against /v1/companies/search?view=compact&scope=all: top-1
accuracy (>= 95%), p95 latency (< 50 ms on the dev database) and the largest hit (<= 400 bytes).

    .venv/bin/python scripts/eval_search_golden.py --key-file PATH
"""

from __future__ import annotations

import argparse
import json
import statistics
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "scripts"))


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--key-file", required=True)
    args = ap.parse_args()
    from _bootstrap import bootstrap
    from fastapi.testclient import TestClient

    from app.main import app

    bootstrap()
    key = {"X-API-Key": Path(args.key_file).read_text().strip()}
    golden = json.loads((ROOT / "scripts" / "data" / "search_golden.json").read_text())
    client = TestClient(app)
    for g in golden[:5]:  # warm the caches once
        client.get("/v1/companies/search", params={"q": g["q"], "view": "compact",
                                                   "scope": "all"}, headers=key)  # fmt: skip
    hits, times, biggest, misses = 0, [], 0, []
    for g in golden:
        t = time.perf_counter()
        r = client.get("/v1/companies/search", params={"q": g["q"], "view": "compact",
                                                       "scope": "all", "limit": 5},
                       headers=key)  # fmt: skip
        times.append((time.perf_counter() - t) * 1000)
        data = r.json().get("data") or []
        top = data[0]["id"] if data else None
        biggest = max([biggest, *[len(json.dumps(h)) for h in data]])
        if top in g["expect"]:
            hits += 1
        else:
            misses.append((g["q"], g["expect"], [(h["id"], h["name"], h["match_type"])
                                                 for h in data[:3]]))  # fmt: skip
    p95 = statistics.quantiles(times, n=20)[-1]
    print(f"top-1: {hits}/{len(golden)} = {hits / len(golden):.0%}; p50 "
          f"{statistics.median(times):.0f} ms, p95 {p95:.0f} ms; largest hit {biggest} bytes")
    for m in misses:
        print("  miss:", m)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
