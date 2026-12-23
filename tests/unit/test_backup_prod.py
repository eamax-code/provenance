"""The production backup (deploy/backup_prod.py, P4): a nightly dump to the Storage Box, 7 daily
and 4 weekly, verified by checksum, with an alert on a failed or a missing nightly. A local
directory stands in for the Storage Box (the box is not bought yet; PM, 11 Dec): the script
talks to it with the same rsync calls, minus ssh."""

from __future__ import annotations

import importlib.util
import json
import os
import shutil
import threading
from datetime import UTC, date, datetime, timedelta
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

import pytest

SPEC = importlib.util.spec_from_file_location(
    "backup_prod", Path(__file__).resolve().parents[2] / "deploy" / "backup_prod.py"
)
bp = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(bp)

# rsync is the transport and gpg encrypts what it carries. Without them these tests fail, not
# skip: a test that skips in the gate protects nothing (PM, 11 Dec). Set PROVENANCE_ALLOW_NO_GPG=1
# to skip them knowingly on a machine without the tools.
MISSING = [t for t in ("rsync", "gpg") if shutil.which(t) is None]
ALLOW_MISSING = os.environ.get("PROVENANCE_ALLOW_NO_GPG") == "1"
pytestmark = pytest.mark.skipif(
    bool(MISSING) and ALLOW_MISSING,
    reason=f"{', '.join(MISSING)} not on PATH, and PROVENANCE_ALLOW_NO_GPG=1",
)


@pytest.fixture(autouse=True)
def _tools():
    if MISSING:
        pytest.fail(
            f"{', '.join(MISSING)} not on PATH: put it there (docs/operations.md, 'Test gate'), "
            "or set PROVENANCE_ALLOW_NO_GPG=1 to skip these knowingly"
        )


@pytest.fixture
def box(tmp_path, monkeypatch):
    target = tmp_path / "storagebox"
    target.mkdir()
    monkeypatch.setenv("STORAGE_BOX_TARGET", str(target))
    monkeypatch.setenv("BACKUP_DIR", str(tmp_path / "local"))
    monkeypatch.setenv("BACKUP_STATE", str(tmp_path / "state" / "backup-state.json"))
    monkeypatch.delenv("ALERT_WEBHOOK_URL", raising=False)
    secret = tmp_path / "secret"
    secret.mkdir(mode=0o700)
    (secret / "passphrase").write_text("correct horse battery staple\n")
    (secret / "passphrase").chmod(0o600)
    monkeypatch.setenv("BACKUP_PASSPHRASE_FILE", str(secret / "passphrase"))
    # a whole database (P3-final's filings count); the empty-database test overrides it
    monkeypatch.setattr(bp, "db_state", lambda: ("ae5ac19e543a", 9_016_088))
    return target


def fake_dump(folder: Path, day: date) -> Path:
    out = folder / f"provenance-{day.isoformat()}.dump"
    out.write_bytes(f"dump of {day}".encode() * 100)
    return out


def names(folder: Path) -> list[str]:
    return sorted(p.name for p in folder.iterdir()) if folder.exists() else []


def test_retention_plan_keeps_the_newest_and_never_names_another_file():
    ns = [f"provenance-2026-12-{d:02d}.dump.gpg" for d in range(1, 11)] + ["notes.txt"]
    ns.append("provenance-2026-11-01.dump")  # a plain dump is never ours on the box
    kept, removed = bp.plan(ns, 7)
    assert kept == [f"provenance-2026-12-{d:02d}.dump.gpg" for d in range(4, 11)]
    assert removed == [f"provenance-2026-12-{d:02d}.dump.gpg" for d in range(1, 4)]
    assert bp.plan(ns[:3], 7) == (ns[:3], [])


def opened(path: Path, tmp_path: Path) -> bytes:
    out = tmp_path / "opened.dump"
    bp.decrypt(path, out)
    return out.read_bytes()


