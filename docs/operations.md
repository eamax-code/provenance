# Operations

## Topology

One API process (`uvicorn app.main:app`), one poller (`python scripts/poll_sec.py`), one
PostgreSQL database. The poller takes a PostgreSQL advisory lock (`pg_try_advisory_lock`) so
duplicate concurrent runs skip themselves; cron with `--once` is also safe.

## Full coverage from SEC bulk archives

The SEC rebuilds `submissions.zip` and `companyfacts.zip` nightly
(`https://www.sec.gov/Archives/edgar/daily-index/bulkdata/submissions.zip`,
`https://www.sec.gov/Archives/edgar/daily-index/xbrl/companyfacts.zip`). `scripts/sec_bulk.py
--download` fetches both with the declared User-Agent (two requests; `If-Modified-Since` makes
re-runs cheap), and `--scope facts` ingests every XBRL filer through the normal pipeline via an
archive-backed client, so results are identical to the per-company API path. Scopes: `known`
(companies in the database), `facts` (every XBRL filer), `universe`, `ciks`. Each archive is over
a gigabyte and the database grows to tens of millions of fact rows at full coverage: check disk and
database plan first, start with `--limit`, and run `--dry-run` to see counts.

## Universe and bulk ingestion

`universe_members` holds every CIK the deployment keeps fresh: seeded from a file, the SEC
ticker file (`--seed-tickers --top N`), or automatically when someone creates a watch. Each
poller pass refreshes due members within `UNIVERSE_REQUEST_BUDGET_PER_RUN` SEC requests
(two per company plus one per history page), oldest-due and highest-priority first, so a
universe of 5,000 companies at 400 requests per 5-minute pass completes a full refresh in about
2 hours while staying far below SEC's 10 requests/second guidance. Failures back off
15 min, 30 min, ... up to 24 h and disable the member after `UNIVERSE_MAX_CONSECUTIVE_FAILURES`
(see `disabled_reason`). `scripts/bulk_ingest.py --status` shows how much is due.

## Configuration

See `.env.example`. `GET /readyz` returns 503 when not ready; with `X-Admin-Token` it lists
the configuration problems (never secret values), when:

- `SEC_USER_AGENT` lacks `contact=`;
- `API_KEY_PEPPER` / `WEBHOOK_SIGNING_SECRET` are missing or shorter than 16 chars;
- production uses SQLite or allows private webhook destinations.

### Secret rotation

- **API_KEY_PEPPER**: the hash of every key depends on it. Rotating invalidates all keys; issue
  new keys after rotation. Back up the pepper in the platform secret manager.
- **WEBHOOK_SIGNING_SECRET**: per-watch secrets are derived from it. Rotating invalidates every
  customer's webhook secret; customers must recreate watches. Rotate only with notice.
- **ADMIN_TOKEN**: rotate freely; it only protects `POST /v1/developer/api-keys`.

## Deployment (small pilot)

1. Provision managed PostgreSQL (enable automated backups) and set `DATABASE_URL`.
2. Set all secrets via the platform secret manager; never commit `.env`.
3. Run `alembic upgrade head` as a release step (the Compose `migrate` service does this).
4. Start the API with 2 workers (`uvicorn --workers 2`) behind HTTPS; health check `GET /healthz`, readiness
   `GET /readyz`. One worker is too tight once full-text search is in the mix (R-2 for Q-01 below).
5. Run the poller as a separate process or a cron job: `python scripts/poll_sec.py --once` every
   `INGESTION_POLL_INTERVAL_SECONDS`.
6. Create the first API key: `python scripts/create_api_key.py you@example.com --plan builder`.

The Dockerfile serves the API by default; override the command for the poller.

**Design prototypes never deploy.** `site/poc/` is in `.dockerignore`, so it is never in the
image (`COPY site` leaves it out), and with `APP_ENV=production` the app answers `/poc/...` with
404 even if the files were present; `robots.txt` disallows `/poc/` and the sitemap never lists
it. Tests: `test_production_hides_the_prototypes_and_sends_hsts` and
`test_the_prototypes_never_reach_the_deploy_image`.

