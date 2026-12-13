"""DX-4 phase 4: write app/schemas/examples/*.json, the OpenAPI example of each documented 200,
from real responses of this deployment's data (never written by hand).

Each response is shortened (app/schemas/examples.shorten), validated against its route's model,
and only then written; a route with no real public data here, or whose data is a user's own
(watchlists, chat sessions), gets no example. No request leaves for sec.gov while it runs.

    .venv/bin/python scripts/gen_openapi_examples.py --key-file PATH [--only /v1/route/{x}]
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "scripts"))
os.environ["ON_DEMAND_INGESTION_ENABLED"] = "false"

import httpx  # noqa: E402

_send, _asend = httpx.Client.send, httpx.AsyncClient.send


def _offline(request):
    if request.url.host.endswith("sec.gov"):
        raise httpx.ConnectError("generating examples is offline: no SEC requests",
                                 request=request)  # fmt: skip


def _s(self, request, **kw):
    _offline(request)
    return _send(self, request, **kw)


async def _a(self, request, **kw):
    _offline(request)
    return await _asend(self, request, **kw)


httpx.Client.send, httpx.AsyncClient.send = _s, _a

PRIVATE = ("/v1/watchlists", "/v1/chat/")  # a user's own data: never an example
AAPL = "0000320193"


def requests_for(db) -> dict[str, tuple[str, dict]]:
    """Route template -> (URL, params) with real data behind it."""
    from sqlalchemy import text

    def first(sql):
        return db.execute(text(sql)).scalar()

    activist = first("select b.subject_cik from beneficial_owners b join companies c on "
                     "c.cik = b.subject_cik where b.form_type like 'SCHEDULE 13D%' "
                     "group by b.subject_cik order by count(*) desc limit 1")  # fmt: skip
    letters = first("select cik from comment_letters group by cik order by count(*) desc limit 1")
    raises = first("select f.cik from form_d_filings f join companies c on c.cik = f.cik "
                   "limit 1")  # fmt: skip
    plans = first("select cik from filings where form_type = '144' group by cik "
                  "order by count(*) desc limit 1")  # fmt: skip
    ftd = first("select cik from fails_to_deliver group by cik order by count(*) desc limit 1")
    fund = first("select cik from nport_holdings group by cik order by count(*) desc limit 1")
    manager = first("select filer_cik from filings_13f group by filer_cik "
                    "order by count(*) desc limit 1")  # fmt: skip
    acc = first("select accession_number from filing_sections where item = '10k:1A' and "
                "filed_text is not null order by accession_number desc limit 1")  # fmt: skip
    c = "/v1/companies/{x}"
    out = {
        "/v1/companies/{cik}/earnings": (f"{c}/earnings".format(x=AAPL), {}),
        "/v1/companies/{cik}/shares": (
            f"{c}/shares".format(x="0001045810"),
            {"from": "2023-01-01"},
        ),
        "/v1/companies/{cik}/splits": (f"{c}/splits".format(x="0001045810"), {}),
        "/v1/companies/{cik}/form25": (f"{c}/form25".format(x=AAPL), {"limit": 3}),
        "/v1/companies/{cik}/news": (f"{c}/news".format(x="0001045810"), {"limit": 2}),
        "/v1/news": ("/v1/news", {"symbols": "MSFT,AMZN", "limit": 2}),
        "/v1/graph/neighborhood": (
            "/v1/graph/neighborhood",
            {"node": f"company:{AAPL}", "limit": 6},
        ),
        "/v1/graph/path": (
            "/v1/graph/path",
            {"from": f"company:{AAPL}", "to": "company:0000789019", "max_hops": 2},
        ),
        "/v1/graph/nodes": ("/v1/graph/nodes", {"q": "tim cook", "limit": 3}),
        "/v1/public/graph/neighborhood": (
            "/v1/public/graph/neighborhood",
            {"node": f"company:{AAPL}", "limit": 6},
        ),
        "/v1/companies/{cik}/overview": (f"{c}/overview".format(x=AAPL), {}),
        "/v1/companies/{cik}/dividends": (f"{c}/dividends".format(x=AAPL), {}),
        "/v1/companies/{cik}/segments": (f"{c}/segments".format(x=AAPL), {}),
        "/v1/companies/{cik}/valuation-inputs": (f"{c}/valuation-inputs".format(x=AAPL), {}),
        "/v1/companies/{cik}/executive-pay": (f"{c}/executive-pay".format(x=AAPL), {}),
        "/v1/companies/{cik}/corporate-tree": (f"{c}/corporate-tree".format(x=AAPL), {}),
        "/v1/companies/{cik}/calendar": (f"{c}/calendar".format(x=AAPL), {}),
        "/v1/calendar": ("/v1/calendar", {"ciks": f"{AAPL},0000789019"}),
        "/v1/companies/{cik}/changes": (f"{c}/changes".format(x=AAPL), {}),
        "/v1/companies/{cik}/insider-plans": (f"{c}/insider-plans".format(x=plans or AAPL), {}),
        "/v1/companies/{cik}/comment-letters": (
            f"{c}/comment-letters".format(x=letters or AAPL),
            {},
        ),
        "/v1/companies/{cik}/fails-to-deliver": (f"{c}/fails-to-deliver".format(x=ftd or AAPL), {}),
        "/v1/companies/{cik}/fund-holders": (f"{c}/fund-holders".format(x=fund or AAPL), {}),
        "/v1/activists": ("/v1/activists", {}),
        "/v1/private-raises": ("/v1/private-raises", {}),
        "/v1/insider-transactions": ("/v1/insider-transactions", {}),
        "/v1/managers": ("/v1/managers", {"q": "capital"}),
        "/v1/managers/activity": ("/v1/managers/activity", {}),
        "/v1/managers/activity/{issuer_cik}": (
            "/v1/managers/activity/0000789019",
            {"class_label": "Common stock", "limit": 5},
        ),
        "/v1/public/companies/search": ("/v1/public/companies/search", {"q": "apple"}),
        "/v1/public/companies/{cik}/overview": (f"/v1/public/companies/{AAPL}/overview", {}),
        "/v1/public/coverage": ("/v1/public/coverage", {}),
        "/v1/public/events": ("/v1/public/events", {}),
        "/v1/public/insider-activity": ("/v1/public/insider-activity", {}),
        "/v1/public/ipos": ("/v1/public/ipos", {}),
        "/v1/public/ipos/pipeline": ("/v1/public/ipos/pipeline", {}),
        "/v1/public/listings/events": ("/v1/public/listings/events", {}),
        "/v1/stats": ("/v1/stats", {}),
        "/v1/event-types": ("/v1/event-types", {}),
        "/v1/calendar/market": ("/v1/calendar/market", {"limit": 50}),
        "/v1/public/calendar/market": ("/v1/public/calendar/market", {"limit": 50}),
        "/v1/nonprofits/search": ("/v1/nonprofits/search", {"q": "red cross", "country": "US"}),
        "/v1/nonprofits/{ein}": ("/v1/nonprofits/530196605", {}),
        "/v1/charities/ca/{bn}": ("/v1/charities/ca/891577645RR0001", {}),
        "/v1/charities/ca/{bn}/financials": (
            "/v1/charities/ca/891577645RR0001/financials",
            {"years": "2024"},
        ),
        "/v1/charities/ca/{bn}/status": ("/v1/charities/ca/891577645RR0001/status", {}),
        "/v1/nonprofit-revocations": ("/v1/nonprofit-revocations", {}),
        "/v1/companies/search": (
            "/v1/companies/search",
            {"q": "tesco", "view": "compact", "scope": "all"},
        ),
    }
    if activist:
        out["/v1/companies/{cik}/activists"] = (f"{c}/activists".format(x=activist), {})
    if raises:
        out["/v1/companies/{cik}/private-raises"] = (f"{c}/private-raises".format(x=raises), {})
    if manager:
        out["/v1/managers/{cik}"] = (f"/v1/managers/{manager}", {})
    if acc:
        out["/v1/filings/{accession}/sections"] = (f"/v1/filings/{acc}/sections", {})
        out["/v1/filings/{accession}/sections/{item}"] = (f"/v1/filings/{acc}/sections/1A", {})
        out["/v1/filings/{accession}/changes"] = (f"/v1/filings/{acc}/changes", {})
    return out


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--key-file", required=True, help="a file holding a local API key")
    ap.add_argument("--only", action="append", help="regenerate only this route template")
    sys.path.insert(0, str(ROOT / "scripts"))
    from _generated import Writer, add_args  # the guard: no write over uncommitted work

    add_args(ap)
    args = ap.parse_args()
    writer = Writer.from_args(ROOT, args)
    from _bootstrap import bootstrap
    from fastapi.testclient import TestClient
    from pydantic import TypeAdapter

    from app.api.csv_format import route_for
    from app.main import app
    from app.schemas.examples import DIR, shorten

    _settings, S = bootstrap()
    db = S()
    key = {"X-API-Key": Path(args.key_file).read_text().strip()}
    client = TestClient(app)
    documented = {}
    for path, item in app.openapi()["paths"].items():
        if "get" in item and path.startswith("/v1/") and not path.startswith(PRIVATE):
            probe = path.replace("{", "").replace("}", "")
            route = route_for(app, probe)
            model = ((getattr(route, "responses", None) or {}).get(200) or {}).get("model")
            if route is not None and route.path == path and model is not None:
                documented[path] = model
    wrote, missing = 0, []
    plan = requests_for(db)
    ipos = client.get("/v1/public/ipos").json().get("data") or []
    ipo = next((x.get("cik") for x in ipos if isinstance(x, dict) and x.get("cik")), None)
    if ipo:
        plan["/v1/public/ipos/{cik}"] = (f"/v1/public/ipos/{ipo}", {})
    for path, model in sorted(documented.items()):
        if args.only and path not in args.only:
            continue
        if path not in plan:
            missing.append((path, "no request planned"))
            continue
        url, params = plan[path]
        r = client.get(url, params=params, headers=key)
        if r.status_code != 200:
            missing.append((path, f"HTTP {r.status_code}"))
            continue
        example = shorten(r.json())
        TypeAdapter(model).validate_python(example)  # a real response, still valid shortened
        name = path.strip("/").replace("/", "__").replace("{", "").replace("}", "")
        writer.write_all({DIR / f"{name}.json": json.dumps(
            {"path": path, "example": example}, indent=1, ensure_ascii=False) + "\n"})  # fmt: skip
        wrote += 1
    print(f"wrote {wrote} examples")
    for path, why in missing:
        print(f"  no example: {path} ({why})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
