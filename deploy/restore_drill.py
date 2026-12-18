#!/usr/bin/env python3
"""Restore drill (P4, PM 11 Dec): the newest nightly from the Storage Box, restored into a fresh
throwaway database, and the API served from it. It records the time of each step. Standard
library only; it needs docker and rsync.

  restore_drill.py --record drill.json                        # newest daily from STORAGE_BOX_TARGET
  restore_drill.py --dump FILE --record drill.json            # a dump already on disk
  restore_drill.py ... --app-dir DIR                          # the API from a checkout (local)
  restore_drill.py ... --api-image provenance:<tag>           # the API from the app image (server)
  restore_drill.py ... --env-file deploy/.env.prod           # the API's configuration

Steps:
1. rsync the newest daily dump into a work folder (skipped with --dump), and decrypt it with
   BACKUP_PASSPHRASE_FILE (a wrong passphrase fails the drill before any database starts).
2. A throwaway Postgres: the production-pinned image, with a random password, published on
   127.0.0.1 only and removed at the end with its volume.
3. pg_restore --jobs 4 --no-owner, timed.
4. Row counts of companies and filings, and the alembic version.
5. The API on that database (uvicorn on 127.0.0.1:8799): /healthz 200, /readyz "ready", and
   /v1/public/companies/<cik> 200 with a legal name.
5a. The keys still work (PM, 18 Dec): key hashes are sha256(API_KEY_PEPPER:key), so a database
   restored with another pepper locks every customer out. When the restored database holds active
   keys, the canary key (--canary-key-file: made once by the operator, root-only and offline;
   runbook 5.10) must authenticate through the restored API, or the drill fails. The key is sent as
   a header only, never printed or recorded.
6. The record: the dump, its size, the time of each step, the counts and the answers. Never the
   password.

Production's seccache volume is not part of a backup, so it is not part of a drill."""

from __future__ import annotations

import argparse
import json
import os
import secrets
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.request
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import backup_prod as bp  # noqa: E402

IMAGE = "pgvector/pgvector@sha256:484e838076e04939d27d3e176e91c86eea96236126023be8d3059761122e579f"
NAME = "provenance-drill-db"
API_PORT = 8799


def sh(cmd: list[str], **kw) -> subprocess.CompletedProcess:
    r = subprocess.run(cmd, capture_output=True, text=True, **kw)
    if r.returncode != 0:
        raise bp.Failed(f"{' '.join(cmd[:3])} exited {r.returncode}: {r.stderr.strip()[-400:]}")
    return r


def fetch(work: Path) -> Path:
    newest = bp.remote_names("daily")
    if not newest:
        raise bp.Failed("no daily dump on the Storage Box")
    bp.run([*bp.rsync_base(), bp.remote("daily") + newest[-1], str(work) + "/"])
    return work / newest[-1]


def read_env(paths: list[str] | None) -> dict[str, str]:
    """KEY=value lines of the given env files (the server's deploy/.env.prod), for the API's
    configuration (readyz checks it). Values are passed on, never printed or recorded."""
    out: dict[str, str] = {}
    for p in paths or []:
        for line in Path(p).read_text().splitlines():
            line = line.strip().removeprefix("export ")
            if line and not line.startswith("#") and "=" in line:
                k, v = line.split("=", 1)
                out[k.strip()] = v.strip().strip('"').strip("'")
    return out


def get(url: str, timeout: float = 10) -> tuple[int, dict]:
    try:
        with urllib.request.urlopen(url, timeout=timeout) as r:
            return r.status, json.loads(r.read() or b"{}")
    except urllib.error.HTTPError as e:
        return e.code, {}
    except OSError:
        return 0, {}


