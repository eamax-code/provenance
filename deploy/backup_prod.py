#!/usr/bin/env python3
"""Nightly production backup to the Hetzner Storage Box (P4, PM 11 Dec). Standard library only;
it runs on the host (python3, docker and rsync, which the server has), from a systemd timer
(deploy/systemd/).

  backup_prod.py            dump, check, upload, verify, prune, record; alert on any failure
  backup_prod.py --check    alert when no "backup ok" for 26 hours (hourly timer)

Steps of a run:
1. pg_dump -Fc from the db container (local socket, no password), to BACKUP_DIR as .partial;
   pg_restore --list must read it (a dump it cannot list is not a backup); then renamed.
2. Encrypted with gpg (symmetric, AES256) using the root-only BACKUP_PASSPHRASE_FILE; only the
   .gpg file is uploaded (PM, 11 Dec: the Storage Box is third-party storage). Then rsync to
   STORAGE_BOX_TARGET (user@host:dir over ssh on STORAGE_BOX_PORT with
   STORAGE_BOX_SSH_KEY, or a local directory, the stand-in used by the tests): daily/, and
   weekly/ when no weekly copy is under 7 days old.
3. A checksum dry run (rsync -c -n) of the encrypted file must find nothing left to send.
4. Retention: the newest 7 in daily/ and the newest 4 in weekly/. Deleting needs only rsync: a
   folder holding the names to keep, sent with --existing --ignore-existing --delete, so the
   Storage Box needs no shell. Only names like provenance-2026-12-11.dump.gpg are ever deleted.
5. Locally only the newest dump is kept, plain, for a fast restore.
6. "backup ok ..." or "backup FAILED: ..." in the log; a failure posts to ALERT_WEBHOOK_URL, the
   uptime monitor's channel. BACKUP_STATE records the last ok, which --check reads.

The production seccache volume (raw SEC submissions) is never part of a backup or an export
(docs/runbook-hetzner.md)."""

from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
import tempfile
import time
import urllib.request
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

# on the Storage Box only ciphertext (PM, 11 Dec); the local copy is the plain dump
NAME = re.compile(r"^provenance-(\d{4}-\d{2}-\d{2})\.dump\.gpg$")
LOCAL = re.compile(r"^provenance-(\d{4}-\d{2}-\d{2})\.dump(\.gpg)?$")
KEEP = {"daily": 7, "weekly": 4}
STALE_HOURS = 26


class Failed(Exception):
    pass


def env(name: str, default: str | None = None) -> str:
    # an empty value is unset: systemd's EnvironmentFile passes "NAME=" from the env file as ""
    value = os.environ.get(name) or default
    if not value:
        raise Failed(f"{name} is not set")
    return value


def say(line: str) -> None:
    print(f"{datetime.now(UTC):%Y-%m-%dT%H:%M:%SZ} {line}", flush=True)


def alert(text: str) -> None:
    url = os.environ.get("ALERT_WEBHOOK_URL", "")
    if not url:
        say("no ALERT_WEBHOOK_URL set; the failure is only logged")
        return
    text = f"Provenance production backup: {text}"
    # Slack reads "text" and Discord "content", as the app's own alerts send (app/services/alerts)
    body = json.dumps({"text": text, "content": text}).encode()
    req = urllib.request.Request(url, body, {"Content-Type": "application/json"})
    try:
        urllib.request.urlopen(req, timeout=20).close()
    except OSError as exc:
        say(f"alert could not be sent ({type(exc).__name__})")


def run(cmd: list[str], **kw) -> subprocess.CompletedProcess:
    r = subprocess.run(cmd, capture_output=True, text=True, **kw)
    if r.returncode != 0:
        raise Failed(f"{Path(cmd[0]).name} exited {r.returncode}: {r.stderr.strip()[-300:]}")
    return r


# -- the dump ----------------------------------------------------------------------------------


def compose() -> list[str]:
    root = Path(__file__).resolve().parent
    return ["docker", "compose", "-f", str(root / "compose.prod.yml"),
            "--env-file", str(root / ".env.prod")]  # fmt: skip


def dump(folder: Path, day: date) -> Path:
    out = folder / f"provenance-{day.isoformat()}.dump"
    tmp = out.with_suffix(".dump.partial")
    user, db = env("POSTGRES_USER"), env("POSTGRES_DB")
    with open(tmp, "wb") as fh:
        r = subprocess.run([*compose(), "exec", "-T", "db", "pg_dump", "-U", user, "-d", db,
                            "-Fc", "-Z", "6"], stdout=fh, stderr=subprocess.PIPE)  # fmt: skip
    if r.returncode != 0:
        tmp.unlink(missing_ok=True)
        raise Failed(f"pg_dump exited {r.returncode}: {r.stderr.decode()[-300:]}")
    with open(tmp, "rb") as fh:
        listed = subprocess.run([*compose(), "exec", "-T", "db", "pg_restore", "--list"],
                                stdin=fh, capture_output=True, text=True)  # fmt: skip
    tables = listed.stdout.count(" TABLE DATA ")
    if listed.returncode != 0 or tables == 0:
        tmp.unlink(missing_ok=True)
        raise Failed("pg_restore cannot read the dump")
    tmp.replace(out)
    return out