**Migrations before code.** Apply migrations (`alembic upgrade head`) before any process starts
or restarts on new code: the API, the poller, the hourly tracker (launchd
`com.eamax.provenance.track-filings`), chains and loaders all import whatever code is on disk
when they start. Every job entry point (`scripts/_bootstrap.py`) and `/readyz` compare the
database's alembic revision with the code's head and refuse to start ("schema behind code: run
alembic upgrade head", exit 2; `/readyz` 503 with a `schema` field) instead of failing once per
company. Create-table-only migrations are safe to apply while jobs run; a migration that alters
facts or companies waits until no pass holds their locks. When code that reads a new table is
merged locally, apply its migration in the same step.

## Ships with the next deploy

Applied locally, not yet on any deployed database. Apply in this order with `alembic upgrade
head`, before the new code starts:

| Revision | What | Notes |
|---|---|---|
| `d2e4f6a8b0c1` | Q-03: partial index on the transaction date of open-market insider lines (codes P and S) | `CREATE INDEX CONCURRENTLY` (PostgreSQL): does not block insider loads, takes a few minutes |
| `e3f5a7b9c1d2` | Q-02: `thirteenf_issuer_names` (issuer name as filed, per security and quarter) | create table |
| `f4a6b8c0d2e3` | Q-02: `thirteenf_security_stats`, `thirteenf_filing_scale`, `thirteenf_activity` | create tables |
| `a5b7c9d1e3f4` | Q-02: the majority class title on `thirteenf_security_stats` | adds a column to a table filled only by the batch |
| `b6c8d0e2f4a5` | Q-02: `thirteenf_reported_by` (the managers a 13F notice names) | create table |
| (no migration) | S-06: EPS `unit_doubtful` | after the deploy, `scripts/flag_eps_reconcile.py --dry-run --out found.jsonl`, then without `--dry-run`; the company ingest applies it from then on |
| (no migration) | S-08: mapping 1.6.0, `profit_loss` | after the deploy, `scripts/load_profit_loss.py --dry-run --out sample.jsonl`, then without `--dry-run`, then `--since-bulk`; the company ingest stores it from then on |
| (no migration) | M-01: IFRS beside US GAAP in one filing | after the deploy, `scripts/flag_filing_conflicts.py --dry-run --out found.jsonl`, then without `--dry-run`; the company ingest applies it from then on |
| `a1b3c5d7e9f2` | S-05: `companies.fiscal_year_offset` (fiscal-year naming as the company's latest 10-K words it) | adds a nullable column (null keeps today's end-year labels); then `scripts/set_fiscal_year_offsets.py --dry-run --fetch` (reads each candidate's latest 10-K or 20-F through SecClient into the document cache, stops on 403/429), then without `--dry-run`/`--fetch` (stores from the cache), then `scripts/build_marts.py` (the marts store fiscal years) |
| `c3d5e7f9a1b4` | S-07: `companies.fiscal_year_ends` | adds a nullable column (null keeps today's labels and columns); then `scripts/set_fiscal_year_ends.py --dry-run`, then without it, then `scripts/build_marts.py` (the marts store fiscal years) |
| `d4e6f8a0b2c5` | F-03f: `insider_transactions.plan_purchase` | adds a nullable column; then `scripts/flag_plan_purchases.py --dry-run`, then without it (data sets and cached XML, no SEC requests), then `scripts/correct_insider_activity.py --change f03f --no-add --write` (retracts the clusters and first buys that counted plan purchases; never deletes) |
| `e5f7a9b1c3d6` | F-03g: `insider_transactions.plan_inferred` | adds a nullable column; then `scripts/flag_plan_purchases.py` (sets it from the stored shares), then `scripts/correct_insider_activity.py --change f03g --no-add --write` |
| `f6a8b0c2d4e7` | Q-06: `fails_to_deliver`, `ftd_files` | creates two tables; then `scripts/load_fails_to_deliver.py --dry-run --out files.jsonl`, then without it (414 files through SecClient); the daily connections job takes new files after that |
| `a8c0e2f4b6d9` | Q-09: `filing_sections.filed_text`, `layout` | adds two nullable columns; then `scripts/locate_10k_sections.py --dry-run`, then without it (from the cached documents; no SEC requests); new 10-K reads set them |
| `b9d1f3a5c7e0` | D-01: `mart_company.periodic_active`, `last_periodic_date`, `last_periodic_form` | adds three columns (false until the marts run); then `scripts/build_marts.py` (or `marts.build_company_marts`, about 2 minutes) sets them. Apply with the code: until the build, the screen's default lists no company |
| `c1e3a5b7d9f2` | D-01b: `named_successors` | creates one table; then `scripts/find_named_successors.py --dry-run --out found.jsonl` (reads the stopped registrants' 8-Ks with Item 2.01 or 5.01 and the 8-K12B/8-K12G3s through SecClient, cached, stopping on 403/429), the 30-row check, then without `--dry-run`; run after the marts build (it reads `periodic_active`) |
| `d3f5b7c9e1a4` | Q-03e: partial index on `insider_filings (filing_date)` for 4/As | built concurrently, no data step |
| `c9e1f3a5b7d0` | P-01b: `cover_share_classes` (share classes on each latest 10-K/10-Q cover) | creates one table; then `SEC_MAX_REQUESTS_PER_SECOND=2 scripts/load_cover_classes.py --dry-run --out x.jsonl` (about 6,300 cover reports, about an hour, cached), the share_basis gate, then without `--dry-run` (from the cache); the daily connections job keeps it |
| `d0f2a4b6c8e1` | D-08: `filing_entities` (the registrant a combined filing's facts belong to) | creates one table, with the code that reads it; then `scripts/d08_recredit_combined.py --entities e.jsonl --record r.jsonl --dry-run`, the gate, the write, `scripts/build_marts.py`; rollback `--rollback r.jsonl` |
| `b8d0f2a4c6e9` | `issuer_cusip_rejects` (links taken out of issuer_cusips, with the reason) | creates one table; then `scripts/retract_cusips.py --dry-run`, then without it (moves placeholder CUSIP links and rebuilds the 13F statistics, about 3 minutes) |
| `a7c9e1b3d5f8` | Q-05: `nport_funds`, `nport_holdings`, `nport_files` (Form N-PORT) | creates three tables; then `scripts/load_nport.py --dry-run --out x.json`, the 30-holding XML gate, then without `--dry-run` (about 21 minutes for four quarters; 1.1 GB; stops before a quarter under 8 GiB free) |
| `f6c8e0a2b4d7` | Q-03g: `near_median`, `near_count` on `insider_form4_groups` (the price-outlier median, precomputed) | adds two nullable columns; then `scripts/build_insider_groups.py` (about 12 s with the medians). Until then, rows read the lines for the flag (same answers) |
| `e4a6c8b0d2f5` | Q-03f: `insider_form4_groups` (the insider screener's per-Form-4 groups) | creates one table; then `scripts/build_insider_groups.py` (about 3 s, 267,040 groups, 55 MB); `insiders.store` keeps it after that, and `flag_plan_purchases.py` rebuilds it. Until it is built, the screen reads the lines (same answers, slower) |
| `b2c4d6e8f0a3` | Q-07: `class_title` and `amendment_number` on `schedule_13d_purposes` | adds two nullable columns; run after `f0a2b4c6d8e1`'s load: `scripts/load_13d_purposes.py` again fills them from the cache |
| `f0a2b4c6d8e1` | Q-07: `schedule_13d_purposes` (Item 4 of structured 13Ds, as filed) | create table; then `scripts/load_13d_purposes.py --dry-run` (fetches into the document cache through SecClient, stops on 403/429), then without `--dry-run` (stores from the cache) |
| `e9f1a3b5c7d9` | Q-04: `dividend_facts` (dividends per share, the same columns as `financial_facts`) | create table; then `scripts/load_dividend_facts.py` (dry run, then write) and `--since-bulk` (companies ingested since the bulk file, from the cache) |
| `d8e0f2a4b6c7` | F-03d: `insider_filing_text` (signatures, remarks and footnotes of forms with an entity owner) | create table; then `scripts/load_insider_filing_text.py` (dry run, then write) and `scripts/fill_insider_filing_text.py` (forms read as filed, from the document cache), then `scripts/correct_insider_activity.py --change f03d` and `--change f03b` (dry run, then `--write`) |
| `c7d9e1f3a5b6` | F-03c: `status`, `retracted_at`, `retraction_reason`, `corrected_at`, `previous_values` on `insider_activity` | adds columns (status defaults to active); then `scripts/correct_insider_activity.py` (dry run, then `--write`) |

Then the Q-02 data, each from the repo root: `scripts/load_13f_names.py`,
`scripts/load_13f_reported_by.py`, then the managers' statistics batch
`scripts/build_13f_stats.py`. Until the batch has run, the managers' portfolio and activity
responses carry a note that the statistics lag the holdings.

**The 13F batch is part of every 13F load (2026-11-25).** `scripts/load_13f.py` (every mode that
writes holdings or CUSIP links: data sets, schedules, `--deep`, `--name-rule`,
`--remove-reviewed --apply`) and `scripts/load_13f_edgar.py` end with
`fund_managers.after_load`, which rebuilds the statistics for every fully loaded quarter and
records what they were built from (the holdings version and the CUSIP map). If the batch fails
the load exits 1 with "13F loaded, but the managers' statistics batch failed: run
scripts/build_13f_stats.py"; rerun that script. Any change of holdings or links not followed by
the batch makes the portfolio and activity responses say so (checked once a minute per process).
A test fails when a script that writes 13F holdings or links does not call the batch.

## Backups and recovery

Backups live outside the database host's disk. On 2026-11-20 Docker Desktop's disk image was
lost with the local database in it; the only copy was a hand-made dump from 15 days earlier.

- **Dump:** `scripts/backup_db.sh` writes `provenance-<UTC stamp>.dump` (`pg_dump -Fc`), checks
  that `pg_restore --list` can read it, then keeps the newest `KEEP` (default 3). With
  `PG_CONTAINER` set it dumps through `docker exec`; otherwise it uses `DATABASE_URL`.
  About 75 seconds and 1.4 GB for the local database (November 2026).
- **Local schedule:** launchd job `com.eamax.provenance.backup-db` runs
  `~/.config/provenance/backup-db.sh` daily at 04:15 into `apps/provenance-backups/` (log
  `~/Library/Logs/provenance-backup-db.log`). The repository copy is
  `scripts/launchd/backup-db.sh`; install with
  `cp scripts/launchd/backup-db.sh ~/.config/provenance/backup-db.sh`. Remove with
  `launchctl bootout gui/$(id -u)/com.eamax.provenance.backup-db`.
- **Local pruning:** a launchd job may write and remove a file in `~/Documents` by its path but may
  not list the folder ("Operation not permitted"). The old glob prune therefore never matched
  ("no matches found" in the log) and removed nothing, so dumps piled up. Since 10 Dec 2026 the job
  records each dump it writes in `~/.config/provenance/backup-dumps.txt` and removes the oldest
  beyond `KEEP=3` by that recorded path. Hand-made dumps (`pre-*.dump` and any other name) are
  never recorded and never removed. Test: `tests/unit/test_backup_prune.py`, which uses an
  unreadable folder to stand in for launchd.
- **Production:** nightly dump to object storage with 14-day retention, plus the provider's
  snapshots; one restore drill before launch (launch plan I-06).

### Restore

```bash
# 1. an empty database (local: a fresh container on a named volume)
docker run -d --name provenance-local-pg --restart unless-stopped -e POSTGRES_USER=provenance \
  -e POSTGRES_PASSWORD=... -e POSTGRES_DB=provenance -p 127.0.0.1:5433:5432 \
  -v provenance-local-pgdata-v2:/var/lib/postgresql/data pgvector/pgvector:pg16
docker exec provenance-local-pg psql -U provenance -c "create database provenance_test"
# 2. restore (about 75 s locally; add -j 4 when restoring from a file on the host)
docker exec -i provenance-local-pg pg_restore -U provenance -d provenance --no-owner \
  < ../provenance-backups/provenance-<stamp>.dump
# 3. schema to head, then catch up on what was filed since the dump
alembic upgrade head
python scripts/sec_bulk.py --download && python scripts/sec_bulk.py --scope facts
python scripts/ingest_connections.py --insider-quarters 20 && python scripts/ingest_connections.py --showcase
python scripts/track_filings.py --days 7
python scripts/build_marts.py
```

Check afterwards: `alembic current` reports head, `/readyz` is ready, and the status page shows
filings from today. Everything except accounts, API keys, watches, deliveries and usage can be
rebuilt from public sources; the `.sec_cache` directory is disposable.

## Test gate

Before every commit, the full suite runs on a clean export of HEAD plus the files being landed.
Other sessions' uncommitted edits are left out. It runs in a clean environment, with no network,
on **PostgreSQL**: production's database, so every dialect branch (LATERAL, DISTINCT ON, arrays,
JSONB, pg_trgm, pgvector, ON CONFLICT, the response caches keyed on PostgreSQL's write counters)
is tested before it lands. Since 11 Dec 2026 (O-1: a LATERAL query with a broken alias passed the
SQLite suite, which never reaches the PostgreSQL branch).

```sh
GATE_ID=mychange scripts/gate/run_pg_gate.sh path/one.py path/two.md   # the files being landed
GATE_ID=mychange scripts/gate/commit_stage.sh list.txt message.txt    # list: one path per line
```

- `scripts/gate/run_pg_gate.sh` runs the suite on a clean export of HEAD with the listed files laid
  over it, on PostgreSQL (`$TEST_DATABASE_URL`, or `provenance_test` next to `DATABASE_URL` from
  `$PROVENANCE_ENV_FILE`). A pass writes a stamp: `db=postgresql`, HEAD, and each file's blob hash
  (`~/.cache/provenance-gate/stamp.ID`).
  First, the listed `.py` files must pass `ruff format --check` and `ruff check` (the repo's
  settings, in the export); otherwise no stamp and exit 1 before the suite runs (PM, 14 Dec: an
  unformatted landing copy passed the suite and then conflicted in commit_stage). Check landing
  copies (`PATH=SRC`) before the gate, not only the working tree.
- `scripts/gate/commit_stage.sh` commits only with that stamp: PostgreSQL, the current HEAD, every
  landed file byte for byte. It stages only the listed paths and keeps other edits in the working
  copy (a 3-way merge; a conflict stops before the commit). Everyone who lands code uses it.

- `provenance_test` is a database on the local PostgreSQL whose name contains "test": the suite
  drops and recreates every table in it. Never point it anywhere else; never print the URL.
- Two suites on it queue rather than clash (a session-wide advisory lock in tests/conftest.py).
- About 11 minutes on this Mac (11 Dec: 1,604 tests in 674 s at load 6-11), against about 6 on
  SQLite. SQLite stays available (`TEST_DATABASE_URL=`) for a quick local run, never as the gate.
- The gate passes on pytest's exit code, and its summary is reported as is (passed, skipped).
- PATH carries the tools the backup tests drive: rsync and zsh (in /usr/bin on macOS) and gpg
  (/opt/homebrew/bin on this Mac; /usr/bin on Linux). Without gpg or rsync,
  tests/unit/test_backup_prod.py fails rather than skips. A test that skips in the gate
  protects nothing: encryption could regress and still land green (11 Dec).
  `PROVENANCE_ALLOW_NO_GPG=1` skips them knowingly, never in the gate.
- Baseline on 11 Dec 2026, on PostgreSQL: 3 skipped (live-SEC and live-LLM tests). The four
  PostgreSQL-only tests run; on SQLite they skip (7 skipped there). The first PostgreSQL run
  found one test that read a write back at once through the response cache, which only caches on
  PostgreSQL (test_a_retracted_cluster_event_marks_no_row; the cache's 30 s recheck is by design).
  The second found the schema guard's test leaving `alembic_version` behind (not a model, so
  `drop_all` never removed it), which failed the next run; the engine fixture now drops it.

## Filing sections: fetch retry

Readers that store a filing's text (officer changes from 8-K items 5.02 and 5.07, earnings
releases from EX-99.1, prospectuses) keep one row per section in `filing_sections`. A failed
fetch used to count as read forever. Since 13 Dec (app/services/section_fetch.py):

- A `fetch_failed` row is fetched again after 1, 2, 4, 8, 16 and 32 hours (doubling, at most
  7 days apart), in place. `fetch_attempts` counts the failures.
- After 6 failures, or at once when SEC answers 404 or 410, the row becomes `fetch_exhausted`
  and is never fetched again. The daily operator alert (`sections_exhausted`) counts them, by
  item and for the last 24 hours.
- Not the filing's failure, so not counted and nothing stored: our own SEC halt, SEC
  unavailable for everyone (5xx after retries) and our request rate (429, 403). The next normal
  run fetches the filing. A timeout (408 or a network error), another 4xx or a parse error is
  counted.
- To look again at an exhausted section (a document SEC has since restored), set its status
  back to `fetch_failed` and `fetch_attempts` to 0; the next run reads it.

## Browser caching of the site

The site's files are not fingerprinted, so the server sends `Cache-Control: no-cache` for pages,
scripts, styles, JSON (`/plans.json`), text (`/llms.txt`) and images: the browser keeps them but
asks each time, and an unchanged file costs a 304 by its ETag. A deploy therefore shows at once,
and a page never runs a cached script against a changed API (14 Dec: a cached `home-live.js` ran
against a changed `plans.json` and showed the old cards). Long caching only where a URL never
changes: `site/vendor/<name>-<version>/` a year, `immutable` (a test keeps every vendored folder
version-named; a new version is a new folder); the fonts a week. API responses set their own.

An error (4xx or 5xx) is never cached long, whatever the path: a 404 kept a year would outlive
the file being added.

**HEAD** is answered as the GET it stands for, without the body (`app/core/head_as_get.py`):
uptime monitors and link checkers send HEAD. It runs through every GET rule, so a keyed HEAD
counts against the key's rate limit, monthly quota and usage like a GET (tested). A HEAD on
`/v1/events/stream` stays open as its GET does, under the same per-key stream limit.

## Generated files: never copy them into the shared tree

The working tree is shared: other sessions' uncommitted work and held tickets live in it. A
generated or landing copy copied over a file erases whatever else that file held. It happened
twice: AV-17's schema block on 11 Dec, and a peer's site/index.html hunks on 13 Dec (a
regenerated home page copied in from a clean export). Mechanical rules since 13 Dec:

- Every generator that writes into the tree (`sync_plans`, `gen_llms`, `gen_sdks`,
  `sync_site_shell`, `build_base_css`, `gen_openapi_examples`) writes through
  `scripts/_generated.py`. In a git working tree it refuses a target whose working copy differs
  from HEAD (exit 3, nothing written). `--out DIR` writes the same paths under DIR instead.
  `--allow-dirty` overwrites knowingly: for a read-modify-write generator like `sync_site_shell`
  over pages you are editing yourself. A clean export (not a git tree) is written as before.
- Generated files reach the working copy only through `scripts/gate/land_generated.sh EXPORT
  PATH...`: a 3-way merge (base HEAD, ours the working copy, theirs EXPORT/PATH). Other hunks
  survive; a conflict stops it before anything is written.
- To commit them, list `PATH=EXPORT/PATH` for `scripts/gate/commit_stage.sh`, which commits the
  export's copy and merges the working copy the same way.

## Long-running jobs: run them detached

The review server (:8771), SEC reader passes and long gates run detached from the terminal or
agent session that starts them. On 8 Dec 2026 a session ended and killed all three, and nothing
moved for 44 hours. `scripts/detach.sh` starts a job in its own session and process group
(`os.setsid`) under `nohup`. It writes `LOGDIR/NAME.log` and `LOGDIR/NAME.pid`, refuses to start
when the PID file names a live process, and prints the PID and the process group.

```sh
L=../provenance-review/$(date -u +%F)   # logs and PID files next to the day's records
set -a; source ~/.config/provenance/local.env; set +a   # the job inherits this environment
scripts/detach.sh srv8771 $L --cwd /path/to/export-tree -- \
  .venv/bin/uvicorn app.main:app --host 127.0.0.1 --port 8771
ps -o pid,ppid,pgid -p "$(cat $L/srv8771.pid)"   # its own pgid (= its pid), parent 1
kill -- -"$(cat $L/srv8771.pid)"                  # stop it and anything it started
```

- The review server runs from an export of the commit it serves (`git archive <commit>`), with
  `APP_ENV=development LLM_ENABLED=true ON_DEMAND_INGESTION_ENABLED=false STATS_REFRESH_SECONDS=0
  PUBLIC_RATE_LIMIT_PER_MINUTE=3000 DEMO_RATE_LIMIT_PER_MINUTE=1000 DEMO_REQUESTS_PER_DAY=50000`
  and the showcase CIK list sourced.
- A reader pass is started the same way (one SEC reader at a time). Its `--out` record resumes
  where it stopped. Pass an explicit `--since`/`--until` when resuming, so `--days` does not move
  the window.
- Before saying a job is running, check `ps -o pgid` shows its own process group.
- **Keep the machine awake: `--awake`.** This Mac idle-sleeps after a minute (pmset `sleep 1`,
  the owner's setting): on 23 Dec a detached SEC re-read stalled about 15 minutes at a time, 48 of
  its first 56 minutes, and each wake broke its connection. Every long job (gates, reader passes,
  rebuilds, `VACUUM FULL`, the leadership dry run and refresh, P3-final) starts with
  `scripts/detach.sh NAME $L --awake -- ...`, which runs it under `caffeinate -i -s` until it
  ends; for a job started otherwise, `caffeinate -i -s -w <pid> &`. Nothing changes pmset (PM).

## Monitoring

Structured JSON logs (one line per event) include `request_id`, route template, status,
duration, SEC request status/retries/duration, ingestion counts, and webhook outcomes. Suggested
alerts for the pilot:

- `ingestion_runs.status = failed` twice in a row.
- Any watched company with `last_successful_fetch_at` older than 2 x poll interval.
- `notification_deliveries` with `status in (pending, retrying)` older than 1 hour.
- API 5xx rate above 1%.

Metrics to track (from the database): companies/filings/facts counts, duplicate-filing rate
(should be zero: run ingestion twice and compare counts), share of facts with `partial` or
`ambiguous_mapping`, webhook success rate and retry counts, requests per key, export rows/bytes.

## Rate limiting

Per-key, per-IP and demo-key limits are fixed windows counted in PostgreSQL
(`rate_limit_counters`, one atomic upsert per check), so any number of API replicas share them.
`RATE_LIMIT_STORE` is `auto` by default (the database on PostgreSQL, memory on SQLite); `memory`
keeps counters per process, `database` forces the table.

If the database cannot be reached, each replica falls back to its own in-memory counter and logs
`rate-limit store unavailable` (at most once a minute): limits then hold per replica (effective
limit = replicas x limit) instead of failing requests. Finished windows are deleted by the daily
retention purge.

The demo key's limits are per client address: `DEMO_RATE_LIMIT_PER_MINUTE` (built-in 60) and
`DEMO_REQUESTS_PER_DAY` (built-in 1,500), raised from 20 and 300 on 15 Dec: a company page sends
about 6 demo requests, so a keyless visitor got 3-4 pages a minute and about 50 a day, less behind
an office's shared address. All demo callers together stay under 1,200 a minute, and a demo page
returns at most 10 rows.

`/v1/stats` has its own per-address limit, `STATS_RATE_LIMIT_PER_MINUTE` (built-in 120; it was
30 until 11 Dec). Every page's shell reads it, and browsers keep the answer 60 s
(`Cache-Control: public, max-age=60`, the same minute as the server's snapshot), so one reader asks
at most about once a minute; 120 leaves room for many readers behind one address (an office, a
mobile carrier's NAT). A test harness that opens each page in a fresh browser has no cache and
asks every time: its gate server raises the limit (scripts/ui_checks/serve_gate.sh), production
does not.

## International listings job

The poller runs the listings job once per UTC day after `MARKETS_DAILY_HOUR_UTC` (or a
platform cron runs `python scripts/ingest_markets.py --all`; see docs/deployment.md). It processes the last `MARKETS_FIRDS_DAYS_BACK` days of delta files per register
(each delta part is 10-100 MB zipped; parsing streams the XML and keeps only covered venues and
share CFI codes), then enriches up to `MARKETS_GLEIF_LOOKUPS_PER_RUN` issuers from GLEIF. Files
already processed are skipped (`market_source_files`). Run `--source esma_firds --full` once
to seed the equities universe from the weekly full file. Event counts appear in the quality
snapshot and `/v1/stats.listings`.

## Quality snapshots and reports

Every poller pass and every standalone bulk-ingest run ends by writing a row to
`data_quality_snapshots`: companies known/ingested/stale, filings and acceptance-timestamp
coverage, duplicate filings (expected 0), facts by quality status and provenance completeness,
delivery backlog and 24h outcomes, universe active/due/disabled, and the median and 95th
percentile seconds from first detection to processing for filings processed in the last 24 hours
(`latency` in `/v1/stats.quality_snapshot`). `ingestion_runs` also records SEC request totals,
retries, errors, 304 cache hits and cumulative duration per run, and `sec_by_endpoint`: responses
by endpoint and status (`{"submissions 200": 41, "archives 404": 1, "companyfacts network": 2}`).

- `python scripts/quality_report.py [--take]` prints the latest snapshot and a trend.
- `/v1/stats` exposes the latest snapshot as `quality_snapshot`.

Alert on: `facts_ambiguous / facts_total` rising, `companies_stale > 0` for two snapshots,
`oldest_pending_age_seconds > 3600`, `duplicate_filings > 0`, `sec_errors` growing run to run,
`detect_to_process_p95_s` above the poll interval plus a few minutes, and any `429` or `403` in
`sec_by_endpoint` (the SEC is throttling or refusing this User-Agent).

## Retention jobs

The poller runs the purge once per UTC day (`RETENTION_ENABLED`, default true), on every host:
it deletes `api_usage` older than `USAGE_RETENTION_DAYS`, delivered/failed
`notification_deliveries` older than `DELIVERY_RETENTION_DAYS` (pending or retrying deliveries
are never purged) and rate-limit windows older than two days. `python scripts/retention.py` runs
the same purge by hand.

## Alerts

Set `ALERT_WEBHOOK_URL` to a Slack or Discord incoming webhook and the poller posts a message when
a condition starts, again every `ALERT_REPEAT_SECONDS` (default an hour) while it lasts, and at
once if it returns after clearing:

- the last two SEC poll runs failed;
- a webhook or email delivery has waited more than an hour;
- the 95th percentile from detection to processing exceeds the poll interval plus 10 minutes;
- duplicate filings were recorded;
- the disk is 80% full (P5);
- a periodic report was filed more than 120 days before its period ends (the market calendar's
  deadline query bound);
- in production with `LLM_ENABLED=false`: officer changes from new 8-K item 5.02 filings are not
  extracted. This one is said once a day, since it holds by choice (see "Chat and the language
  model in production" below).

Without the URL the same conditions are logged as `alert` warnings. API 5xx rates and host health
come from the platform's own monitoring (Fly or Render metrics, the `/readyz` check).

## Chat and the language model in production

Owner, 11 Dec: chat is off at launch, and so is the language model (a hosted model is the
owner's cost call).

- `CHAT_ENABLED`: unset means off in production and on elsewhere. Off, `/v1/chat/*` and the
  `/chat/` page answer 404, neither is in the OpenAPI document or the sitemap, and `/v1/stats`
  reports `features.chat: false`, from which the site hides its chat links.
- `LLM_ENABLED=false`: production refuses to start with `LLM_PROVIDER`, `LLM_BASE_URL` or
  `LLM_API_KEY` set, so nothing is configured without a purpose. The same model reads officer
  changes from 8-K item 5.02 (the `current8k` service), so while it is off, new
  officer changes are not extracted. Rows already extracted are still served. The daily
  `officer_extraction_off` alert keeps the gap in view.
- An empty line in the env file (`NAME=`) means the default.
- The plans: with chat off, `/v1/public/plans` leaves out chat-only feature lines and nulls
  `chat_questions_per_day` and `forecasts`, and `site/plans.json` is generated the same way
  (13 Dec: no chat promises while chat is off). **Turning chat on** also means regenerating
  plans.json with chat on, through the generated-file path, and deploying it:
  `scripts/sync_plans.py --chat on --out DIR`, then land `site/plans.json=DIR/site/plans.json`
  with `scripts/gate/commit_stage.sh` (section "Generated files"). The test that pins the static
  file to chat off changes in the same commit.

## Budget

No recurring infrastructure is required until a pilot exists: the stack runs on a single small
VM or a free/entry tier (API + poller) plus an entry-tier managed PostgreSQL. Expected initial
spend is well inside the ₹15,000 planning cap from AGENTS.md; check current prices and free-tier
terms before purchasing. No paid data is used.

## Local Postgres container

The local database runs in Docker as `provenance-local-pg` (pgvector/pgvector:pg16) on the named
volume `provenance-local-pgdata-v2`, published on 127.0.0.1:5433. Parallel query workers need
more than Docker's default 64 MB of /dev/shm (2026-11-21: "could not resize shared memory
segment ... No space left on device"), so the container runs with `--shm-size=1g`. To recreate
it (data stays on the volume; stop jobs first, about a minute of downtime):

```
pw=$(docker inspect -f '{{range .Config.Env}}{{println .}}{{end}}' provenance-local-pg \
     | grep '^POSTGRES_PASSWORD=' | cut -d= -f2-)
docker stop -t 90 provenance-local-pg && docker rm provenance-local-pg
docker run -d --name provenance-local-pg --restart unless-stopped --shm-size=1g \
  -p 127.0.0.1:5433:5432 \
  -e POSTGRES_DB=provenance -e POSTGRES_USER=provenance -e POSTGRES_PASSWORD="$pw" \
  -v provenance-local-pgdata-v2:/var/lib/postgresql/data pgvector/pgvector:pg16
```

Restart policy `unless-stopped` (set on the running container 2026-12-01 with
`docker update --restart unless-stopped provenance-local-pg`; `docker inspect -f
'{{.HostConfig.RestartPolicy.Name}}' provenance-local-pg` shows it): Docker brings the database
back after a reboot or a crash, unless it was stopped by hand. Before that it had no policy, and
the reboot of 27 Nov left it exited (255) until it was started by hand. Docker Desktop itself must
start at login for this to help (the owner's machine setting).

Recreated this way on 2026-11-22 at 03:01Z; `max_parallel_workers_per_gather` (set to 0 as a
stopgap during the 1.4.0 pass) was reset with `ALTER SYSTEM RESET` (one statement per psql call:
ALTER SYSTEM cannot run in a transaction block) and a parallel aggregate over financial_facts ran
with 2 workers.

## Incidents (runbook)

Each case: the symptom, how to confirm it, then the commands. Local names are used throughout
(container `provenance-local-pg`, launchd jobs `com.eamax.provenance.*`); in production the same
steps apply through the provider's console and `DATABASE_URL`. Stop and ask before anything that
deletes data. Write what happened, when and what was done in docs/status-<date>.md.

### Database down

- **Symptom:** `/readyz` returns 503 with a database error; the tracker log says "database not
  reachable ... skipped"; jobs fail at start.
- **Confirm:**
  ```
  docker ps --filter name=provenance-local-pg --format '{{.Status}}'
  docker exec provenance-local-pg pg_isready -U provenance
  curl -s localhost:8000/readyz
  ```
- **Fix:** `docker start provenance-local-pg`, then `pg_isready` again and `/readyz`. If Docker
  itself is down, start Docker Desktop first. If the container will not start, read
  `docker logs --tail 100 provenance-local-pg` before anything else; never remove the volume
  `provenance-local-pgdata-v2`. A volume that is lost is a restore (below).

### Database disk full

- **Symptom:** writes fail with "could not extend file" or "No space left on device"; loads stop.
- **Confirm:**
  ```
  docker system df
  docker exec provenance-local-pg df -h /var/lib/postgresql/data
  df -h ..                       # the host disk that holds Docker and the backups
  docker exec provenance-local-pg psql -U provenance -c "select pg_size_pretty(pg_database_size('provenance'))"
  ```
- **Fix:** stop the loads first. Free host space (old files in `.markets_cache/` and `.sec_bulk/`
  can be fetched again; keep the newest backup). `.sec_cache/` is gzipped JSON
  (`<sha256 of the URL>.json.gz`, about 11 times smaller than the plain `.json` written before
  8 Dec 2026, which is still read): run `scripts/gzip_sec_cache.py` to convert plain entries
  rather than delete them, since refetching costs hours at the fair-access rate. Grow Docker Desktop's disk image if
  it is the limit. Never delete database rows to make room. Afterwards `VACUUM (ANALYZE)` the
  tables a failed load touched.

### /dev/shm full (parallel queries)

- **Symptom:** "could not resize shared memory segment ... No space left on device" on large
  queries (marts, the quality report).
- **Confirm:** `docker exec provenance-local-pg df -h /dev/shm` (should be 1G, not 64M).
- **Fix:** recreate the container with `--shm-size=1g` (Local Postgres container, above; data
  stays on the volume). As a stopgap without a restart:
  `docker exec provenance-local-pg psql -U provenance -c "ALTER SYSTEM SET max_parallel_workers_per_gather = 0"`
  then `... -c "select pg_reload_conf()"`; undo with `ALTER SYSTEM RESET` after the recreate.

### SEC 403s

Not every 403 from SEC is about our rate. SEC's rate block is its own page ("Request Rate
Threshold Exceeded", or the undeclared automated tool text); a missing object in the Archives,
such as a daily index not yet published, answers 403 with S3's `AccessDenied` XML. On 14 Dec
2026 such a 403 was counted as a rate 403, paused every reader 10 minutes, and the next request's
403 halted staging. Since then `SecClient` reads the body of every 403:

- SEC's rate page: a rate 403, paused and counted toward the halt as below.
- `AccessDenied` or `NoSuchKey`: the object is missing, raised as `SecNotFound` (status 403):
  no pause, no count. The daily-index reader waits for an unpublished day ("pending" in the
  tracker's summary) and reads it on the next run.
- Anything else counts as missing, but three such 403s on different URLs within 60 s count as a
  rate block (`<rate file>.403u`), so a change to SEC's page never lets us keep hammering.
- Ten `AccessDenied` 403s on different URLs within 60 s also count as a rate block
  (`<rate file>.403m`, counted apart): a normal run sees a handful of missing objects at most, so
  a burst means something is wrong at SEC's edge, and stopping is the safe failure.
- Every 403 is logged as `sec 403` with its URL, its kind and the first 200 bytes of its body.
- The operator alert fires on the first rate 403 of the last 24 hours (`sec_rate_403`) and on a
  halt (`sec_halted`).

### SEC 403 or 429

- **Symptom:** logs show `sec request error` with status 403 or 429; every SEC job slows down at
  once (the machine-wide limiter pauses all processes: 600 s after a rate 403, 30 s after a
  429). `grep '"sec 403"'` gives each 403's URL and kind.
- **Confirm:**
  ```
  grep -h '"status": 40[3]\|"status": 429' ~/Library/Logs/provenance-track-filings.log | tail -5
  cat ~/.cache/provenance/sec-rate   # the shared limiter's state, pause included
  ```
- **Fix:** back off; let the pause run. The machine-wide budget is 4 requests a second
  (`SEC_MAX_REQUESTS_PER_SECOND`, default 4; the limiter never goes above 4 whatever a process
  asks). Never bypass `SecClient`, and never run bulk readers in parallel: one serial process
  (about 2 a second at the Archives' latency). On 8 Dec 2026 four readers at about 5 a second
  together got a 403. Stop the least important SEC job (E-4b+ relabels, E-5 connections) if
  several run. Check that `SEC_USER_AGENT` carries a working contact.
- **Second 403 within 24 hours:** every rate 403 is recorded in `~/.cache/provenance/sec-rate.403`;
  a second one within 24 hours writes `~/.cache/provenance/sec-rate.halt`, and every process
  then stops reading SEC (`SecHalted`), with no retry beyond the pause. The PM looks at the
  cause first; only then is the halt file removed by hand. A 403 that keeps coming back after
  the pause means the SEC has blocked the address: wait an hour before one test request with
  `python scripts/sec_fetch.py <a filing index URL>`.

### One SEC reader per IP

SEC's fair access is per IP address, so one machine runs one set of SEC readers. On 13 Dec 2026
local staging's scheduler read SEC beside this Mac's own jobs, each with its own limiter, and drew
the halt above.

- Local staging: its `scheduler` and `current8k` start only with `--profile sec-readers`
  (docs/runbook-migrations.md), and only while nothing else on the Mac reads SEC.
- This Mac: the hourly tracker job (`com.eamax.provenance.track-filings`) is off, its plist
  kept, so it cannot come back on its own the day the local database reaches the code's schema.
  A bootout alone does not last: launchd loads the plist again at the next login (it did after a
  restart on 14 Dec; every run then refused at the schema guard and read nothing). Keep it off
  with both:
  `launchctl bootout gui/$(id -u)/com.eamax.provenance.track-filings` and
  `launchctl disable gui/$(id -u)/com.eamax.provenance.track-filings` (check: absent from
  `launchctl list`, and `=> disabled` in `launchctl print-disabled gui/$(id -u)`).
  Disabled 14 Dec 2026 with the owner's OK (via the PM); re-enable with launchctl enable plus
  bootstrap (below). The local database has tracked no new filings since 8 Dec; read :8771's
  freshness with that in mind. To run it again, when no other reader runs:
  `launchctl enable gui/$(id -u)/com.eamax.provenance.track-filings`, then
  `launchctl bootstrap gui/$(id -u) ~/Library/LaunchAgents/com.eamax.provenance.track-filings.plist`.
- Production: once the server is live it is the only SEC reader. Every local job that reads SEC
  stops then (the tracker job stays unloaded; bulk loaders run on the server, not here).

### Hourly tracker skipping

- **Symptom:** the status page's latest filing is hours old; the tracker log shows "skipped".
- **Confirm:**
  ```
  tail -20 ~/Library/Logs/provenance-track-filings.log
  launchctl list | grep provenance        # the job and its last exit status
  docker exec provenance-local-pg psql -U provenance -c "select name, value, updated_at from job_state where name like 'filings_tracker%'"
  ```
  "another run is in progress": a run still holds the lock (PostgreSQL advisory lock; the
  `.track_filings.lock` file on SQLite). "database not reachable": see Database down. "refusing
  to start: schema behind code": run `alembic upgrade head`.
- **Fix:** if a run is stuck, find it with `ps aux | grep track_filings` and stop that process
  only; the next hourly run catches up from `filings_tracker.daily_index`. To catch up by hand:
  `python scripts/track_filings.py --days 2`. Reload the job after editing its plist with
  `launchctl bootout gui/$(id -u)/com.eamax.provenance.track-filings` and `launchctl bootstrap
  gui/$(id -u) ~/Library/LaunchAgents/com.eamax.provenance.track-filings.plist` (on a disabled job,
  `launchctl enable gui/$(id -u)/com.eamax.provenance.track-filings` first).

### A bad mapping found after a pass

- **Symptom:** a spot check, the quality report or a user shows wrong figures from a mapping
  version that was just rolled out.
- **Confirm:** reproduce on one company (`/v1/companies/{cik}/facts?metric=...` shows the value and
  `mapping_version`); compare with the 10-K as filed; `python scripts/quality_doc.py --out
  /tmp/q.md` and diff the per-metric table with the last good report.
- **Fix, forward (preferred):** correct the rule, bump `MAPPING_VERSION` (a changed rule is always
  a new version), add a test with the case, run the suite, then the full pass
  (`python scripts/sec_bulk.py --scope facts`), `check_mapping.py`, `build_marts.py` and the
  quality report. Each stored fact carries the version that produced it, so as_of answers stay
  explainable.
- **Fix, back to a backup** (when the pass also broke other tables): take a dump of the current
  state first (`PG_CONTAINER=provenance-local-pg scripts/backup_db.sh`), then restore the last
  dump taken before the pass (Restore from backup, below), then `alembic upgrade head`,
  `check_mapping.py` and `build_marts.py`. Facts loaded since that dump come back with the next
  tracker runs and a `sec_bulk.py --scope facts` pass.
- **Tell users:** add a dated entry to the public changelog (`site/changelog/`, through
  provenance-ui) naming the mapping version, the metrics and companies affected, the wrong and
  the right figures, and when it was corrected. A changed figure is a restatement of our own
  output and is listed plainly.

### A leaked API key

- **Symptom:** a key appears in a public place (a repository, a paste, a screenshot) or its usage
  jumps.
- **Confirm (by prefix, never by the full key):**
  ```
  docker exec provenance-local-pg psql -U provenance -c "select id, key_prefix, plan, label, last_used_at, revoked_at from api_keys where key_prefix = 'prv_XXXX'"
  docker exec provenance-local-pg psql -U provenance -c "select date_trunc('hour', occurred_at) h, count(*) from api_usage where api_key_id = '<id>' group by 1 order by 1 desc limit 24"
  ```
- **Revoke at once:** the owner can do it on /account (`DELETE /v1/account/keys/{id}`); as the
  operator:
  ```
  docker exec provenance-local-pg psql -U provenance -c "update api_keys set revoked_at = now(), is_active = false where id = '<id>'"
  ```
  The next request with the key gets 401.
- **Rotate:** issue the owner a new key (`python scripts/create_api_key.py <owner email> --plan
  <plan> --label "rotated <date>"`; the raw key prints once and is never stored) and send it over
  the channel they registered with. Update webhook secrets the owner derived from the old key.
  Never paste a key into a log, a ticket or a message; the R-2 script once printed one, and that
  key was revoked.

### Restore from backup

- **When:** the database is lost or corrupted, or a bad pass needs undoing (above).
- **Confirm the dump first:** `docker exec -i provenance-local-pg pg_restore --list <
  ../provenance-backups/provenance-<stamp>.dump | grep -c 'TABLE DATA'` (56 tables in November
  2026).
- **Restore:** follow "Restore" under Backups and recovery (an empty database, `pg_restore`, then
  `alembic upgrade head` and the catch-up commands). The R-3 drill (below) restored the 2026-11-22
  dump in 307 s with identical row counts. Afterwards: `/readyz` is 200, `check_mapping.py`
  reports "0 unexpected old rows", the status page shows today's filings, and the post-chain
  checklist runs.

## Post-chain checklist

Run after a mapping pass or a chain (facts, tracker, ipo_terms, marts, backup) ends. Steps that
wait on something are written here, not remembered.

1. `alembic current` equals head; every create-table migration merged since the chain started
   is applied (the schema guard refuses jobs otherwise).
2. `python scripts/check_mapping.py` reports "0 unexpected old rows (N reviewed exceptions)"
   and exits 0. Reviewed exceptions are listed in `app/data/mapping_exceptions.csv` (company,
   mapping, row count, reason, date checked): rows the SEC's company facts no longer publish (122
   at 5 co-registrants and a SPAC after the 1.4.1 pass; re-ingesting them changed nothing). Any
   other old row, or more rows than reviewed, fails the check: the pass missed that company.
3. Marts rebuilt (`scripts/build_marts.py`), coverage snapshot refreshed; mart counts compared
   with the previous run.
4. `python scripts/quality_doc.py --out docs/data-quality-<date>.md`; spot check all "same".
5. Backup: the chain's dump lists every table (`pg_restore --list`); the daily launchd backup's
   last log line is "backup ok".
6. K-05: `python scripts/detect_successions.py` stores the reviewed pairs; new pairs it reports
   as not reviewed go to `app/data/successions_reviewed.csv` after a hand check.
7. Loads that waited for the chain: E-1 13F (`scripts/load_13f.py`), E-2 releases
   (`scripts/read_releases.py`), E-3 auditors (`scripts/load_auditors.py`), K-04b tickers
   (`scripts/load_ticker_history.py`), E-4 segments (`scripts/load_segments.py`).
8. Restart long-running processes (API, poller) only after step 1.

## Load smoke (R-2), 2026-11-22

`scripts/load_smoke.py` against a local 2-worker API (`uvicorn --workers 2`, mapping 1.4.0,
25.7M facts, PostgreSQL in Docker), 50 requests a second open-loop for 300 s (15,000 requests),
one Enterprise test key (revoked afterwards); the per-address limits on the keyless endpoints
were raised on that instance only (`PUBLIC_RATE_LIMIT_PER_MINUTE`,
`STATS_RATE_LIMIT_PER_MINUTE`), since every request came from one address.

| Endpoint | p50 ms | p95 ms | p99 ms | Errors | Target p95 |
|---|---|---|---|---|---|
| facts | 17.3 | 23.8 | 29.9 | 0 | < 500 ms, pass |
| screen | 31.5 | 40.1 | 48.9 | 0 | < 2 s, pass |
| search | 30.5 | 38.7 | 49.5 | 0 | |
| MCP get_figures | 17.9 | 26.9 | 33.6 | 0 | |
| stats | 4.3 | 7.0 | 8.9 | 0 | < 100 ms, pass |
| coverage | 7.3 | 10.3 | 12.1 | 0 | < 100 ms, pass |
| public overview (showcase, 20 req/s, 60 s) | 16.4 | 20.9 | 24.8 | 0 | |

A point-in-time overview that misses the cache took 68-72 ms. The 50 req/s run's overview row
counted companies outside the showcase (404s), so the overview is reported from the separate
showcase run.

## Rehearsal re-run, 2026-11-22 evening (before mapping 1.5.0)

The production image (`provenance:rehearsal`, built from 0df9281) on :8790 with `APP_ENV=production`
and 2 workers against the local database; temporary Builder and Enterprise keys, revoked after.

R-1 `scripts/smoke_prod.py --receiver 8099 --receiver-host host.docker.internal`: 7 of 8, as in the
morning; readyz reports only the rehearsal settings (private webhook destinations, console email)
and `NEWS_PROVIDER=google_rss` (owner decision).

R-2 `scripts/load_smoke.py --rps 50 --seconds 300`, p95 in ms (morning in brackets):

| Endpoint | Morning mix (7 endpoints) | Full mix (9: + company overview, ownership) | Full mix after fa65fd9 + 82f3a92 |
|---|---|---|---|
| facts | 24.7 (23.8) | 122.5 | 21.7 |
| screen | 39.8 (40.1) | 162.3 | 37.4 |
| search | 41.6 (38.7) | 135.4 | 40.8 |
| MCP get_figures | 31.2 (26.9) | 138.6 | 28.5 |
| stats | 7.7 (7.0) | 38.6 | 8.5 |
| coverage | 10.3 (10.3) | 62.5 | 9.3 |
| company overview (`/v1/companies/{cik}`) | | 76.2 | 23.5 |
| ownership | | 408.6 (p50 254) | 25.6 (p50 16.1) |

No errors in either run (the public overview's 404s are companies outside the showcase). All
targets pass. Ownership is CPU-bound in Python (a large holder list: Apple about 6,000
managers per quarter, read twice), so with it in the mix the 2 workers saturate and every
other endpoint's p95 rises 3-5x. The first full-mix run, before 0df9281 (which reads plain rows
and only the holders' filings), collapsed: requests held a pooled connection while waiting for a
second one (rate limits, usage metering), all 30 connections (2 x 15) were held and requests
timed out after 30 s. Both follow-ups went in the same evening: fa65fd9 gives rate limits and usage
metering a small pool of their own (3 + 2 connections, 2 s timeout) that request handlers cannot
starve, and 82f3a92 caches the latest-quarter ownership block per process, keyed on the company's
links, cover shares, quarter, page and the 13F holdings version that every load bumps (never with
as_of). The last column is the same full mix on the rebuilt image: ownership p95 25.6 ms (target
under 100), facts and screen back at the morning's (targets 1.5x: about 36 and 60 ms), no errors.

## R-2 for the Explorer endpoints and the keyless cache, 2026-11-23 (before the freeze)

`scripts/load_smoke.py` (now with `--watchlist` and `--demo`) against a local 2-worker API on
:8791 at 7688750 (mapping 1.5.0, local PostgreSQL), 50 requests a second open-loop. One temporary
Enterprise key (revoked afterwards); per-address limits raised on that instance only, since every
request came from one address. The global demo ceiling (1,200 a minute) stayed at its default.
The machine was shared with other sessions (load average 5-10).

The first run (13 endpoints with watchlist rows) saturated: 35.6 req/s achieved, p95 3-5 s everywhere.
Measured alone, watchlist rows took about 480 ms and JPMorgan's timeline 535 ms: the timeline read
all 28,000 of JPMorgan's filings for every page. b859cdf reads only the filings a page needs (JPMorgan
page 17 ms, identical pages on six companies). After it, 300 s, 15,000 requests, 0 errors:

| Endpoint | p50 ms | p95 ms | p99 ms | Target p95 |
|---|---|---|---|---|
| facts | 22.9 | 79.6 | 769 | < 500, pass |
| screen | 34.8 | 77.7 | 699 | < 2,000, pass |
| search | 33.6 | 63.5 | 680 | |
| MCP get_figures | 20.4 | 40.7 | 837 | |
| company (`/v1/companies/{cik}`) | 16.7 | 26.0 | 660 | |
| ownership | 18.0 | 26.6 | 697 | < 100, pass |
| stats | 3.6 | 6.8 | 322 | < 100, pass |
| coverage | 5.4 | 8.6 | 429 | < 100, pass |
| statements (X-02) | 26.1 | 54.4 | 684 | |
| timeline (X-05) | 32.5 | 45.6 | 1,806 | |
| keyed overview (X-01a) | 109.4 | 169.1 | 1,386 | |
| watchlist rows (X-07, 6 companies) | 82.1 | 116.6 | 1,181 | |

The p99s of 300-800 ms on every endpoint, cheap ones included, are stalls on a shared machine,
not one endpoint. facts and screen p95 are above last night's 21.7 / 37.4 ms with four heavier
endpoints in the mix (keyed overview and watchlist rows are about 35% of the CPU), still well
inside their targets.

Keyless burst (`--demo`, 120 s, 6,000 requests): every showcase page (overview, income
statement, timeline, insiders, 5% holders, ownership) of the six showcase companies, with the
demo key. 0 errors, no 429s. p50 1.2-5.1 ms, p95 16-74 ms (cache hits: no database). The p99
(timeline 5.6 s, overview 1.9 s) is the cold start: both workers miss the same keys at once
before the first response is cached (no single-flight; acceptable, since it happens once per
data change per worker).

Single-flight (7aa6b4d), the same burst on a fresh server with no data load running: p95 holders
6.6 ms (was 16.3), insiders 9.0 (27.8), overview 47.6 (73.5), ownership 11.6 (17.7), statements
17.7 (27.3), timeline 92.7 (42.4); p99 timeline 4.9 s (5.6), overview 1.9 s (1.9). Duplicate
computes are gone (tests: 6 concurrent ownership misses and 8 cold demo requests each compute
once), but the cold p99 is the first wave of distinct cold pages (36 per worker, all computed at
once under the GIL, the timelines' 13F quarters heaviest), which single-flight cannot shorten.
Warming the showcase pages when a worker starts or the data version changes would (after the
freeze). A first run while E-4b+ was writing segment labels (about 1,000 rows a second) showed
the cache emptying at every 30 s version check: during a load the cache acts like a 30 s TTL.

The timeline p95 rising from 42 to 93 ms was not like for like: the 42 ms run had no data load,
so one cold wave. An A/B under the same conditions, alternating A, B, A, B: A is ee80b01 (before
single-flight, exported with git archive), B is 7aa6b4d, each on a fresh 2-worker server, 120 s at
50 req/s, with E-4b+ writing throughout, so the cache went cold every 30 s. Timeline:

| Run | p50 ms | p90 ms | p95 ms | p99 ms | cold computes | slowest compute |
|---|---|---|---|---|---|---|
| A, before | 0.8 | 39.5 | 3,918 | 9,227 | 102 | 11.7 s |
| B, single-flight | 1.3 | 2.9 | 106 | 4,927 | 35 | 6.3 s |
| A again | 1.7 | 23.2 | 1,809 | 8,902 | 87 | 10.9 s |
| B again | 1.6 | 3.4 | 70 | 4,646 | 44 | 6.1 s |

Single-flight cuts the timeline's cold computes by about 60% and halves the p99; waiters queueing
behind a slow leader cost less than the duplicate computes they replace. All four runs: 0 errors.

## Final rehearsal, 2026-11-23 (before the 08:30 freeze)

The production image built from 1bfc4e2 (`provenance:rehearsal-1123`), on :8790 with
`APP_ENV=production`, 2 workers, against the local database; one temporary Builder key, revoked
after. R-1 `scripts/smoke_prod.py --receiver 8099 --receiver-host host.docker.internal`, now with
the Explorer checks: 13 of 14. readyz reports only the rehearsal settings (private webhook
destinations, console email, `NEWS_PROVIDER=google_rss`, the owner's decision), as in every
rehearsal.

| Check | Result | ms | Detail |
|---|---|---|---|
| readyz | rehearsal settings | 17 | database ok, schema ok |
| demo key: data and limits | pass | 89 | 20/min, 10 rows |
| keyed facts with as_of | pass | 20 | FY2023 filed 2023-11-03 |
| plans | pass | 3 | five plans |
| MCP tools/list and a call | pass | 32 | 15 tools |
| event stream (SSE) | pass | 8 | |
| type watch (Builder) | pass | 43 | immediate |
| signed webhook to a receiver | pass | 556 | delivered and verified |
| statements (X-02) | pass | 65 | Apple 14 columns, 17 rows, split_break FY2017/FY2018 |
| timeline (X-05) and its cursor | pass | 1,246 | 10 + 10 items, no overlap (cold: the 13F block) |
| keyed overview (X-01a) | pass | 366 | 160 KB, no-store |
| watchlist create, rows, delete (X-07) | pass | 52 | Archives links in rows |
| MCP company_statements and company_timeline | pass | 53 | valid JSON |
| keyless showcase (cached) | pass | 28 | miss, then hit |

Chat evals on 1bfc4e2: the live eval (`scripts/live_chat_eval.py`, 20 questions against the
local database) 20/20, exact figures 15/15, uncited figure sentences 0; the fixture eval
(`tests/integration/test_chat_eval.py`) 64/64, exact figures 36/36, C-06 7/7, uncited 0.

## Restore drill (R-3), 2026-11-22

The daily dump `provenance-2026-11-22T0351Z.dump` (4.3 GB, custom format, 56 tables; written by
the launchd backup job) restored into a scratch database in the same container and dropped
afterwards:

```
docker exec provenance-local-pg psql -U provenance -d postgres -c "CREATE DATABASE provenance_restore_drill"
docker cp ../provenance-backups/provenance-2026-11-22T0351Z.dump provenance-local-pg:/tmp/drill.dump
docker exec provenance-local-pg pg_restore -U provenance -d provenance_restore_drill -j 4 --no-owner /tmp/drill.dump
```

- Copy into the container 29 s; `pg_restore -j 4` 278 s; 307 s in all (exit 0). The parallel
  restore needs the dump as a file inside the container (not piped on stdin).
- Restored size 26 GB (the live database is 33 GB with table bloat).
- Row counts identical to live for financial_facts (25,673,172), filings (8,785,467), companies,
  mart_company (817 non-USD reporting currencies), mart_financials, insider_transactions,
  company_lei, gleif_entities and registrant_successions; alembic at the same head
  (a6d2e8f4c0b3). api_keys differed by one key created after the dump.
- Disk: the Docker VM had 379 GB free; a full drill needs about 30-40 GB free beside the live
  database.

To recover for real: stop the API, poller and launchd jobs; create an empty database (or a new
volume), `pg_restore -j 4 --no-owner` the newest dump that `pg_restore --list` reads, run
`alembic upgrade head` (the schema guard refuses jobs until it matches), rebuild marts if the
dump predates a mart change, then start the processes.

## Migration drill (deploy rehearsal, schema and sample), 2026-11-25

The newest dump `provenance-2026-11-24T2245Z.dump` (5.2 GB, alembic at `a1b3c5d7e9f2`) into a
scratch database, schema only plus five small tables (`alembic_version`, `companies`,
`registrant_successions`, `company_aliases`, `issuer_cusips`), then every migration since, then the
loaders in this file's order on that sample; the scratch database was dropped afterwards. A full
restore was not run: the Mac had 14 GiB free (97% used) and a full drill needs about 31 GB
beside the live database (the restore drill above); it waits on the owner freeing space.

```
docker exec provenance-local-pg psql -U provenance -d postgres -c "CREATE DATABASE provenance_migration_drill"
docker exec -i provenance-local-pg pg_restore -U provenance -d provenance_migration_drill --schema-only --no-owner < DUMP
docker exec -i provenance-local-pg pg_restore -U provenance -d provenance_migration_drill --data-only --no-owner \
  -t alembic_version -t companies -t registrant_successions -t company_aliases -t issuer_cusips < DUMP
DATABASE_URL=.../provenance_migration_drill alembic upgrade +1   # repeated, timed
```

- Restore: schema 0.3 s, the five tables 31 s (streamed on stdin, so the dump is read through).
- **Migrations, in order, each applied cleanly** (about 0.4 s each, mostly alembic's start-up):
  `a1b3c5d7e9f2` → `b2c4d6e8f0a3` (Q-07) → `c3d5e7f9a1b4` (S-07) → `d4e6f8a0b2c5` (F-03f) →
  `e5f7a9b1c3d6` (F-03g) → `f6a8b0c2d4e7` (Q-06) → `a8c0e2f4b6d9` (Q-09) → `b9d1f3a5c7e0`
  (D-01) → `c1e3a5b7d9f2` (D-01b). Each adds nullable columns, a column with a constant default
  (metadata only in PostgreSQL 11+) or a new table, so full size should take about as long; the
  risk is waiting for a lock: apply with `PGOPTIONS="-c lock_timeout=5000"` and retry.
- **Loaders, in deploy order, all exit 0 on the sample, no manual step:**

| Step | Sample time | At full size (measured on the live database, 2026-11-25) |
|---|---|---|
| `load_13d_purposes.py` (after `b2c4d6e8f0a3`) | 0.6 s | from the cache, no SEC requests |
| `set_fiscal_year_ends.py` (after `c3d5e7f9a1b4`) | 0.9 s | then the marts build |
| `flag_plan_purchases.py` (after `d4e6f8a0b2c5`, `e5f7a9b1c3d6`) | 9.2 s | data sets and cached XML |
| `correct_insider_activity.py --change f03f --no-add --write`, then `f03g` | 0.6 s, 0.5 s | retracts, never deletes |
| `load_fails_to_deliver.py` (after `f6a8b0c2d4e7`) | 8.5 s for 2 files (24,536 rows) | 414 files through SecClient (cached here) |
| `locate_10k_sections.py` (after `a8c0e2f4b6d9`) | 0.7 s | from the cached documents |
| `build_marts.py` (sets `periodic_active`, after `b9d1f3a5c7e0`) | 74.6 s | about 28 min (company marts alone about 2 min) |
| `find_named_successors.py` (after `c1e3a5b7d9f2` and the marts) | 0.6 s | 6,867 documents: minutes from the cache (not timed exactly); at about 2 requests a second (one serial reader), about an hour, for documents not cached |

- Order dependencies: `find_named_successors.py` reads `mart_company.periodic_active`, so it runs
  after `build_marts.py`; until the marts build, the screen's default lists no company (D-01).
- Scratch database at the end: 91 MB. Not measured: full-size loader times on a restored copy,
  and the final database size (needs the full drill).

## Q-03f: per-Form-4 groups for the insider screener (2026-11-25)

`insider_form4_groups` holds the open-market lines added up per Form 4, issuer, code, class and
plan bucket. A screen reads the groups wholly inside its dates from it (value filters in SQL)
and adds up again, from the lines, the few Form 4s whose lines cross a date; it falls back to
the lines when lines were written since the groups' last build (the lines' max id is stamped).
Rows and counts identical to the line path on the 10 shapes. In-process, a year of sales over
$5M outside 10b5-1 plans takes about 330 ms (about 1,000 ms cold on the lines; 512 ms before
Q-03e); its grouping query is 49 ms. The rest of the screen now dominates: owners (about 45 ms),
the price-outlier lines (about 45 ms), the 4/A re-reads (25 ms) and building the rows in Python.

R-2 at 2 workers (scratch server, a key read from a file and revoked), load average 3-11 from
other sessions: insider screen **cold p95 508 ms and 551 ms** on two runs (520 before), warm p95
33 ms, the mix 19 ms (every keyed endpoint under 500, no errors). So the cold target is **not
met** by the groups alone: the remaining work is outside the aggregation.

## Q-03g (b): precomputed price-outlier medians (2026-11-25)

Each group stores its outlier median (`near_median`, `near_count`), computed when the groups are
built or refreshed (the full build is about 12 s instead of 3). A row that is exactly one group
with that group's dates takes the stored value; others read the lines as before (in the default
month, 3,531 of 3,556 rows take the stored value). The rows are identical to the line path on
all 10 shapes, and a deliberately wrong stored ratio changes every shape.

R-2 at 2 workers (scratch server, key read from a file and revoked after), load average 3-7:
insider screen **cold p95 321 ms and 419 ms** on two runs (508/551 after Q-03f), so it is under
500. The warm p95 is 33 ms. The mix is at 25 rps: insider screen p95 217 ms, every keyed endpoint
is under 500, and the only errors are the usual local 429/404 on coverage, overview and stats.
The first warm run gave p95 148 ms, but only because the 1,200 unique cold keys had pushed the
warm entries out of the 256-entry cache; the rerun gave 33. Q-03g (c) and (a) are not needed for
the target.

## Q-03e: the insider screener at 2 workers (2026-11-25 16:50 IST)

The screener was the one endpoint over 500 ms p95 in the 2-worker R-2 (630 ms). Step 1
(04b9694): its lines are filtered on `NOT is_derivative`, so the partial open-market index is
used (written `IS false` it was not: a scan of 2.8M lines); direct/indirect as min/max instead of
`count(distinct)`, so a hash aggregate is possible (`work_mem` 32 MB for that query); a partial
index for 4/As on `insider_filings`. Step 2: a per-process response cache
(`app/services/response_cache.py`) keyed by every parameter and the demo scope, retired when
the insider tables are written (the showcase cache's `pg_stat_user_tables` version, rechecked
every 30 s) and after 10 minutes at most. Rows identical before and after on 10 shapes.

Scratch server, 2 workers, a temporary key read from a file and revoked afterwards; machine
load average 3-7 from other sessions.

| Run | p50 ms | p95 ms | p99 ms |
| --- | --- | --- | --- |
| Insider screen only, **cold** (every request a new cache key: `insider screen cold`), 5 req/s, 120 s | 212 | 520 | 558 |
| Insider screen only, **warm** (the 7 shapes repeated; the first call of each shape per worker is a miss), 5 req/s, 120 s | 24 | 33 | 160 |
| The full mix, 25 req/s, 240 s (insider screen) | 15 | 477 | 640 |

- Every keyed endpoint in the mix under 500 ms p95; no errors on keyed endpoints.
- **Cold is still about 500 ms p95** under this load: the first screen of each shape after a
  data change. The mix's p95 sits near it because some of its 200 screener requests miss
  (first calls, and insider writes that retire the cache). Q-03f (after launch) moves the
  aggregation into a per-Form-4 table so cold screens fit too.

**Invalidation drill on real PostgreSQL counters (2026-11-25).** A scratch database
(`provenance_cache_drill`: the 24 Nov dump's schema, upgraded to head, plus the companies and a
month of insider rows copied from live, 45 MB) and a one-worker server on it with a key of its
own; no write to live tables; the scratch database was dropped afterwards. One screen (an
issuer's sales over a month) was cached (repeat 10 ms, same answer), then one Form 4 sale at a
price taken from that issuer's own lines was written into the scratch tables: the same request
kept the cached answer 12 times and served the new sale **24.4 s after the write**, rebuilt (62
ms), within the 30 s version recheck. A first attempt used a $999-a-share sale, which the price
outlier rule keeps out of value ranking, so it was not seen on a value-sorted page: a fault in
the drill, not the cache.

## O-2 fund holders latency (2026-12-11)

`/v1/companies/{cik}/fund-holders` (the company page's Fund holders, loaded as it nears the screen,
so on the path of every deep link below it, and the Explorer's Ownership tab). Record:
provenance-review/2026-12-10/o2/. Same companies as O-1 (40 showcase, 40 random, seed 20261211).

- **Cause:** `nport.build` read the company's N-PORT holdings three times, as ORM objects: for the
  latest report date (cold, the whole tail: 706 ms for Microsoft's 10,068 holding rows), for the
  window's holders, and again in accession chunks for the chosen reports. Now one read of the
  holdings with their funds, as plain rows; the latest date, the holders and the rows come from it.
- **Census:** old and new full output (every row and field, `limit` 100,000), all 5,772 companies
  with holdings, today and at 2025-12-31: 11,544 calls each, 0 differences.
- **Worst case:** Alphabet (1652044), 14,882 holding rows: 166 ms warm, 31.5 MB peak (tracemalloc).
- **Alone** (one server, sequential, warm, old and new twice): p95 171-173 -> 114-117 ms, p99
  238-243 -> 152-153 ms. The census had just read every company's holdings, so PostgreSQL's
  buffers were warm for both: the first measurement's 0.6-1.0 s p95 came from a mixed run whose
  other routes pushed these pages out.
- **Runbook mix** (`load_smoke.py --rps 25 --seconds 240 --random 40 --seed 20261211`, 2 workers,
  the runbook's endpoints with fund holders, 6,000 requests each, 0 errors): fund holders p95
  316 -> 185 ms, p99 680 -> 311 ms (target 300 / 1,000).
- `load_smoke.py` carries `fund holders` (target p95 300 ms), and so does the runbook's list.

## O-1 overview latency (2026-12-11, launch blocker)

The company page's main call was slow for some companies and the load tests missed it: P6 measured
`/v1/companies/{cik}` (the profile), not the overview, and the earlier R-2 runs read six
hand-picked companies whose peer search never widens. The cost depended on the company.
Record: provenance-review/2026-12-10/o1/ (sample rule and seed recorded before the draw).

- **Companies:** the 40 showcase companies (A) and 40 drawn at random from the 20,547 others with
  filings (B, `random.Random(20261211)`), full local data, one uvicorn worker, one sequential
  client, 1 cold and 2 to 5 warm rounds, load average 4-8 from other sessions.
- **Cause 1, peers (88% of the overview):** the accounting basis of every peer candidate came from
  `DISTINCT ON (cik)` over `financial_facts`, which read every revenue row of every candidate.
  When the 4-digit SIC band is thin the peers widen to 2 digits (677 candidates for SIC 28): about
  88,000 rows, 2.4-3.3 s. Now one index walk per company (`LATERAL ... LIMIT 1`): 3.4 ms. Ties on
  the period end are broken by the filing date, accession and id, so a company's basis never
  flips between loads. Census of all 20,634 companies: the same basis for all 13,248 that have
  one, except one tie (TC BioPharm, 1872812: two later US GAAP filings and one IFRS on the same
  period end; the new pick is the later filings' US GAAP).
- **Cause 2, the latest 13F quarter (about 250 ms on each of the compact overview, valuation inputs
  and shares):** `max(report_period)` over 12.7M holdings. Now the filings' period index walked
  backwards to the first filing with holdings of that period: about 8 ms. Census of 320 dates
  (every 13F period, a day either side, today): the same answer for all.
- No cache, no data or field change.

**Target (warm p95 < 300 ms, p99 < 1 s, A and B), the overviews alone, old and new at the same load:**

| | keyed p50 / p95 / p99 / max | public (A) p50 / p95 / p99 |
|---|---|---|
| before (aa19efd) | 200 / 950 / 1,570 / 2,111 | 9 / 461 / 694 |
| after | 102-105 / 187-193 / 251-254 / 296 | 8 / 142 / 197-203 |

**Under the runbook mix** (`load_smoke.py --rps 25 --seconds 240 --random 40 --seed 20261211`,
2 workers, 6,000 requests each, 0 errors): keyed overview p95 1,695 -> 306 ms, p99 2,893 -> 980;
public overview 834 -> 318, 1,970 -> 1,247; graph depth 1 and 2 p99 1.8-2.0 s -> 0.9-1.0 s. The
after run had load average 10-14 on the machine (before: 7-10). The 8-17 s tail of the first
measurement is gone.

**Every first-load call, route by route** (A and B; before at load 5-8, after paced under the key's
limit at load 6-10, which made the untouched routes about twice as slow):

| Route (first load of the company page and the main pages) | before warm p50 / p95 / p99 | after warm p50 / p95 / p99 | cold p95 before / after |
|---|---|---|---|
| overview (keyed) | 261.2 / 1894.5 / 3072.1 | 185.5 / 335.2 / 424.1 | 2054.8 / 474.8 |
| overview (public) | 171.5 / 1740.6 / 4489.2 | 126.3 / 217.8 / 294.7 | 2426.8 / 206.1 |
| fund holders | 104.0 / 978.9 / 2062.5 | 121.1 / 619.7 / 890.3 | 184.4 / 204.2 |
| overview compact (keyed) | 312.7 / 394.8 / 430.2 | 54.5 / 155.4 / 192.4 | 420.7 / 112.9 |
| valuation inputs | 302.6 / 350.7 / 423.4 | 61.5 / 139.7 / 186.6 | 337.4 / 103.3 |
| shares | 277.4 / 320.8 / 336.2 | 37.9 / 61.4 / 73.6 | 310.7 / 63.3 |
| company graph (keyed) | 57.7 / 222.0 / 305.7 | 79.8 / 291.7 / 404.8 | 178.2 / 223.2 |
| search (filings) | 68.0 / 150.8 / 188.1 | 76.3 / 180.1 / 193.1 | 327.9 / 1010.7 |
| insiders | 18.1 / 44.1 / 132.9 | 33.4 / 81.3 / 186.9 | 44.0 / 75.0 |
| search (companies) | 26.5 / 36.3 / 38.7 | 33.2 / 36.4 / 37.5 | 30.1 / 32.5 |
| earnings | 17.4 / 30.6 / 34.0 | 23.7 / 47.6 / 61.7 | 26.7 / 53.3 |
| company calendar | 13.1 / 24.8 / 26.5 | 25.2 / 52.7 / 58.5 | 22.9 / 50.9 |
| dividends | 12.4 / 22.8 / 25.3 | 24.5 / 57.1 / 61.2 | 23.2 / 53.3 |
| graph neighborhood (keyed) | 11.2 / 17.1 / 20.9 | 15.6 / 25.1 / 33.9 | 587.2 / 569.8 |
| filings list | 10.6 / 16.5 / 18.7 | 19.2 / 36.1 / 39.2 | 15.8 / 36.4 |
| company profile | 10.5 / 16.2 / 17.4 | 19.1 / 35.5 / 40.8 | 14.6 / 38.0 |
| news | 10.2 / 15.4 / 18.6 | 11.9 / 19.3 / 23.5 | 14.6 / 18.1 |
| splits | 10.9 / 15.1 / 17.6 | 16.3 / 27.0 / 36.6 | 14.6 / 26.2 |
| graph neighborhood (public) | 8.0 / 10.9 / 12.4 | 8.1 / 9.7 / 10.4 | 438.6 / 346.5 |
| market calendar (keyed) | 6.5 / 8.2 / 8.4 | 13.6 / 22.0 / 24.1 | 1768.2 / 2036.2 |
| coverage (public) | 4.4 / 5.2 / 5.4 | 4.7 / 6.9 / 7.4 | 5.3 / 5.8 |
| stats | 2.7 / 4.2 / 5.3 | 4.5 / 6.9 / 7.3 | 3.9 / 7.7 |
| market calendar (public) | 2.2 / 2.9 / 4.1 | 6.4 / 9.9 / 10.3 | 3.4 / 13.0 |

Still open: fund holders (warm p95 0.6-1.0 s, p99 0.9-2.1 s; `nport.build`), ticket O-2. A cold
first request of the keyed market calendar (about 2 s), a company's first graph neighbourhood
(about 0.6 s) and the first filing search (about 1 s) are one-off cache fills.

`load_smoke.py` now carries the overview, keyed and public (target p95 300 ms), and draws its
companies: the server's showcase plus `--random` companies with filings by `--seed`, both printed
with the results. The public overview reads showcase companies only: earlier full-mix runs
counted fast 404s from two non-showcase companies in that line (noted in those sections).

## P6 load test (2026-12-11, before the Hetzner deploy)

`scripts/load_smoke.py --rps 25 --seconds 240 --endpoints "search names,company,graph depth
1,graph depth 2,filings,calendar,market calendar"` with a temporary enterprise key, then the
keyless calendar pair (`market calendar public,market ics`) at 0.4/s under their per-address
limits. 2 uvicorn workers, load average 6–7 on the machine from other sessions. Record:
provenance-review/2026-12-10/prod/p6_report.md.

**Full data** (local Postgres, 20,634 companies and 8.8M filings; a scratch server on cb617ff):
6,096 requests, **0 errors, 0 non-2xx**. Server-side times after the first 10 seconds:

| Endpoint | p50 ms | p95 ms | p99 ms |
| --- | --- | --- | --- |
| /v1/companies/search (names) | 34 | 51 | 58 |
| /v1/companies/{cik} and /calendar (one route template in the log) | 15 | 25 | 32 |
| /v1/graph/neighborhood, depth 1 and 2 | 24 | 44 | 50 |
| /v1/companies/{cik}/filings | 13 | 23 | 28 |
| /v1/calendar/market (the 31 weeks of the keyless window) | 8 | 16 | 32 |
| /v1/public/calendar/market | 7 | 15 | 17 |
| /v1/calendar/market.ics | 10 | 18 | 28 |

Client-side p95 over the whole run, per endpoint: search 60, company 49, graph depth 1 33,
graph depth 2 55, filings 30, calendar 34, market calendar 37 ms.

**Cold start:** all 88 requests over 500 ms came in the first 5 seconds after the server
started (up to 4.3 s), before the caches, the calendar's window inputs and the connection pools
were warm. None came after. A deploy or restart pays this once; the uptime monitor's first checks
absorb most of it.

**Staging** (the production stack: Caddy, APP_ENV=production, image 2c709dc, the 40-company
subset): 6,096 requests, 0 errors, every p95 under 36 ms. The subset makes the graph and the
calendar small, so the full-data numbers are the ones to compare on the server (runbook-hetzner.md
6.3).

## R-2 at 2 workers, before launch (2026-11-25 15:41 IST)

`scripts/load_smoke.py --rps 25 --seconds 240` against a scratch server on HEAD 348da86 with **2
uvicorn workers** (local Postgres, a temporary enterprise key revoked afterwards), load average
4-5.5 on the machine from other sessions: 6,000 requests (25.0 req/s achieved), 200 per
endpoint. The 24 Nov mix plus filing search (both sorts), the insider screener (the Q-03d
value-filtered shapes included), managers (Berkshire, BlackRock by value and change, activity),
activists (per company and across), fails-to-deliver, sections, dividends (annual and
quarterly) and the screen with `include_inactive=true`. Target p95 under 500 ms.

| Endpoint | p50 ms | p95 ms | p99 ms |
| --- | --- | --- | --- |
| /v1/insider-transactions | 388 | **630** | 825 |
| /v1/search/filings | 255 | 322 | 524 |
| /v1/search | 186 | 224 | 322 |
| /v1/activists | 87 | 220 | 757 |
| /fails-to-deliver | 99 | 214 | 233 |
| /overview (keyed) | 129 | 189 | 246 |
| /v1/filings/{accession}/sections | 41 | 152 | 241 |
| /v1/facts/screen | 59 | 148 | 203 |
| /dividends | 27 | 121 | 168 |
| /activists (per company) | 13 | 120 | 191 |
| /v1/facts/screen?include_inactive=true | 32 | 94 | 184 |
| /v1/managers (all shapes) | 74 | 84 | 92 |
| /timeline | 48 | 83 | 165 |
| every other endpoint in the mix | 5-62 | 7-97 | 10-125 |

- **Errors:** none on keyed endpoints. The keyless public endpoints (`/v1/public/.../overview`,
  `/v1/public/coverage`, `/v1/stats`) returned 429 for about half their requests (the per-IP
  public limit, by design at this rate from one address) and 404 for the four mix companies
  outside the showcase (by design).
- **Timeline at 2 workers: p95 83 ms** (722 ms at one worker on 24 Nov): the watch item is closed.
- **Over target: the insider screener, p95 630 ms.** Alone (median of 5) its shapes take 64-567
  ms: the default month 314 ms, a year of sales over $5M outside 10b5-1 plans sorted by value
  567 ms. It is slow by itself, not only under load: a ticket.

## R-2 for the 24 Nov endpoints (2026-11-24 03:57 IST)

`scripts/load_smoke.py --rps 25 --seconds 180` against a scratch server on HEAD fe50312 (one
uvicorn worker, local Postgres, a temporary enterprise key revoked afterwards), 4,500 requests,
0 errors. Target p95 under 500 ms for each new endpoint:

| Endpoint | p50 ms | p95 ms | p99 ms |
| --- | --- | --- | --- |
| /insider-plans | 11 | 15 | 24 |
| /comment-letters | 10 | 20 | 59 |
| /executive-pay | 20 | 30 | 51 |
| /changes | 21 | 30 | 56 |
| /v1/companies/search (palette names) | 30 | 42 | 84 |
| /corporate-tree | 24 | 50 | 70 |
| /timeline | 33 | 50 | 377 |
| /calendar | 17 | 61 | 80 |
| /v1/search | 51 | 63 | 95 |
| /v1/calendar?ciks= (5 companies) | 65 | 85 | 147 |

An earlier pass at 03:20 under a load average of 7 (Form 144 prefetch, letters and 10-K reads
running) had /v1/search at 527 ms p95: contention, not the endpoint (single requests 25-55 ms).

## R-2 for Q-01 full-text search (2026-11-24 evening)

`scripts/load_smoke.py` against a scratch server on HEAD 87fad5b (one uvicorn worker, local
Postgres, a temporary enterprise key revoked afterwards), load average 6-8 on the machine.

| Run | Requests | Search p50 | Search p95 | Search p99 | Errors |
| --- | --- | --- | --- | --- | --- |
| `filing search` alone, 30 query shapes (15 queries x both sorts), 5 req/s, 180 s | 900 | 125 | 222 | 272 | 0 |
| the 24 Nov mix plus `filing search`, 25 req/s, 120 s | 3,000 | 121 | 298 | 1,303 | 0 |

The shapes: words, phrases, the stop-word phrase "will be available", or-groups, exclusions,
and section, form, date and cik filters. With search in the mix the other endpoints' p95 rose
to 70-440 ms (timeline 722 ms) and every endpoint had p99 stalls of about 1 s; the same mix
without search kept them under 105 ms (except /v1/search at 230 ms under that load). Production
therefore runs 2 workers. Before launch: re-run the mix plus search at 2 workers; if timeline
is still over 500 ms p95, it gets a ticket.

Speed decisions behind these numbers: the GIN index answers the match alone (sequential scans
off for that query; a common word otherwise read every stored vector, about 650 ms); filters
and dates come from an in-process section map, not a join of matches to filings; a quoted
phrase is checked chunk by chunk with the phrase operator in the select list before texts are
read; relevance ranks the newest 2,000 matches; a quoted single word matches by stem (exact
single words read thousands of texts, 0.7-1.5 s).
