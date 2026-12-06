"""DX-4 phase 5: explicit operationIds (companies_facts, ...) and, on every operation, its former
generated id as x-legacy-operation-id, so an old /docs#<id> anchor still lands on it. The 111
pairs of 6 Dec are frozen (tests/fixtures/operation_id_aliases.json): renaming a route function
would orphan an old anchor, and fails here."""

from __future__ import annotations

import json
import re
from pathlib import Path

ALIASES = json.loads(
    (Path(__file__).resolve().parents[1] / "fixtures" / "operation_id_aliases.json").read_text()
)


def _ops(client) -> list[dict]:
    return [op for item in client.app.openapi()["paths"].values() for op in item.values()]


def test_every_operation_has_a_readable_unique_id_and_its_legacy_id(client):
    ops = _ops(client)
    ids = [op["operationId"] for op in ops]
    legacy = [op.get("x-legacy-operation-id") for op in ops]
    assert len(set(ids)) == len(ids) and None not in legacy and len(set(legacy)) == len(legacy)
    for i in ids:
        assert re.fullmatch(r"[a-z]+(_[a-z0-9]+)+", i) and "_v1_" not in i, i
    assert not set(ids) & set(legacy)  # an old anchor never collides with a new one
    tags = {t["name"] for t in client.app.openapi()["tags"]}
    assert all(len(op["tags"]) == 1 and op["tags"][0] in tags for op in ops)  # one, described


def test_every_old_id_still_lands_on_its_operation(client):
    now = {op["x-legacy-operation-id"]: op["operationId"] for op in _ops(client)}
    assert len(ALIASES) == 111
    lost = sorted(o for o in ALIASES if o not in now)
    assert not lost, f"old anchors with no operation: {lost}"
    moved = {o: (ALIASES[o], now[o]) for o in ALIASES if now[o] != ALIASES[o]}
    assert not moved, f"renamed since 6 Dec (update the docs aliases too): {moved}"
