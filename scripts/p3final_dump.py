#!/usr/bin/env python
"""P3-final: the trimmed dump production starts from, taken from the local database (runbook 5.3).

    python scripts/p3final_dump.py --dry-run OUTDIR   # check and print the plan; run nothing
    python scripts/p3final_dump.py OUTDIR             # take it (OUTDIR must not exist)

Taken from the deployed commit's DB state immediately before deploy (PM, 18 Dec), by engineering on
the machine that holds the local database, from a checkout (moved here from the review folder).

- One repeatable-read transaction in the local Postgres container exports a snapshot. The exact
  row count of every table is read inside it, and pg_dump runs on that same snapshot (-Fd -j 4
  --snapshot), so the counts and the dump describe the same instant.
- The user and operational tables (SCHEMA_ONLY) are dumped schema-only: production starts them
  empty. Every table that points at a key or an account is among them
  (tests/unit/test_p3final_dump.py).
- The dumper is the production-pinned pgvector image, on the database container's network.
- It refuses to start with less than 20 GB free or an existing OUTDIR, and a watcher stops the dump
  if free disk falls under 20 GB, or at 03:45 local time, clear of the 04:15 local nightly dump.
- At the end: manifest.json (alembic, the server version, every table's row count, the schema-only
  tables, every file's SHA-256 and size) and SHA256SUMS.

DATABASE_URL gives the user, password and database (the password is never printed);
P3_PG_CONTAINER names the local Postgres container (default provenance-local-pg).
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import subprocess
import sys
import threading
import time
from urllib.parse import urlparse

IMAGE = "pgvector/pgvector@sha256:484e838076e04939d27d3e176e91c86eea96236126023be8d3059761122e579f"
SCHEMA_ONLY = (
    "api_usage", "api_keys", "accounts", "account_sessions", "sign_in_tokens", "watchlists",
    "watchlist_companies", "company_watches", "listing_watches", "type_watches",
    "notification_deliveries", "key_requests", "chat_sessions", "chat_messages", "audit_events",
    "rate_limit_counters", "data_quality_snapshots", "ingestion_runs",
)  # fmt: skip
FLOOR = 20 * 1024**3
DUMPER = "provenance-p3-dump"


def log(**kw) -> None:
    print(json.dumps({"t": time.strftime("%H:%M:%S"), **kw}), flush=True)


def free_bytes(out: str) -> int:
    return shutil.disk_usage(os.path.dirname(os.path.abspath(out.rstrip("/")))).free


def refusal(out: str, free: int) -> str | None:
    """Why the dump must not start, or None."""
    if os.path.exists(out):
        return f"refusing: {out} exists"
    if free < FLOOR:
        return f"refusing: free disk under 20 GB ({free / 1024**3:.1f} GB)"
    return None


def in_nightly_window(hhmm: str) -> bool:
    """03:45 to 04:15 local time: kept clear for the 04:15 local nightly dump (PM)."""
    return "03:45" <= hhmm < "04:15"


def dump_command(out: str, container: str, user: str, db: str, snapshot: str) -> list[str]:
    cmd = ["docker", "run", "--rm", "--name", DUMPER, "--network", f"container:{container}",
           "-e", "PGPASSWORD", "-v", f"{os.path.abspath(out)}:/dump", IMAGE,
           "pg_dump", "-h", "127.0.0.1", "-p", "5432", "-U", user, "-d", db,
           "-Fd", "-j", "4", f"--snapshot={snapshot}", "-f", "/dump/db"]  # fmt: skip
    return cmd + [f"--exclude-table-data=public.{t}" for t in SCHEMA_ONLY]


class Session:
    """A psql session in the container that holds the repeatable-read snapshot open."""

    def __init__(self, container: str, user: str, db: str):
        self.p = subprocess.Popen(["docker", "exec", "-i", container, "psql", "-U", user, "-d", db,
                                   "-X", "-q", "-At", "-v", "ON_ERROR_STOP=1"],
                                  stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True,
                                  bufsize=1)  # fmt: skip

    def ask(self, sql: str) -> list[str]:
        self.p.stdin.write(sql + "\n\\echo __END__\n")
        self.p.stdin.flush()
        out = []
        for line in self.p.stdout:
            line = line.rstrip("\n")
            if line == "__END__":
                return out
            out.append(line)
        raise RuntimeError("psql ended before answering")

    def close(self) -> None:
        self.ask("commit;")
        self.p.stdin.close()
        self.p.wait()


def take(out: str) -> int:
    container = os.environ.get("P3_PG_CONTAINER", "provenance-local-pg")
    u = urlparse(os.environ["DATABASE_URL"].replace("postgresql+psycopg", "postgresql"))
    user, db = u.username, u.path.lstrip("/")
    os.makedirs(out)
    log(step="start", free_gb=round(free_bytes(out) / 1024**3, 1))
    s = Session(container, user, db)
    s.ask("begin isolation level repeatable read;")
    snapshot = s.ask("select pg_export_snapshot();")[0]
    facts = {"snapshot": snapshot, "alembic": s.ask("select version_num from alembic_version;")[0],
             "server": s.ask("show server_version;")[0],
             "started": time.strftime("%Y-%m-%dT%H:%M:%S%z")}  # fmt: skip
    log(step="snapshot", **facts)
    tables = s.ask("select tablename from pg_tables where schemaname='public' order by 1;")
    counts = {t: int(s.ask(f'select count(*) from "{t}";')[0]) for t in tables}
    log(step="counted", tables=len(counts), rows=sum(counts.values()))
    stopped: dict = {"why": None}

    def watch(p: subprocess.Popen) -> None:
        while p.poll() is None:
            why = None
            if free_bytes(out) < FLOOR:
                why = f"free disk under 20 GB ({free_bytes(out) / 1024**3:.1f} GB)"
            elif in_nightly_window(time.strftime("%H:%M")):
                why = "03:45: stopped before the 04:15 nightly dump (PM)"
            if why:
                stopped["why"] = why
                subprocess.run(["docker", "kill", DUMPER], capture_output=True)
                return
            time.sleep(5)

    t0 = time.time()
    env = dict(os.environ, PGPASSWORD=u.password or "")
    cmd = dump_command(out, container, user, db, snapshot)
    dump = subprocess.Popen(
        cmd, env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True
    )
    threading.Thread(target=watch, args=(dump,), daemon=True).start()
    dump_out = dump.communicate()[0]
    s.close()
    facts.update(dump_rc=dump.returncode, dump_seconds=round(time.time() - t0),
                 stopped=stopped["why"], excluded_data=list(SCHEMA_ONLY),
                 free_gb_after=round(free_bytes(out) / 1024**3, 1),
                 dump_output=dump_out[-2000:])  # fmt: skip
    if dump.returncode != 0 or stopped["why"]:
        log(step="failed", dump_rc=dump.returncode, stopped=stopped["why"], out=dump_out[-500:])
        with open(os.path.join(out, "FAILED.json"), "w") as fh:
            json.dump(facts, fh, indent=1)
        return 1
    files = []
    for root, _, names in os.walk(os.path.join(out, "db")):
        for n in sorted(names):
            p = os.path.join(root, n)
            h = hashlib.sha256()
            with open(p, "rb") as fh:
                for chunk in iter(lambda: fh.read(1 << 20), b""):
                    h.update(chunk)
            files.append({"file": os.path.relpath(p, out), "bytes": os.path.getsize(p),
                          "sha256": h.hexdigest()})  # fmt: skip
    manifest = {**facts, "schema_only_tables": list(SCHEMA_ONLY), "row_counts": counts,
                "files": files, "dump_bytes": sum(f["bytes"] for f in files),
                "finished": time.strftime("%Y-%m-%dT%H:%M:%S%z")}  # fmt: skip
    with open(os.path.join(out, "manifest.json"), "w") as fh:
        json.dump(manifest, fh, indent=1)
    with open(os.path.join(out, "SHA256SUMS"), "w") as fh:
        for f in files:
            fh.write(f"{f['sha256']}  {f['file']}\n")
    log(
        step="done",
        seconds=facts["dump_seconds"],
        files=len(files),
        dump_gb=round(manifest["dump_bytes"] / 1024**3, 2),
        free_gb=facts["free_gb_after"],
    )
    return 0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("outdir")
    ap.add_argument("--dry-run", action="store_true", help="check and print the plan; run nothing")
    args = ap.parse_args(argv)
    why = refusal(args.outdir, free_bytes(args.outdir))
    if why:
        print(why, file=sys.stderr)
        return 2
    if args.dry_run:
        print(json.dumps({"outdir": args.outdir, "image": IMAGE,
                          "free_gb": round(free_bytes(args.outdir) / 1024**3, 1),
                          "schema-only tables": list(SCHEMA_ONLY)}, indent=1))  # fmt: skip
        return 0
    return take(args.outdir)


if __name__ == "__main__":
    sys.exit(main())