# -- the database must look whole (PM, 18 Dec): a dump of an empty or partial database would
# replace the good copies on the Storage Box within a week, and record "backup ok" ------------
MIN_FILINGS = 1_000_000  # P3-final's manifest: 9,016,088 filings


def db_state() -> tuple[str | None, int]:
    """(alembic version or None, filings rows) of the production database."""
    user, db = env("POSTGRES_USER"), env("POSTGRES_DB")
    q = ("select (select version_num from alembic_version limit 1), "
         "(select count(*) from filings)")  # fmt: skip
    r = subprocess.run([*compose(), "exec", "-T", "db", "psql", "-U", user, "-d", db, "-AtF|",
                        "-c", q], capture_output=True, text=True)  # fmt: skip
    if r.returncode != 0:  # no alembic_version or no filings table: not a whole database
        return None, 0
    version, _, count = r.stdout.strip().partition("|")
    return (version or None), int(count or 0)


def judge(alembic: str | None, filings: int, floor: int = MIN_FILINGS) -> str | None:
    """Why the database must not be backed up, or None."""
    if not alembic:
        return "the database looks empty or partial: no alembic version"
    if filings < floor:
        return f"the database looks empty or partial: {filings:,} filings (under {floor:,})"
    return None


# -- encryption: nothing leaves the server in the clear (PM, 11 Dec) -----------------------------


def passphrase_file() -> Path:
    """BACKUP_PASSPHRASE_FILE: made by the owner on the server, root-only; never in the repo
    or a chat. A copy is kept offline: without it every offsite backup is unreadable."""
    path = Path(env("BACKUP_PASSPHRASE_FILE"))
    try:
        mode = path.stat().st_mode
    except OSError as exc:
        raise Failed(f"the passphrase file cannot be read ({type(exc).__name__})") from exc
    if mode & 0o077:
        raise Failed("the passphrase file is readable by others (chmod 600 it)")
    return path


def gpg(args: list[str]) -> None:
    """gpg 2 in batch mode with a throwaway home: no keyring, no agent cache of the passphrase."""
    with tempfile.TemporaryDirectory() as home:
        os.chmod(home, 0o700)
        r = subprocess.run(["gpg", "--homedir", home, "--batch", "--yes", "--quiet",
                            "--pinentry-mode", "loopback", "--no-symkey-cache",
                            "--passphrase-file", str(passphrase_file()), *args],
                           capture_output=True, text=True)  # fmt: skip
    if r.returncode != 0:
        raise Failed(f"gpg exited {r.returncode}")


def encrypt(src: Path) -> Path:
    out = src.with_name(src.name + ".gpg")
    gpg(["--symmetric", "--cipher-algo", "AES256", "--output", str(out), str(src)])
    return out


def decrypt(src: Path, out: Path) -> Path:
    try:
        gpg(["--decrypt", "--output", str(out), str(src)])
    except Failed as exc:
        out.unlink(missing_ok=True)
        raise Failed(f"cannot decrypt {src.name} (wrong passphrase?): {exc}") from exc
    return out


# -- the Storage Box ---------------------------------------------------------------------------


def rsync_base() -> list[str]:
    cmd = ["rsync", "-rt", "--partial"]
    if ":" in env("STORAGE_BOX_TARGET"):  # user@host:dir: ssh; a plain path is the stand-in
        ssh = ["ssh", "-p", env("STORAGE_BOX_PORT", "23"), "-o", "BatchMode=yes",
               "-o", "StrictHostKeyChecking=yes"]  # fmt: skip
        if key := os.environ.get("STORAGE_BOX_SSH_KEY"):
            ssh += ["-i", key]
        cmd += ["-e", " ".join(ssh)]
    return cmd


def remote(sub: str) -> str:
    return env("STORAGE_BOX_TARGET").rstrip("/") + f"/{sub}/"


def remote_names(sub: str) -> list[str]:
    r = subprocess.run([*rsync_base(), "--list-only", remote(sub)], capture_output=True,
                       text=True)  # fmt: skip
    if r.returncode not in (0, 23):  # 23: the folder does not exist yet
        raise Failed(f"cannot list {sub}/ on the Storage Box: {r.stderr.strip()[-300:]}")
    names = [line.split()[-1] for line in r.stdout.splitlines() if line.strip()]
    return sorted(n for n in names if NAME.match(n))


