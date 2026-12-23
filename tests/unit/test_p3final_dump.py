"""scripts/p3final_dump.py (PM, 18 Dec): P3-final, the trimmed dump production starts from,
taken from a checkout. Its trim (the tables dumped schema-only: production starts them empty) and
its refusals are checked without a database: the dry run plans, and runs nothing."""

from __future__ import annotations

import importlib
import os
import sys
from types import SimpleNamespace

import pytest

from app.db.models import Base

sys.path.insert(0, "scripts")
p3 = importlib.import_module("p3final_dump")

# the 18 tables the 14 Dec rehearsal dumped schema-only (its manifest's schema_only_tables)
REHEARSAL = {
    "account_sessions", "accounts", "api_keys", "api_usage", "audit_events", "chat_messages",
    "chat_sessions", "company_watches", "data_quality_snapshots", "ingestion_runs", "key_requests",
    "listing_watches", "notification_deliveries", "rate_limit_counters", "sign_in_tokens",
    "type_watches", "watchlist_companies", "watchlists",
}  # fmt: skip


def test_the_trim_is_the_18_schema_only_tables_and_each_is_a_table():
    assert set(p3.SCHEMA_ONLY) == REHEARSAL and len(p3.SCHEMA_ONLY) == 18
    assert set(p3.SCHEMA_ONLY) <= set(Base.metadata.tables)


def test_every_table_holding_users_data_is_trimmed():
    # a table that points at a key or an account holds a user's data: production starts it empty
    linked = {name for name, table in Base.metadata.tables.items()
              for column in table.columns for fk in column.foreign_keys
              if fk.column.table.name in ("api_keys", "accounts")}  # fmt: skip
    assert linked | {"api_keys", "accounts"} <= set(p3.SCHEMA_ONLY)


def test_it_refuses_an_existing_folder_and_a_disk_under_the_floor(tmp_path):
    out = tmp_path / "p3final-x"
    assert p3.refusal(str(out), free=25 * 1024**3) is None  # no estimate: 20 GB
    assert "under 20 GB" in p3.refusal(str(out), free=19 * 1024**3)
    out.mkdir()
    assert "exists" in p3.refusal(str(out), free=25 * 1024**3)


def test_the_floor_is_the_estimated_dump_plus_5_gb_both_ways(tmp_path):
    # PM, 23 Dec: a 6.6 GB nightly beside OUTDIR -> 7.26 GB estimate -> 12.26 GB needed
    G = 1024**3
    (tmp_path / "provenance-2026-12-22T2245Z.dump").write_bytes(b"")
    os.truncate(tmp_path / "provenance-2026-12-22T2245Z.dump", int(6.6 * G))
    out = str(tmp_path / "p3final-new")
    est = p3.estimated_bytes(out)
    assert est == int(int(6.6 * G) * 1.10)
    assert p3.needed_bytes(est) == est + 5 * G
    assert p3.refusal(out, free=est + 5 * G, estimate=est) is None
    assert "under the" in p3.refusal(out, free=est + 5 * G - 1, estimate=est)
    assert p3.STOP_BELOW == 3 * G and p3.MARGIN == 5 * G


def test_a_dry_run_plans_and_runs_nothing(tmp_path, monkeypatch, capsys):
    def no_process(*a, **k):
        raise AssertionError("a dry run must not start a process")

    monkeypatch.setattr(p3.subprocess, "Popen", no_process)
    monkeypatch.setattr(p3.subprocess, "run", no_process)
    monkeypatch.setattr(p3.shutil, "disk_usage", lambda path: SimpleNamespace(free=30 * 1024**3))
    out = tmp_path / "p3final-y"
    assert p3.main(["--dry-run", str(out)]) == 0
    printed = capsys.readouterr().out
    assert "schema-only" in printed and "api_keys" in printed
    assert not out.exists()


def test_a_run_below_the_floor_stops_before_any_work(tmp_path, monkeypatch, capsys):
    def no_process(*a, **k):
        raise AssertionError("a refused run must not start a process")

    monkeypatch.setattr(p3.subprocess, "Popen", no_process)
    monkeypatch.setattr(p3.subprocess, "run", no_process)
    monkeypatch.setattr(p3.shutil, "disk_usage", lambda path: SimpleNamespace(free=5 * 1024**3))
    out = tmp_path / "p3final-z"
    assert p3.main([str(out)]) == 2
    assert "under 20 GB" in capsys.readouterr().err  # nothing beside it to estimate from
    assert not out.exists()


@pytest.mark.parametrize("hhmm,inside", [("03:44", False), ("03:45", True), ("04:14", True),
                                         ("04:15", False)])  # fmt: skip
def test_the_nightly_window_is_kept_clear(hhmm, inside):
    assert p3.in_nightly_window(hhmm) is inside


def test_an_aborted_p3final_folder_does_not_lower_the_estimate(tmp_path):
    # F-071 (QA, 23 Dec): a newer partial folder without its manifest gave too low an estimate
    G = 1024**3
    nightly = tmp_path / "provenance-2026-12-22T2245Z.dump"
    nightly.write_bytes(b"")
    os.truncate(nightly, int(6.6 * G))
    partial = tmp_path / "p3final-2026-12-23T0100Z"
    partial.mkdir()
    (partial / "toc.dat").write_bytes(b"x" * 1024)
    os.utime(nightly, (1, 1))  # the partial is the newest
    out = str(tmp_path / "p3final-new")
    assert p3.estimated_bytes(out) == int(int(6.6 * G) * 1.10)
    (partial / "manifest.json").write_text("{}")  # finished: now it counts
    assert p3.estimated_bytes(out) == int((1024 + 2) * 1.10)  # toc.dat + manifest.json
