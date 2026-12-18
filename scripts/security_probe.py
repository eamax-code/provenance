#!/usr/bin/env python
"""SEC-01 rerun, black box (P6, PM 11 Dec): security headers, CORS, the forwarded-address
spoof, /poc/ spellings, /readyz, admin lockout, the MCP batch cap, private webhook
destinations, a forged Host, the keyless calendar feed, error bodies and the demo chat, against
a running stack on the production config (staging, or the server before and after DNS).

  python scripts/security_probe.py --base https://<domain> --key-file PATH --out probe.json

The key comes from --key-file (mode 600) or PROVENANCE_PROBE_KEY, never the command line, and is
never printed. Run it on a freshly started app: the per-address limits must start empty, and it
uses up this address's admin attempts for the hour.
"""

from __future__ import annotations

import argparse
import http.client
import json
import os
import random
import sys
from urllib.parse import urlsplit

import httpx

FORGED_HOST = "attacker.invalid"
# the server's built-in /v1/stats limit per address a minute (app/api/routes_stats.py; a test ties
# them): H-1 sends 10 more than this (P6b, 18 Dec: a default of 30 reported a false FAIL)
DEFAULT_STATS_LIMIT = 120


def check(results: list, name: str, ok: bool, seen) -> None:
    results.append({"check": name, "pass": bool(ok), "seen": seen})
    print(f"{'PASS' if ok else 'FAIL'}  {name}: {seen}", flush=True)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--base", default="http://127.0.0.1:8791")
    ap.add_argument("--key-file", default="")
    ap.add_argument("--out", required=True)
    ap.add_argument("--stats-limit", type=int, default=DEFAULT_STATS_LIMIT)
    args = ap.parse_args()
    if args.key_file:
        with open(args.key_file, encoding="utf-8") as fh:
            key = fh.read().strip()
    else:
        key = os.environ.get("PROVENANCE_PROBE_KEY", "")
    if not key:
        sys.exit("a key is needed: --key-file PATH or PROVENANCE_PROBE_KEY")
    c = httpx.Client(base_url=args.base, timeout=30, follow_redirects=False)
    r: list = []

    # Item 1: security headers, on a page and on the API
    want = ("content-security-policy", "x-content-type-options", "referrer-policy",
            "strict-transport-security")  # fmt: skip
    for path in ("/", "/v1/stats"):
        h = c.get(path).headers
        got = {k: h.get(k) for k in want}
        check(r, f"headers on {path}", all(got.values()) and got["x-content-type-options"]
              == "nosniff", {k: (v[:60] if v else None) for k, v in got.items()})  # fmt: skip

    # Item 2: CORS is same-origin only
    h = c.get("/v1/stats", headers={"Origin": "https://evil.example"}).headers
    check(r, "no CORS grant to another origin", "access-control-allow-origin" not in h,
          h.get("access-control-allow-origin"))  # fmt: skip

    # H-1: a client-chosen X-Forwarded-For never buys a fresh per-address bucket
    codes = []
    for _ in range(args.stats_limit + 10):
        spoof = ".".join(str(random.randint(1, 254)) for _ in range(4))
        codes.append(c.get("/v1/stats", headers={"X-Forwarded-For": spoof}).status_code)
    check(r, f"H-1 spoofed X-Forwarded-For still limited ({args.stats_limit + 10} calls)",
          429 in codes, {str(s): codes.count(s) for s in sorted(set(codes))})  # fmt: skip

    # L-1: /poc/ refused under every spelling. Each path is sent exactly as written, through
    # http.client: httpx reads "//poc/" as a host named poc and drops "/./" before sending
    def raw(path: str) -> int:
        u = urlsplit(args.base)
        conn = (http.client.HTTPSConnection if u.scheme == "https" else
                http.client.HTTPConnection)(u.hostname, u.port, timeout=30)  # fmt: skip
        try:
            conn.request("GET", path, headers={"Host": u.netloc})
            return conn.getresponse().status
        finally:
            conn.close()

    spellings = ("/poc/", "//poc/", "/%2Fpoc/", "/%2fpoc/", "/./poc/", "/POC/", "//poc/themes/")
    seen = {p: raw(p) for p in spellings}
    check(r, "L-1 /poc/ under any spelling", all(s == 404 for s in seen.values()), seen)

    # L-5: public /readyz says ready or not, nothing else
    rz = c.get("/readyz")
    body = rz.json() if rz.headers.get("content-type", "").startswith("application/json") else {}
    check(r, "L-5 public /readyz is status only", set(body) == {"status"},
          {"code": rz.status_code, "keys": sorted(body)})  # fmt: skip

    # L-4: wrong admin tokens from one address are cut off after 10 an hour
    codes = []
    for i in range(12):
        bad = "x" * 40 + str(i)
        codes.append(c.post("/v1/developer/api-keys", headers={"X-Admin-Token": bad},
                            json={"owner_email": "probe@example.org"}).status_code)  # fmt: skip
    check(r, "L-4 admin failures rate limited", codes[-1] == 429 and 200 not in codes,
          codes)  # fmt: skip

    # L-2: an MCP batch holds at most 20 calls
    def batch(n: int) -> httpx.Response:
        msgs = [{"jsonrpc": "2.0", "id": i, "method": "tools/list"} for i in range(n)]
        return c.post("/mcp", json=msgs, headers={"X-API-Key": key})

    b20, b21 = batch(20), batch(21)
    n20 = len(b20.json()) if isinstance(b20.json(), list) else None
    e21 = b21.json()
    msg21 = (e21.get("error") or {}).get("message") if isinstance(e21, dict) else None
    check(r, "L-2 MCP batch cap 20", n20 == 20 and msg21 is not None and "20" in msg21,
          {"batch20_replies": n20, "batch21": msg21})  # fmt: skip

    # L-3 and M-1: loopback and site-local webhook destinations are refused at create
    seen = {}
    for dest in (
        "http://2130706433/",
        "http://0x7f.0.0.1/",
        "http://127.1/",
        "http://[fec0::1]/",
        "http://169.254.169.254/latest/",
        "http://localhost/",
    ):
        w = c.post(
            "/v1/watches",
            headers={"X-API-Key": key},
            json={"cik": "320193", "destination_type": "webhook", "destination": dest},
        )
        seen[dest] = w.status_code
        if w.status_code in (200, 201):  # never expected; remove it so nothing is delivered
            wid = w.json().get("id")
            if wid:
                c.delete(f"/v1/watches/{wid}", headers={"X-API-Key": key})
    check(r, "L-3/M-1 private webhook destinations refused at create",
          all(s in (400, 422) for s in seen.values()), seen)  # fmt: skip

    # H-2 (forged Host): no page or error echoes a host the client chose
    seen = {}
    for path in (
        "/",
        "/companies/320193",
        "/no-such-page/",
        "/v1/companies/9999999999",
        "/sitemap.xml",
        "/robots.txt",
    ):
        resp = c.get(path, headers={"Host": FORGED_HOST, "X-Forwarded-Host": FORGED_HOST,
                                    "X-API-Key": key})  # fmt: skip
        seen[path] = {"code": resp.status_code, "echoed": FORGED_HOST in resp.text
                      or FORGED_HOST in resp.headers.get("location", "")}  # fmt: skip
    check(r, "forged Host never reaches a link", not any(v["echoed"] for v in seen.values()),
          seen)  # fmt: skip

    # keyless feed: an API key in the URL is refused
    q = c.get("/v1/calendar/market.ics", params={"api_key": "not-a-real-key"})
    check(r, "API key in the .ics URL refused", q.status_code == 422, q.status_code)

    # errors carry the envelope, never a traceback
    seen = {}
    for path in (
        "/v1/companies/abc",
        "/v1/companies/320193/facts?metric=%00",
        "/v1/graph/neighborhood?node=company:x&depth=9",
    ):
        e = c.get(path, headers={"X-API-Key": key})
        seen[path] = {"code": e.status_code, "traceback": "Traceback" in e.text
                      or 'File "' in e.text}  # fmt: skip
    check(
        r,
        "errors without tracebacks",
        all(v["code"] < 500 and not v["traceback"] for v in seen.values()),
        seen,
    )

    # M-2: the demo key gets no forecasts (chat routes: 404 once CHAT_ENABLED lands, off)
    d = c.post("/v1/chat", headers={"X-API-Key": "demo"},
               json={"message": "Forecast Apple's revenue for the next three years",
                     "cik": "320193"})  # fmt: skip
    dj = d.json() if d.headers.get("content-type", "").startswith("application/json") else {}
    forecast = bool(dj.get("forecast") if isinstance(dj, dict) else None)
    check(r, "M-2 demo chat gets no forecast (or chat is off)",
          d.status_code == 404 or not forecast, {"code": d.status_code,
                                                 "forecast": forecast})  # fmt: skip

    out = {"base": args.base, "checks": r, "passed": sum(x["pass"] for x in r), "total": len(r)}
    with open(args.out, "w", encoding="utf-8") as fh:
        json.dump(out, fh, indent=1)
    print(f"{out['passed']}/{out['total']} passed")
    return 0 if out["passed"] == out["total"] else 1


if __name__ == "__main__":
    sys.exit(main())
