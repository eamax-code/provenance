#!/usr/bin/env python
"""P2 (PM, 10 Dec): load local staging with a subset of the local database: the showcase companies
(PUBLIC_SHOWCASE_CIKS) and every row they touch, small reference tables whole, user and
operational tables empty (as production starts). Then compare row counts per showcase company,
local against staging, for every table with a company column.

  python scripts/staging_subset.py load    # staging must be migrated to the same head, and empty
  python scripts/staging_subset.py counts  # per-company counts, local vs staging (JSON)

The showcase CIKs go into the SQL as a checked literal list (ten digits each).
Both databases are reached through `docker exec` (the staging db publishes no port): LOCAL_PG and
STAGING_PG name the containers, PGUSER and PGDATABASE the role and database in each. The copy
runs with session_replication_role=replica (no foreign-key triggers), in staging's column order.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import time

LOCAL = os.environ.get("LOCAL_PG", "provenance-local-pg")
STAGING = os.environ.get("STAGING_PG", "provenance-staging-db-1")
LOCAL_DB = os.environ.get("LOCAL_DB", "provenance")
STAGING_DB = os.environ.get("STAGING_DB", "provenance")

# copied whole: small reference tables the pages and joins need
WHOLE = {
    "companies",
    "mart_company",
    "company_aliases",
    "issuer_cusips",
    "filings_13f",
    "nport_funds",
    "thirteenf_filing_scale",
    "thirteenf_issuer_names",
    "thirteenf_security_stats",
    "fx_rates",
    "gleif_relationships",
    "gleif_names",
    "gleif_exceptions",
    "gleif_entities",
    "subsidiary_leis",
    "issuers",
    "listed_instruments",
    "filing_entities",
    "named_successors",
    "ftd_files",
    "listing_events",
    "nonprofit_source_files",
    "registrant_successions",
    "market_source_files",
    "markets",
    "insider_datasets",
    "nport_files",
    "lei_overrides",
    "issuer_cusip_rejects",
    "mart_filing_activity",
    "company_lei",
    "universe_members",
}
# empty, as production starts: users, keys, usage and operational state
EMPTY = {
    "api_usage",
    "api_keys",
    "accounts",
    "account_sessions",
    "sign_in_tokens",
    "watchlists",
    "watchlist_companies",
    "company_watches",
    "listing_watches",
    "type_watches",
    "notification_deliveries",
    "key_requests",
    "chat_sessions",
    "chat_messages",
    "audit_events",
    "rate_limit_counters",
    "data_quality_snapshots",
    "ingestion_runs",
    "alembic_version",  # set by the staging migrations
}
S = "__CIKS__"  # the showcase CIKs, as a literal list (psql does not expand variables in \copy)
NP = ("(select np_key from nonprofits where ein in (select ein from companies "
      f"where cik in {S} and ein is not null))")  # fmt: skip
# every other table: the rows a showcase company touches
WHERE = {
    "insider_transactions": f"issuer_cik in {S}",
    "insider_filings": f"issuer_cik in {S}",
    "insider_form4_groups": f"issuer_cik in {S}",
    "form144_notices": f"issuer_cik in {S}",
    "thirteenf_activity": f"issuer_cik in {S}",
    "insider_filing_text": f"accession_number in (select accession_number from insider_filings "
                           f"where issuer_cik in {S})",
    "beneficial_owners": f"subject_cik in {S}",
    "schedule_13d_purposes": f"subject_cik in {S}",
    "holdings_13f": f"cusip in (select cusip from issuer_cusips where cik in {S})",
    "nonprofits": f"np_key in {NP}",
    "nonprofit_financials": f"np_key in {NP}",
    "nonprofit_grants": f"np_key in {NP}",
    "nonprofit_returns": f"np_key in {NP}",
    "nonprofit_status_events": f"np_key in {NP}",
    "nonprofit_comp_bands": f"np_key in {NP}",
    # the markers that say what data is loaded (the 13F quarter in force, statistics and FX
    # versions); job cursors, notification marks and full-database snapshots stay empty
    "job_state": "name in ('13f:loaded_through', 'thirteenf:stats_built_for', "
    "'thirteenf:stats_version', 'fx:h10', 'insider_form4_groups')",
}  # fmt: skip


def psql(container: str, db: str, *commands: str, stdin=None, stdout=None, ciks: str = ""):
    args = ["docker", "exec", "-i", container, "psql", "-U", "provenance", "-d", db, "-X", "-q",
            "-v", "ON_ERROR_STOP=1", "-At"]  # fmt: skip
    for c in commands:
        args += ["-c", c.replace(S, cik_list(ciks)) if ciks else c]
    return subprocess.Popen(args, stdin=stdin, stdout=stdout or subprocess.PIPE)


def query(container: str, db: str, sql: str, ciks: str = "") -> list[str]:
    p = psql(container, db, sql, ciks=ciks)
    out, _ = p.communicate()
    if p.returncode:
        raise SystemExit(f"psql failed on {container}: {sql[:120]}")
    return [line for line in out.decode().splitlines() if line]


def cik_list(ciks: str) -> str:
    """('0000320193', ...): every CIK is ten digits, checked, so the literal is safe."""
    parts = ciks.split(",")
    if not all(len(c) == 10 and c.isdigit() for c in parts):
        raise SystemExit("a showcase CIK is not ten digits")
    return "(" + ", ".join(f"'{c}'" for c in parts) + ")"


def showcase() -> str:
    raw = os.environ.get("PUBLIC_SHOWCASE_CIKS", "")
    ciks = [c.strip().zfill(10) for c in raw.split(",") if c.strip()]
    if not ciks:
        raise SystemExit("PUBLIC_SHOWCASE_CIKS is empty")
    return ",".join(ciks)


def tables() -> list[str]:
    return query(STAGING, STAGING_DB, "select tablename from pg_tables where schemaname='public' "
                                      "order by tablename")  # fmt: skip


def columns(table: str) -> list[str]:
    return query(
        STAGING,
        STAGING_DB,
        "select column_name from information_schema.columns where "
        f"table_schema='public' and table_name='{table}' and is_generated = 'NEVER' "
        "order by ordinal_position",  # a generated column is computed, never copied
    )


def has(table: str, col: str) -> bool:
    return col in columns(table)


def rule(table: str) -> str | None:
    """The WHERE clause for a table, "" for whole, None for empty."""
    if table in EMPTY:
        return None
    if table in WHOLE:
        return ""
    if table in WHERE:
        return WHERE[table]
    if has(table, "cik"):
        return f"cik in {S}"
    return ""  # no company column and not listed: small, copied whole (reported)


def load() -> dict:
    if STAGING == LOCAL:  # load empties staging tables: never the local database
        raise SystemExit("STAGING_PG names the local container")
    ciks = showcase()
    report, t0 = {}, time.time()
    for t in tables():
        where = rule(t)
        if where is None:
            report[t] = "empty"
            continue
        cols = ", ".join(f'"{c}"' for c in columns(t))
        sel = f"select {cols} from {t}" + (f" where {where}" if where else "")
        src = psql(LOCAL, LOCAL_DB, f"\\copy ({sel}) to stdout", ciks=ciks)
        # staging only: emptied first (delete, not truncate: no cascade into tables already
        # loaded), so a load that stopped part-way can be run again
        dst = psql(STAGING, STAGING_DB, "set session_replication_role = replica",
                   f"delete from {t}", f"\\copy {t} ({cols}) from stdin",
                   stdin=src.stdout)  # fmt: skip
        src.stdout.close()
        dst.communicate()
        src.wait()
        if src.returncode or dst.returncode:
            raise SystemExit(f"copy failed: {t}")
        n = query(STAGING, STAGING_DB, f"select count(*) from {t}")[0]
        report[t] = {"rows": int(n), "rule": "whole" if where == "" else where[:60]}
        print(json.dumps({"table": t, **report[t]}), flush=True)
    # sequences after an explicit-id copy
    for seq, table, col in [r.split("|") for r in query(STAGING, STAGING_DB, (
            "select s.relname, t.relname, a.attname from pg_class s join pg_depend d on "
            "d.objid = s.oid join pg_class t on t.oid = d.refobjid join pg_attribute a on "
            "a.attrelid = t.oid and a.attnum = d.refobjsubid where s.relkind = 'S'"))]:  # fmt: skip
        query(STAGING, STAGING_DB, f"select setval('{seq}', coalesce((select max({col}) from "
                                   f"{table}), 1))")  # fmt: skip
    return {"tables": report, "seconds": round(time.time() - t0)}


def counts() -> dict:
    ciks = showcase()
    out = {}
    for t in tables():
        col = next((c for c in ("cik", "issuer_cik", "subject_cik") if has(t, c)), None)
        if col is None or rule(t) is None:
            continue
        sql = f"select {col}, count(*) from {t} where {col} in {S} group by 1 order by 1"
        a = dict(r.split("|") for r in query(LOCAL, LOCAL_DB, sql, ciks=ciks))
        b = dict(r.split("|") for r in query(STAGING, STAGING_DB, sql, ciks=ciks))
        diff = {k: (a.get(k), b.get(k)) for k in set(a) | set(b) if a.get(k) != b.get(k)}
        out[t] = {"column": col, "companies": len(a), "rows": sum(map(int, a.values())),
                  "differ": diff}  # fmt: skip
    return {"tables": out, "all_equal": all(not v["differ"] for v in out.values())}


if __name__ == "__main__":
    cmd = sys.argv[1] if len(sys.argv) > 1 else ""
    if cmd == "load":
        print(json.dumps(load()))
    elif cmd == "counts":
        print(json.dumps(counts(), indent=1))
    else:
        raise SystemExit(__doc__)
