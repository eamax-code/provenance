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
- It refuses to start unless free disk is at least the estimated dump size plus 5 GB (the newest
  P3-final or nightly dump beside OUTDIR, times 1.10; 20 GB when there is none), or when OUTDIR
  exists; a watcher stops the dump if free disk falls under 3 GB, or at 03:45 local time, clear of
  the 04:15 local nightly dump (PM, 23 Dec: the fixed 20 GB floor refused a 6.6 GB dump with 17 GB
  free).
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
GB = 1024**3
MARGIN = 5 * GB  # free disk needed beyond the estimated dump to start (PM, 23 Dec)
STOP_BELOW = 3 * GB  # the watcher stops the dump under this much free disk
GROWTH = 1.10  # the estimate: the newest P3-final or nightly dump beside OUTDIR, plus 10%
NO_ESTIMATE = 20 * GB  # what starting needs when no earlier dump is there to measure
DUMPER = "provenance-p3-dump"


def log(**kw) -> None:
    print(json.dumps({"t": time.strftime("%H:%M:%S"), **kw}), flush=True)


def free_bytes(out: str) -> int:
    return shutil.disk_usage(os.path.dirname(os.path.abspath(out.rstrip("/")))).free


def _size(path: str) -> int:
    if os.path.isdir(path):
        return sum(os.path.getsize(os.path.join(d, f)) for d, _, fs in os.walk(path) for f in fs)
    return os.path.getsize(path)


def estimated_bytes(out: str) -> int | None:
    """The newest finished P3-final folder (with its manifest.json: an aborted one would give too
    low an estimate, F-071) or nightly dump beside OUTDIR, times GROWTH; None if none."""
    parent = os.path.dirname(os.path.abspath(out.rstrip("/")))
    found = [os.path.join(parent, n) for n in os.listdir(parent)
             if (n.startswith("p3final-")  # a finished one only: its manifest is written last
                 and os.path.isfile(os.path.join(parent, n, "manifest.json")))
             or (n.startswith("provenance-") and n.endswith(".dump"))] \
        if os.path.isdir(parent) else []  # fmt: skip
    if not found:
        return None
    newest = max(found, key=os.path.getmtime)
    return int(_size(newest) * GROWTH)


def needed_bytes(estimate: int | None) -> int:
    return NO_ESTIMATE if estimate is None else estimate + MARGIN


def refusal(out: str, free: int, estimate: int | None = None) -> str | None:
    """Why the dump must not start, or None."""
    if os.path.exists(out):
        return f"refusing: {out} exists"
    need = needed_bytes(estimate)
    if free < need:
        return (f"refusing: free disk {free / GB:.1f} GB, under the {need / GB:.1f} GB needed "
                f"(estimated dump {(estimate or 0) / GB:.1f} GB + 5 GB)" if estimate is not None
                else f"refusing: free disk {free / GB:.1f} GB, under 20 GB (no earlier dump "
                "to estimate from)")  # fmt: skip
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
            if free_bytes(out) < STOP_BELOW:
                why = f"free disk under 3 GB ({free_bytes(out) / GB:.1f} GB)"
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
    estimate = estimated_bytes(args.outdir)
    why = refusal(args.outdir, free_bytes(args.outdir), estimate)
    if why:
        print(why, file=sys.stderr)
        return 2
    if args.dry_run:
        print(json.dumps({"outdir": args.outdir, "image": IMAGE,
                          "free_gb": round(free_bytes(args.outdir) / GB, 1),
                          "estimated_dump_gb": round((estimate or 0) / GB, 1),
                          "needed_gb": round(needed_bytes(estimate) / GB, 1),
                          "schema-only tables": list(SCHEMA_ONLY)}, indent=1))  # fmt: skip
        return 0
    return take(args.outdir)


if __name__ == "__main__":
    sys.exit(main())