def upload(path: Path, sub: str) -> None:
    if not NAME.match(path.name):
        raise Failed(f"refusing to upload an unencrypted file: {path.name}")
    with tempfile.TemporaryDirectory() as empty:  # make the folder, then send the file
        run([*rsync_base(), f"{empty}/", remote(sub)])
    # F-120: --ignore-times, so a same-size file with the same mtime as the copy there is still
    # sent (rsync's quick check skipped it and the check below then failed)
    run([*rsync_base(), "--ignore-times", str(path), remote(sub)])
    left = run([*rsync_base(), "-c", "-n", "-i", str(path), remote(sub)]).stdout.strip()
    if left:
        raise Failed(f"{sub}/{path.name} differs on the Storage Box after upload")


def plan(names: list[str], keep: int) -> tuple[list[str], list[str]]:
    """(kept, removed): the newest `keep` by the date in the name; other names are never
    touched (they are not in either list)."""
    ours = sorted((n for n in names if NAME.match(n)), key=lambda n: NAME.match(n).group(1))
    return ours[-keep:], ours[:-keep] if len(ours) > keep else []


def prune(sub: str) -> list[str]:
    kept, removed = plan(remote_names(sub), KEEP[sub])
    if not removed:
        return []
    with tempfile.TemporaryDirectory() as d:
        for n in kept:
            (Path(d) / n).touch()
        # sends nothing (--existing --ignore-existing); deletes what the folder does not hold,
        # limited to our names by the filter
        only_ours = ["--include=provenance-????-??-??.dump.gpg", "--exclude=*"]
        run([*rsync_base(), "--existing", "--ignore-existing", "--delete", *only_ours,
             f"{d}/", remote(sub)])  # fmt: skip
    return removed


def weekly_due(day: date) -> bool:
    names = remote_names("weekly")
    if not names:
        return True
    last = date.fromisoformat(NAME.match(names[-1]).group(1))
    return (day - last).days >= 7


# -- a run -------------------------------------------------------------------------------------


def record_ok(state: Path, line: str) -> None:
    state.parent.mkdir(parents=True, exist_ok=True)
    state.write_text(json.dumps({"last_ok": datetime.now(UTC).isoformat(), "line": line}))


def backup(day: date | None = None, dump_fn=None) -> str:
    day, dump_fn = day or datetime.now(UTC).date(), dump_fn or dump
    folder = Path(env("BACKUP_DIR", "/var/backups/provenance"))
    folder.mkdir(parents=True, exist_ok=True)
    passphrase_file()  # before the dump: a run that cannot encrypt sends nothing
    problem = judge(*db_state(), floor=int(env("BACKUP_MIN_FILINGS", str(MIN_FILINGS))))
    if problem:  # never dump, upload or record an empty or partial database
        raise Failed(problem)
    t0 = time.time()
    path = dump_fn(folder, day)
    sealed = encrypt(path)
    try:
        upload(sealed, "daily")
        weekly = weekly_due(day)
        if weekly:
            upload(sealed, "weekly")
    finally:
        sealed.unlink(missing_ok=True)
    removed = [f"daily/{n}" for n in prune("daily")] + [f"weekly/{n}" for n in prune("weekly")]
    for old in folder.glob("provenance-*.dump*"):
        if LOCAL.match(old.name) and old != path:
            old.unlink()
    size = path.stat().st_size / 1024**3
    line = (f"backup ok {path.name} {size:.1f}G, encrypted, daily{' + weekly' if weekly else ''}, "
            f"{round(time.time() - t0)}s")  # fmt: skip
    if removed:
        line += f"; removed {', '.join(removed)}"
    record_ok(Path(env("BACKUP_STATE", "/var/lib/provenance/backup-state.json")), line)
    return line


def check(now: datetime | None = None) -> str | None:
    """The missing-nightly alert: None when the last ok is under 26 hours old."""
    now = now or datetime.now(UTC)
    state = Path(env("BACKUP_STATE", "/var/lib/provenance/backup-state.json"))
    try:
        last = datetime.fromisoformat(json.loads(state.read_text())["last_ok"])
    except (OSError, ValueError, KeyError):
        return "no backup ok has been recorded"
    hours = (now - last) / timedelta(hours=1)
    return None if hours < STALE_HOURS else f"no backup ok for {hours:.0f} hours"


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--check", action="store_true", help="alert when no backup ok for 26 hours")
    args = ap.parse_args()
    if args.check:
        problem = check()
        if problem:
            say(f"backup check FAILED: {problem}")
            alert(problem)
            return 1
        say("backup check ok")
        return 0
    try:
        say(backup())
        return 0
    except (Failed, OSError) as exc:
        say(f"backup FAILED: {exc}")
        alert(f"FAILED: {exc}")
        return 1


if __name__ == "__main__":
    sys.exit(main())
