"""AV-4: every error code the API can return has its entry: a row in docs/contracts/errors.md and
an anchor on the site's /docs/errors/ page, so a new code cannot ship without one (doc_url
points there)."""

from __future__ import annotations

import ast
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
_CALLS = {"APIError", "_envelope", "_json", "_error"}


def _codes() -> set[str]:
    from app.core.errors import _STATUS_CODES

    found = set(_STATUS_CODES.values())
    for f in (ROOT / "app").rglob("*.py"):
        for n in ast.walk(ast.parse(f.read_text("utf-8"))):
            if (
                isinstance(n, ast.Call)
                and getattr(n.func, "id", getattr(n.func, "attr", None)) in _CALLS
            ):
                for a in n.args:
                    if isinstance(a, ast.Constant) and isinstance(a.value, str) and re.fullmatch(
                            r"[a-z]+(_[a-z]+)+|[a-z]+", a.value) and a.value != "json":  # fmt: skip
                        found.add(a.value)
                        break
            # the identifier middleware returns its codes in tuples
            if isinstance(n, ast.Tuple) and len(n.elts) >= 3 and all(
                    isinstance(e, ast.Constant) for e in n.elts[:2]):  # fmt: skip
                status, code = n.elts[0].value, n.elts[1].value
                if isinstance(status, int) and 400 <= status < 600 and isinstance(code, str):
                    found.add(code)
    return found


def test_every_error_code_has_its_documentation():
    codes = _codes()
    assert {"invalid_parameter", "unknown_parameter", "ambiguous_company", "csv_not_available",
            "model_busy", "company_not_found"} <= codes  # fmt: skip
    contract = (ROOT / "docs" / "contracts" / "errors.md").read_text("utf-8")
    page = (ROOT / "site" / "docs" / "errors" / "index.html").read_text("utf-8")
    missing_contract = sorted(c for c in codes if f"`{c}`" not in contract)
    missing_page = sorted(c for c in codes if f'id="{c}"' not in page)
    assert not missing_contract, missing_contract
    assert not missing_page, missing_page


def test_the_errors_page_is_in_the_sitemap(client):
    assert "/docs/errors/" in client.get("/sitemap.xml").text