def canary_verdict(active_keys: int, status: int | None) -> tuple[bool, str]:
    """(ok, note) for the keys check: status is the canary's answer, None without a canary."""
    if active_keys == 0:
        return True, "no active keys in the restored database: nothing to verify"
    if status is None:
        return False, (f"{active_keys} active keys and no canary key given: the pepper cannot be "
                       "checked (--canary-key-file)")  # fmt: skip
    if status == 200:
        return True, "the canary key authenticated: the env's pepper verifies the restored keys"
    if status in (401, 403):
        return False, (f"the canary key was refused ({status}): API_KEY_PEPPER in the env does not "
                       "verify the restored keys, every customer key would fail")  # fmt: skip
    return False, f"the canary check got {status or 'no answer'} from the restored API"


def get_with_key(url: str, key: str, timeout: float = 10) -> int:
    req = urllib.request.Request(url, headers={"X-API-Key": key})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.status
    except urllib.error.HTTPError as e:
        return e.code
    except OSError:
        return 0


def drill(args) -> dict:
    out: dict = {"started": time.strftime("%Y-%m-%dT%H:%M:%S%z")}
    work = Path(tempfile.mkdtemp(prefix="provenance-drill-"))
    password = secrets.token_hex(16)
    api = None
    try:
        t = time.time()
        dump = Path(args.dump) if args.dump else fetch(work)
        out.update(dump=dump.name, dump_bytes=dump.stat().st_size,
                   fetch_s=round(time.time() - t, 1))  # fmt: skip
        if dump.name.endswith(".gpg"):  # what the box holds: decrypt first (PM, 11 Dec)
            t = time.time()
            dump = bp.decrypt(dump, work / dump.name.removesuffix(".gpg"))
            out["decrypt_s"] = round(time.time() - t, 1)
        sh(["docker", "rm", "-f", "-v", NAME])
        # the app image shares this container's network, so its port is published here
        ports = ["-p", f"127.0.0.1:{args.db_port}:5432"] + (
            ["-p", f"127.0.0.1:{API_PORT}:{API_PORT}"] if args.api_image else []
        )
        sh(["docker", "run", "-d", "--name", NAME, "-e", "POSTGRES_USER=provenance",
            "-e", f"POSTGRES_PASSWORD={password}", "-e", "POSTGRES_DB=provenance", *ports,
            "-v", f"{dump.parent}:/drill:ro", IMAGE])  # fmt: skip
        for _ in range(60):
            if subprocess.run(["docker", "exec", NAME, "pg_isready", "-U", "provenance"],
                              capture_output=True).returncode == 0:  # fmt: skip
                break
            time.sleep(1)
        time.sleep(2)  # the image restarts Postgres once after its first init
        sh(["docker", "exec", NAME, "pg_isready", "-U", "provenance", "-t", "30"])
        t = time.time()
        sh(["docker", "exec", NAME, "pg_restore", "-U", "provenance", "-d", "provenance",
            "--jobs", "4", "--no-owner", f"/drill/{dump.name}"])  # fmt: skip
        out["restore_s"] = round(time.time() - t, 1)
        q = ("select (select count(*) from companies), (select count(*) from filings), "
             "(select version_num from alembic_version)")  # fmt: skip
        c, f, v = sh(["docker", "exec", NAME, "psql", "-U", "provenance", "-d", "provenance",
                      "-Atc", q]).stdout.strip().split("|")  # fmt: skip
        out.update(companies=int(c), filings=int(f), alembic=v)

        t = time.time()
        log = open(work / "api.log", "w")  # noqa: SIM115 (closed with the work folder)
        local = f"postgresql+psycopg://provenance:{password}@127.0.0.1:{args.db_port}/provenance"
        env = {**read_env(args.env_file), "APP_ENV": "development",
               "ON_DEMAND_INGESTION_ENABLED": "false", "STATS_REFRESH_SECONDS": "0",
               "GRAPH_PREWARM_SHOWCASE": "false", "LLM_ENABLED": "false"}  # fmt: skip
        env.pop("DATABASE_URL", None)  # always the drill's database
        if args.api_image:  # on the server: the app image, in the database container's network
            inner = f"postgresql+psycopg://provenance:{password}@127.0.0.1:5432/provenance"
            cmd = ["docker", "run", "--rm", "--name", "provenance-drill-api",
                   "--network", f"container:{NAME}", "-e", f"DATABASE_URL={inner}"]  # fmt: skip
            for k, val in env.items():
                cmd += ["-e", f"{k}={val}"]
            cmd += [args.api_image, "uvicorn", "app.main:app", "--host", "0.0.0.0",
                    "--port", str(API_PORT)]  # fmt: skip
            api = subprocess.Popen(cmd, stdout=log, stderr=subprocess.STDOUT)
        else:  # locally: a clean checkout and this Python
            api = subprocess.Popen(
                [sys.executable, "-m", "uvicorn", "app.main:app", "--host", "127.0.0.1",
                 "--port", str(API_PORT)], cwd=args.app_dir,
                env={**os.environ, **env, "DATABASE_URL": local},
                stdout=log, stderr=subprocess.STDOUT)  # fmt: skip
        base = f"http://127.0.0.1:{API_PORT}"
        for _ in range(120):
            if get(base + "/healthz", 2)[0] == 200:
                break
            if api.poll() is not None:
                tail = (work / "api.log").read_text()[-600:].replace(password, "***")
                raise bp.Failed(f"the API exited {api.returncode} before serving: {tail}")
            time.sleep(1)
        out["api_up_s"] = round(time.time() - t, 1)
        out["healthz"] = get(base + "/healthz")[0]
        status, body = get(base + "/readyz")
        out["readyz"] = [status, body.get("status")]
        status, body = get(f"{base}/v1/public/companies/{args.cik}")
        out["company"] = [status, body.get("legal_name") or (body.get("company") or {}).get(
            "legal_name")]  # fmt: skip
        keys_q = "select count(*) from api_keys where is_active"
        active = int(sh(["docker", "exec", NAME, "psql", "-U", "provenance", "-d", "provenance",
                         "-Atc", keys_q]).stdout.strip())  # fmt: skip
        status = None
        if args.canary_key_file:
            key = Path(args.canary_key_file).read_text().strip()
            status = get_with_key(f"{base}/v1/companies/search?q=apple&limit=1", key)
            del key
        keys_ok, note = canary_verdict(active, status)
        out["keys"] = {"active": active, "canary_status": status, "ok": keys_ok, "note": note}
        out["ok"] = (out["healthz"] == 200 and out["readyz"] == [200, "ready"]
                     and out["company"][0] == 200 and bool(out["company"][1])
                     and keys_ok)  # fmt: skip
        return out
    finally:
        if api is not None:
            api.terminate()
            try:
                api.wait(timeout=20)
            except subprocess.TimeoutExpired:
                api.kill()
        try:
            subprocess.run(["docker", "rm", "-f", "-v", NAME], capture_output=True)
        except OSError:
            pass
        shutil.rmtree(work, ignore_errors=True)
        out["finished"] = time.strftime("%Y-%m-%dT%H:%M:%S%z")


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--dump", help="a dump on disk instead of the newest daily on the box")
    ap.add_argument("--app-dir", default=str(HERE.parent), help="the checkout to serve from")
    ap.add_argument("--api-image", help="serve from this app image instead (the server)")
    ap.add_argument(
        "--env-file",
        action="append",
        help="the API's configuration (deploy/.env.prod on the server); repeatable",
    )
    ap.add_argument("--cik", default="0000320193")
    ap.add_argument("--db-port", type=int, default=5439)
    ap.add_argument("--record", help="write the drill's record (JSON) here")
    ap.add_argument("--canary-key-file",
                    help="the canary key's file (root-only; runbook 5.10)")  # fmt: skip
    args = ap.parse_args()
    try:
        out = drill(args)
    except bp.Failed as exc:
        bp.say(f"restore drill FAILED: {exc}")
        return 1
    if args.record:
        Path(args.record).write_text(json.dumps(out, indent=1))
    bp.say(f"restore drill {'ok' if out['ok'] else 'FAILED'}: {json.dumps(out)}")
    return 0 if out["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
