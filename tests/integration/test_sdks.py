"""DX-5: the Python and TypeScript clients are generated from the OpenAPI document
(scripts/gen_sdks.py), cover every operation, and work against the app."""

from __future__ import annotations

import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
TS = ROOT / "clients" / "typescript"
sys.path.insert(0, str(ROOT / "clients" / "python" / "src"))
sys.path.insert(0, str(ROOT / "scripts"))


def test_the_clients_are_what_the_document_gives():
    import gen_sdks

    py, ts = gen_sdks.build()
    assert gen_sdks.PY_OUT.read_text() == py, "run scripts/gen_sdks.py"
    assert gen_sdks.TS_OUT.read_text() == ts, "run scripts/gen_sdks.py"


def test_every_operation_has_a_method_in_both_clients(client):
    import gen_sdks
    from provenance_client.generated import Operations

    doc = client.app.openapi()
    ids = [op["operationId"] for item in doc["paths"].values() for m, op in item.items()
           if m in gen_sdks.METHODS]  # fmt: skip
    stream = [i for i in ids if i == "events_stream_events"]  # the SSE feed: Client.stream()
    assert len(ids) > 100 and len(stream) == 1
    methods = {m for m in vars(Operations) if not m.startswith("_")}
    assert methods == {gen_sdks.py_ident(i) for i in ids} - set(stream)
    ts = gen_sdks.TS_OUT.read_text()
    for i in set(ids) - set(stream):
        assert f"  {gen_sdks.camel(i)}(" in ts, i
    import json
    import tomllib

    api = tomllib.loads((ROOT / "pyproject.toml").read_text())["project"]["version"]
    assert json.loads((TS / "package.json").read_text())["version"] == api
    assert f'export const VERSION = "{api}";' in ts


def test_the_python_client_calls_the_app(client, auth, ingested_aapl):
    from provenance_client import Client, ProvenanceError

    c = Client(api_key=auth["X-API-Key"], base_url="http://testserver", http=client,
               max_retries=0)  # fmt: skip
    found = c.companies_search(q="apple", view="compact", scope="us")
    assert found["data"][0]["cik"] == "0000320193"
    income = c.companies_statement("320193", "income", period="annual")
    assert income["cik"] == "0000320193"
    assert c.events_market_calendar(kinds=["late_notice", "split"])["kinds"] == [
        "late_notice", "split"]  # a list goes as a comma list  # fmt: skip
    ics = c.events_market_calendar_ics()
    assert isinstance(ics, str) and ics.startswith("BEGIN:VCALENDAR")
    assert "data" in c.public_market_calendar(from_=None, limit=5)  # from is from_ in Python
    made = c.watches_create_watchlist(body={"name": "sdk", "ciks": ["320193"]})
    assert c.watches_get_watchlist(made["id"])["name"] == "sdk"
    assert c.watches_delete_watchlist(made["id"]) is None  # 204
    with pytest.raises(ProvenanceError) as e:
        c.watches_get_watchlist(made["id"])
    assert e.value.status == 404 and e.value.code
    with pytest.raises(ProvenanceError) as e:
        c.companies_search(q="apple", view="compact", scope="mars")  # type: ignore[arg-type]
    assert e.value.status == 422


@pytest.mark.skipif(shutil.which("node") is None, reason="node not installed")
def test_the_typescript_client_loads_in_node():
    """Node strips the types (22.6+); a client that needs a TypeScript transform fails here."""
    script = (f'import("{TS / "src" / "index.ts"}").then((m) => {{ const c = new '
              'm.ProvenanceClient({apiKey: "k"}); console.log(typeof c.companiesProfile, '
              'm.VERSION); });')  # fmt: skip
    out = subprocess.run(["node", "--input-type=module", "-e", script], capture_output=True,
                         text=True, timeout=60)  # fmt: skip
    assert out.returncode == 0, out.stderr
    assert out.stdout.split() == ["function", "0.2.0"]
