"""P7: deploy/verify_restore.py compares a restored database with the P3 dump's manifest: every
table with data has exactly the manifest's row count, every schema-only table is empty, and the
alembic version matches. The database is reached through one psql call, faked here."""

from __future__ import annotations

import importlib.util
import json
from pathlib import Path

SPEC = importlib.util.spec_from_file_location(
    "verify_restore", Path(__file__).resolve().parents[2] / "deploy" / "verify_restore.py"
)
vr = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(vr)

MANIFEST = {
    "alembic": "b4d6f8a0c2e5",
    "row_counts": {"companies": 20634, "filings": 8815584, "api_keys": 41, "job_state": 12},
    "schema_only_tables": ["api_keys"],
}


def _psql(counts: dict[str, int], alembic: str = "b4d6f8a0c2e5", seen: list | None = None):
    def run(sql: str) -> str:
        if seen is not None:
            seen.append(sql)
        if "alembic_version" in sql:
            return alembic + "\n"
        return "".join(f"{t}|{n}\n" for t, n in counts.items())

    return run


def test_a_restore_equal_to_the_manifest_passes(tmp_path):
    seen: list[str] = []
    ok = {"companies": 20634, "filings": 8815584, "api_keys": 0, "job_state": 12}
    result = vr.verify(MANIFEST, _psql(ok, seen=seen))
    assert result["ok"] is True and result["problems"] == []
    assert result["tables"] == 4 and result["rows"] == 20634 + 8815584 + 12
    assert any('"filings"' in s for s in seen)  # every table is counted, quoted


def test_each_difference_is_named():
    bad = {"companies": 20634, "filings": 8815583, "api_keys": 3}  # job_state missing
    result = vr.verify(MANIFEST, _psql(bad, alembic="0000aaaa"))
    assert result["ok"] is False
    text = " ".join(result["problems"])
    assert "filings: 8815583, manifest 8815584" in text
    assert "api_keys: 3 rows, schema-only (expected empty)" in text
    assert "job_state: missing" in text
    assert "alembic 0000aaaa, manifest b4d6f8a0c2e5" in text


def test_a_table_name_outside_the_pattern_is_refused():
    m = {**MANIFEST, "row_counts": {'x"; drop table companies; --': 1}}
    try:
        vr.verify(m, _psql({}))
    except ValueError as exc:
        assert "table name" in str(exc)
    else:
        raise AssertionError("an unsafe table name reached the SQL")


def test_main_records_the_result(tmp_path, monkeypatch):
    (tmp_path / "manifest.json").write_text(json.dumps(MANIFEST))
    ok = {"companies": 20634, "filings": 8815584, "api_keys": 0, "job_state": 12}
    monkeypatch.setattr(vr, "compose_psql", lambda args: _psql(ok))
    out = tmp_path / "verify.json"
    assert vr.main([str(tmp_path / "manifest.json"), "--record", str(out)]) == 0
    assert json.loads(out.read_text())["ok"] is True
