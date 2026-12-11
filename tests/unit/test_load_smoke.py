"""O-1 (PM, 11 Dec): load_smoke's companies are the server's showcase plus a seeded random sample
of companies with filings; the same seed draws the same companies, never a showcase one twice."""

from __future__ import annotations

import importlib.util
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parents[2]
_spec = importlib.util.spec_from_file_location("load_smoke", ROOT / "scripts" / "load_smoke.py")
load_smoke = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(load_smoke)

ALL = [f"{n:010d}" for n in range(1, 101)]  # 100 ingested companies, sorted by cik
SHOW = ["0000000003", "0000000050"]


def _client() -> httpx.Client:
    def handler(req: httpx.Request) -> httpx.Response:
        if req.url.path == "/v1/public/companies":
            return httpx.Response(200, json={"data": [{"cik": c} for c in SHOW]})
        assert req.url.params["ingested"] == "true" and req.url.params["sort"] == "cik"
        off = int(req.url.params.get("offset", 0))
        return httpx.Response(200, json={"data": [{"cik": ALL[off]}],
                                         "meta": {"total_matched": len(ALL)}})  # fmt: skip

    return httpx.Client(base_url="http://t", transport=httpx.MockTransport(handler))


def test_the_same_seed_draws_the_same_companies_without_the_showcase():
    show, a = load_smoke.pick_companies(_client(), 10, seed=7)
    _, b = load_smoke.pick_companies(_client(), 10, seed=7)
    _, c = load_smoke.pick_companies(_client(), 10, seed=8)
    assert show == ["3", "50"]
    assert a == b and a != c
    assert len(a) == len(set(a)) == 10 and not set(a) & set(show)


def test_a_sample_larger_than_the_population_stops_at_the_population():
    show, sample = load_smoke.pick_companies(_client(), 500, seed=1)
    assert sorted(sample, key=int) == [str(int(c)) for c in ALL if str(int(c)) not in show]
