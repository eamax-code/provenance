"""AV-11 (DX-14): site/llms.txt lists every GET /v1 endpoint and the MCP tools, and
site/llms-full.txt every endpoint with its parameters, both generated from the routes
(scripts/gen_llms.py); a route added without regenerating fails here."""

from __future__ import annotations

import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def _generated() -> tuple[str, str]:
    sys.path.insert(0, str(ROOT / "scripts"))
    import gen_llms

    return gen_llms.build()


def test_the_files_are_what_the_routes_give():
    llms, full = _generated()
    assert (ROOT / "site" / "llms.txt").read_text() == llms, "run scripts/gen_llms.py"
    assert (ROOT / "site" / "llms-full.txt").read_text() == full, "run scripts/gen_llms.py"


def test_every_get_endpoint_is_listed_and_served(client):
    paths = [p for p, item in client.app.openapi()["paths"].items()
             if p.startswith("/v1/") and "get" in item]  # fmt: skip
    assert len(paths) > 60
    llms = client.get("/llms.txt").text
    full = client.get("/llms-full.txt")
    assert full.status_code == 200 and full.headers["content-type"].startswith("text/plain")
    for p in paths:
        assert f"- GET {p}  " in llms, p
        assert f"## GET {p}\n" in full.text, p


def test_ticket_codes_are_left_out_and_forms_kept():
    from app.services.llms_txt import _one_line

    assert _one_line("Reported earnings (AV-5)") == "Reported earnings"
    assert _one_line("Key statistics (AV-8; docs/contracts/x.md)") == (
        "Key statistics (docs/contracts/x.md)")  # fmt: skip
    assert _one_line("E-4: the segments") == "the segments"
    assert _one_line("Q-04 (docs/contracts/dividends.md): the columns") == (
        "(docs/contracts/dividends.md): the columns")  # fmt: skip
    assert _one_line("filed (S-1, F-1, or Form 10), e.g. 10-K,S-1") == (
        "filed (S-1, F-1, or Form 10), e.g. 10-K,S-1")  # fmt: skip
    _, full = _generated()
    assert not re.search(r"\b(?:AV|DX|NP|Q|P|E|D|N|H|L)-\d+[a-z]?\b|\bS-0\d", full)
