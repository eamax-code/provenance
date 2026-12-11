#!/usr/bin/env python3
"""Compare a restored database with the P3 dump's manifest (P7, docs/deploy-checklist.md).
Standard library only; it runs on the server from /opt/provenance.

  python3 deploy/verify_restore.py /srv/p3/manifest.json --record verify.json

Every table with data must hold exactly the manifest's row count, every schema-only table
(user and operational tables production starts without) must be empty, and alembic_version must
equal the manifest's. The counts come from one psql call in the db container (docker compose
exec, local socket: no password is typed or logged). Exit 0 when all match, 1 otherwise."""

from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys

TABLE = re.compile(r"[a-z_][a-z0-9_]*")
COMPOSE = ["docker", "compose", "-f", "deploy/compose.prod.yml", "--env-file", "deploy/.env.prod"]


def compose_psql(compose: list[str]):
    user, db = os.environ.get("POSTGRES_USER"), os.environ.get("POSTGRES_DB")
    if not user or not db:
        raise SystemExit("POSTGRES_USER and POSTGRES_DB must be set (source deploy/.env.prod)")

    def run(sql: str) -> str:
        cmd = [*compose, "exec", "-T", "db", "psql", "-U", user, "-d", db, "-At", "-v",
               "ON_ERROR_STOP=1", "-c", sql]  # fmt: skip
        return subprocess.run(cmd, check=True, capture_output=True, text=True).stdout

    return run


def verify(manifest: dict, psql) -> dict:
    expected: dict[str, int] = manifest["row_counts"]
    empty = set(manifest.get("schema_only_tables") or [])
    for t in expected:
        if not TABLE.fullmatch(t):
            raise ValueError(f"unexpected table name in the manifest: {t!r}")
    sql = " union all ".join(f"select '{t}', count(*) from \"{t}\"" for t in sorted(expected))
    found = {}
    for line in psql(sql).splitlines():
        if "|" in line:
            name, n = line.rsplit("|", 1)
            found[name] = int(n)
    problems = []
    for t in sorted(expected):
        if t not in found:
            problems.append(f"{t}: missing")
        elif t in empty:
            if found[t]:
                problems.append(f"{t}: {found[t]} rows, schema-only (expected empty)")
        elif found[t] != expected[t]:
            problems.append(f"{t}: {found[t]}, manifest {expected[t]}")
    alembic = psql("select version_num from alembic_version").strip()
    if alembic != manifest["alembic"]:
        problems.append(f"alembic {alembic}, manifest {manifest['alembic']}")
    return {"ok": not problems, "problems": problems, "tables": len(found), "alembic": alembic,
            "rows": sum(n for t, n in found.items() if t not in empty)}  # fmt: skip


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("manifest")
    ap.add_argument("--record", help="write the result as JSON here")
    ap.add_argument(
        "--compose",
        default=" ".join(COMPOSE),
        help="the docker compose command for the stack (default: production)",
    )
    args = ap.parse_args(argv)
    with open(args.manifest, encoding="utf-8") as fh:
        manifest = json.load(fh)
    result = verify(manifest, compose_psql(args.compose.split()))
    if args.record:
        with open(args.record, "w", encoding="utf-8") as fh:
            json.dump(result, fh, indent=1)
    for p in result["problems"]:
        print("DIFFERS", p)
    print(f"{'ok' if result['ok'] else 'FAILED'}: {result['tables']} tables, {result['rows']:,} "
          f"rows, alembic {result['alembic']}")  # fmt: skip
    return 0 if result["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
