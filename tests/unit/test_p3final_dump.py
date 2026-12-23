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


PAYMENTS = {
    "billing_customers", "billing_subscriptions", "billing_checkouts", "billing_webhook_events",
    "oauth_clients", "oauth_authorization_codes", "oauth_tokens", "oauth_device_codes",
}  # fmt: skip


def test_the_trim_is_the_rehearsals_18_plus_the_8_payments_tables_and_each_is_a_table():
    # F-063 (QA, 23 Dec): none of the payments tables was trimmed; the account-linked test below
    # caught six, not billing_webhook_events or oauth_clients
    assert set(p3.SCHEMA_ONLY) == REHEARSAL | PAYMENTS and len(p3.SCHEMA_ONLY) == 26
    assert set(p3.SCHEMA_ONLY) <= set(Base.metadata.tables)
    assert {"billing_webhook_events", "oauth_clients"} <= set(p3.SCHEMA_ONLY)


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


# QA F-103/F-104/F-105/F-108 (23 Dec)
def test_a_relative_outdir_is_refused():
    # F-103: run from an export, ../provenance-backups resolved somewhere else
    assert "absolute" in p3.refusal("../provenance-backups/p3final-x", 99 * 1024**3)


@pytest.mark.parametrize("hhmm,blocked", [("03:43", False), ("03:44", True), ("04:29", True),
                                          ("04:30", False)])  # fmt: skip
def test_no_start_from_0344_to_0430(tmp_path, hhmm, blocked):
    why = p3.refusal(str(tmp_path / "p3final-w"), 99 * 1024**3, None, hhmm)
    assert (why is not None and "03:44" in why) is blocked


def test_the_watcher_stops_on_low_disk_and_in_the_nightly_window():
    G = 1024**3
    assert p3.stop_reason(10 * G, "12:00") is None
    assert "3 GB" in p3.stop_reason(2 * G, "12:00")
    assert "03:45" in p3.stop_reason(10 * G, "03:50")


def test_the_kill_is_repeated_until_the_dumper_has_gone(monkeypatch):
    kills = []
    monkeypatch.setattr(p3.subprocess, "run", lambda cmd, **k: kills.append(cmd))

    class Stubborn:  # survives two kills
        def poll(self):
            return 0 if len(kills) >= 3 else None

        def wait(self, timeout):
            if len(kills) < 3:
                raise p3.subprocess.TimeoutExpired("dump", timeout)

    assert p3.kill_until_gone(Stubborn(), wait=0) is True
    assert len(kills) == 3 and kills[0] == ["docker", "kill", p3.DUMPER]


def test_sha256sums_lists_the_manifest_too(tmp_path):
    import hashlib

    manifest = {"files": [{"file": "db/toc.dat", "sha256": "ab" * 32, "bytes": 1}]}
    p3.write_outputs(str(tmp_path), manifest)
    lines = (tmp_path / "SHA256SUMS").read_text().splitlines()
    own = hashlib.sha256((tmp_path / "manifest.json").read_bytes()).hexdigest()
    assert lines == ["ab" * 32 + "  db/toc.dat", own + "  manifest.json"]


@pytest.mark.parametrize("state,code,removed", [("running", 2, False), ("exited", None, True)])
def test_a_leftover_dumper_is_removed_or_refuses(tmp_path, monkeypatch, state, code, removed):
    calls = []

    def run(cmd, **k):
        calls.append(cmd)
        return SimpleNamespace(stdout=state + "\n" if cmd[:2] == ["docker", "ps"] else "")

    monkeypatch.setattr(p3.subprocess, "run", run)
    monkeypatch.setattr(p3.shutil, "disk_usage", lambda path: SimpleNamespace(free=99 * 1024**3))
    monkeypatch.setattr(p3.time, "strftime", lambda f: "12:00" if f == "%H:%M" else "x")
    monkeypatch.setattr(p3, "take", lambda out: "took")
    got = p3.main([str(tmp_path / "p3final-v")])
    assert got == (code if code is not None else "took")
    assert (["docker", "rm", "-f", p3.DUMPER] in calls) is removed