def test_thirty_nights_leave_7_daily_4_weekly_and_one_local_dump(box, tmp_path):
    (box / "daily").mkdir()
    (box / "daily" / "README.txt").write_text("not ours: never deleted")
    start = date(2026, 11, 1)
    for i in range(30):  # five weekly copies made, the oldest pruned
        line = bp.backup(start + timedelta(days=i), dump_fn=fake_dump)
        assert line.startswith(f"backup ok provenance-{start + timedelta(days=i)}.dump")
    last = start + timedelta(days=29)
    assert names(box / "daily") == ["README.txt"] + [
        f"provenance-{last - timedelta(days=d)}.dump.gpg" for d in range(6, -1, -1)
    ]
    weekly = names(box / "weekly")
    assert len(weekly) == 4 and weekly[-1] == "provenance-2026-11-29.dump.gpg"
    days = [date.fromisoformat(n[11:21]) for n in weekly]
    assert all((b - a).days == 7 for a, b in zip(days, days[1:], strict=False))
    assert names(tmp_path / "local") == [f"provenance-{last}.dump"]
    # what is on the box is what was dumped
    assert (
        opened(box / "daily" / f"provenance-{last}.dump.gpg", tmp_path)
        == fake_dump(tmp_path, last).read_bytes()
    )
    state = json.loads((tmp_path / "state" / "backup-state.json").read_text())
    assert state["line"].startswith(f"backup ok provenance-{last}.dump")


def test_a_rerun_on_the_same_day_replaces_that_days_copy(box, tmp_path):
    day = date(2026, 12, 11)
    bp.backup(day, dump_fn=fake_dump)

    def second(folder, d):
        out = folder / f"provenance-{d}.dump"
        out.write_bytes(b"the second dump of the day")
        return out

    bp.backup(day, dump_fn=second)
    copy = box / "daily" / f"provenance-{day}.dump.gpg"
    assert opened(copy, tmp_path) == b"the second dump of the day"


def test_a_same_size_same_mtime_copy_is_still_sent(box, tmp_path):
    # F-120 (PM, 23 Dec): rsync's quick check skips a file whose size and mtime match the copy
    # there, so a same-day re-run that sealed a same-size file in the same second was not sent and
    # the check after upload failed ("differs on the Storage Box"). The send ignores times.
    local = tmp_path / "local"
    local.mkdir(exist_ok=True)
    path = local / "provenance-2026-12-11.dump.gpg"
    path.write_bytes(b"first sealed copy")
    bp.upload(path, "daily")
    there = box / "daily" / path.name
    path.write_bytes(b"other sealed copy")  # the same size
    os.utime(path, ns=(there.stat().st_atime_ns, there.stat().st_mtime_ns))
    bp.upload(path, "daily")
    assert there.read_bytes() == b"other sealed copy"


class _Hook(BaseHTTPRequestHandler):
    got: list = []

    def do_POST(self):  # noqa: N802
        n = int(self.headers["Content-Length"])
        _Hook.got.append(json.loads(self.rfile.read(n)))
        self.send_response(204)
        self.end_headers()

    def log_message(self, *a):
        pass


@pytest.fixture
def hook(monkeypatch):
    _Hook.got = []
    srv = HTTPServer(("127.0.0.1", 0), _Hook)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    monkeypatch.setenv("ALERT_WEBHOOK_URL", f"http://127.0.0.1:{srv.server_port}/hook")
    yield _Hook.got
    srv.shutdown()
    srv.server_close()


def test_a_failed_nightly_logs_and_alerts(box, hook, monkeypatch, capsys):
    def broken(folder, day):
        raise bp.Failed("pg_dump exited 1: could not connect")

    monkeypatch.setattr(bp, "dump", broken)
    monkeypatch.setattr("sys.argv", ["backup_prod.py"])
    assert bp.main() == 1
    assert "backup FAILED: pg_dump exited 1" in capsys.readouterr().out
    assert hook and "FAILED: pg_dump exited 1" in hook[0]["text"]
    # Slack reads "text", Discord only "content" (P7): the app's own alerts send both
    assert hook[0]["content"] == hook[0]["text"]
    assert names(box) == []  # nothing uploaded


def test_an_unreachable_storage_box_fails_the_run(box, hook, monkeypatch, tmp_path, capsys):
    box.chmod(0o555)  # the box refuses writes, as a full or misconfigured one would
    monkeypatch.setattr(bp, "dump", fake_dump)
    monkeypatch.setattr("sys.argv", ["backup_prod.py"])
    try:
        assert bp.main() == 1
    finally:
        box.chmod(0o755)
    assert "backup FAILED: rsync exited" in capsys.readouterr().out and hook
    assert not (tmp_path / "state" / "backup-state.json").exists()  # no ok recorded


def test_a_missing_nightly_alerts_after_26_hours(box, hook, monkeypatch, tmp_path, capsys):
    now = datetime(2026, 12, 11, 4, 0, tzinfo=UTC)
    assert bp.check(now) == "no backup ok has been recorded"
    bp.backup(date(2026, 12, 10), dump_fn=fake_dump)
    state = tmp_path / "state" / "backup-state.json"
    ok = json.loads(state.read_text())
    ok["last_ok"] = (now - timedelta(hours=25)).isoformat()
    state.write_text(json.dumps(ok))
    assert bp.check(now) is None
    ok["last_ok"] = (now - timedelta(hours=27)).isoformat()
    state.write_text(json.dumps(ok))
    assert bp.check(now) == "no backup ok for 27 hours"
    ok["last_ok"] = (datetime.now(UTC) - timedelta(hours=27)).isoformat()  # main reads the clock
    state.write_text(json.dumps(ok))
    monkeypatch.setattr("sys.argv", ["backup_prod.py", "--check"])
    assert bp.main() == 1
    assert "backup check FAILED: no backup ok for" in capsys.readouterr().out
    assert hook and "no backup ok for" in hook[0]["text"]


def test_an_ssh_target_goes_through_ssh_on_the_storage_box_port(monkeypatch):
    monkeypatch.setenv("STORAGE_BOX_TARGET", "u1@u1.your-storagebox.de:provenance")
    monkeypatch.setenv("STORAGE_BOX_PORT", "23")
    monkeypatch.setenv("STORAGE_BOX_SSH_KEY", "/root/.ssh/storagebox")
    cmd = bp.rsync_base()
    e = cmd[cmd.index("-e") + 1]
    assert e.startswith("ssh -p 23 ") and "-i /root/.ssh/storagebox" in e
    assert "BatchMode=yes" in e and "StrictHostKeyChecking=yes" in e
    assert bp.remote("daily") == "u1@u1.your-storagebox.de:provenance/daily/"


def test_an_upload_the_checksum_pass_does_not_confirm_fails_the_run(box, monkeypatch, tmp_path):
    real = bp.run

    def lossy(cmd, **kw):  # the copy "succeeds" but nothing arrives
        if cmd[-2].endswith(".dump.gpg") and "-n" not in cmd:
            return real(["true"])
        return real(cmd, **kw)

    monkeypatch.setattr(bp, "run", lossy)
    with pytest.raises(bp.Failed, match="differs on the Storage Box after upload"):
        bp.backup(date(2026, 12, 11), dump_fn=fake_dump)
    assert not (tmp_path / "state" / "backup-state.json").exists()


# ---- encrypted before it leaves the server (PM, 11 Dec): the Storage Box is third-party storage


def test_no_plain_dump_is_ever_handed_to_rsync(box, monkeypatch, tmp_path):
    sent = []
    real = bp.run

    def watch(cmd, **kw):
        if cmd and cmd[0] == "rsync":
            sent.extend(a for a in cmd[1:] if not a.startswith("-"))
        return real(cmd, **kw)

    monkeypatch.setattr(bp, "run", watch)
    for i in range(9):
        bp.backup(date(2026, 12, 1) + timedelta(days=i), dump_fn=fake_dump)
    files = [a for a in sent if "provenance-" in a and not a.endswith("/")]
    assert files and all(a.endswith(".dump.gpg") for a in files), files
    on_box = names(box / "daily") + names(box / "weekly")
    assert on_box and all(n.endswith(".dump.gpg") for n in on_box), on_box
    # what is on the box is ciphertext, and it decrypts to the dump
    copy = box / "daily" / "provenance-2026-12-09.dump.gpg"
    assert b"dump of" not in copy.read_bytes()
    out = tmp_path / "back.dump"
    bp.decrypt(copy, out)
    assert out.read_bytes() == fake_dump(tmp_path, date(2026, 12, 9)).read_bytes()
    # the local copy stays plain, and only it
    assert names(tmp_path / "local") == ["provenance-2026-12-09.dump"]
    with pytest.raises(bp.Failed, match="unencrypted"):
        bp.upload(tmp_path / "local" / "provenance-2026-12-09.dump", "daily")


def test_a_passphrase_file_others_can_read_is_refused(box, monkeypatch, tmp_path):
    Path(bp.os.environ["BACKUP_PASSPHRASE_FILE"]).chmod(0o644)
    with pytest.raises(bp.Failed, match="readable by others"):
        bp.backup(date(2026, 12, 11), dump_fn=fake_dump)
    assert names(box) == []


def test_the_drill_fails_cleanly_on_a_wrong_passphrase(box, monkeypatch, tmp_path, capsys):
    import importlib.util as iu

    spec = iu.spec_from_file_location(
        "restore_drill", Path(__file__).resolve().parents[2] / "deploy" / "restore_drill.py"
    )
    rd = iu.module_from_spec(spec)
    spec.loader.exec_module(rd)
    bp.backup(date(2026, 12, 11), dump_fn=fake_dump)
    wrong = tmp_path / "secret" / "wrong"
    wrong.write_text("not the passphrase\n")
    wrong.chmod(0o600)
    monkeypatch.setenv("BACKUP_PASSPHRASE_FILE", str(wrong))
    ran = []
    monkeypatch.setattr(rd, "sh", lambda cmd, **kw: ran.append(cmd))  # no database is started
    monkeypatch.setattr("sys.argv", ["restore_drill.py"])
    assert rd.main() == 1
    out = capsys.readouterr().out
    assert "restore drill FAILED: cannot decrypt" in out, out
    assert not any("run" in c for c in ran)  # it stopped before any container


def test_an_empty_name_in_the_env_file_means_the_default(monkeypatch):
    # P7: systemd's EnvironmentFile passes "BACKUP_DIR=" as an empty string; taken as a value,
    # the dump folder was "" (the working directory) and the ssh port ""
    for name in ("BACKUP_DIR", "STORAGE_BOX_PORT", "BACKUP_STATE"):
        monkeypatch.setenv(name, "")
    assert bp.env("BACKUP_DIR", "/var/backups/provenance") == "/var/backups/provenance"
    assert bp.env("STORAGE_BOX_PORT", "23") == "23"
    monkeypatch.setenv("BACKUP_PASSPHRASE_FILE", "")
    with pytest.raises(bp.Failed, match="BACKUP_PASSPHRASE_FILE is not set"):
        bp.env("BACKUP_PASSPHRASE_FILE")


# -- an empty or partial database is never backed up (PM, 18 Dec: defence in depth for the runbook's
# order, timers only after the data is restored) -------------------------------------------------


@pytest.mark.parametrize("alembic,filings,why", [
    (None, 9_016_088, "alembic"),  # no alembic_version: not our schema, or a fresh database
    ("ae5ac19e543a", 0, "filings"),  # the schema, no data: the timers ran before the restore
    ("ae5ac19e543a", 999_999, "filings"),  # partial
    ("ae5ac19e543a", 1_000_000, None),  # at the floor (P3-final: 9,016,088)
])  # fmt: skip
def test_the_database_must_look_whole_before_a_backup(alembic, filings, why):
    problem = bp.judge(alembic, filings, floor=1_000_000)
    assert (problem is None) if why is None else (why in problem)


def test_an_empty_database_is_not_uploaded_or_recorded_and_alerts(box, hook, monkeypatch, tmp_path,
                                                                capsys):  # fmt: skip
    dumped = []
    monkeypatch.setattr(bp, "db_state", lambda: ("ae5ac19e543a", 0))
    monkeypatch.setattr(
        bp, "dump", lambda folder, day: dumped.append(day) or fake_dump(folder, day)
    )
    monkeypatch.setattr("sys.argv", ["backup_prod.py"])
    assert bp.main() == 1
    out = capsys.readouterr().out
    assert "backup FAILED: the database looks empty or partial" in out
    assert hook and "looks empty or partial" in hook[0]["text"]
    assert dumped == [] and names(box) == []  # not dumped, nothing uploaded
    assert not (tmp_path / "state" / "backup-state.json").exists()  # no "backup ok" recorded


def test_a_whole_database_is_backed_up(box, monkeypatch):
    monkeypatch.setattr(bp, "db_state", lambda: ("ae5ac19e543a", 9_016_088))
    assert bp.backup(date(2027, 1, 4), dump_fn=fake_dump).startswith("backup ok")
