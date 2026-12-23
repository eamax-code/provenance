# Deploy checklist: production on Hetzner

The go/no-go list for the first production deploy. Each line points to the step in
docs/runbook-hetzner.md that does it. The server is not public (no DNS) until every line in
sections A to D is ticked. Write the values asked for in place, and keep the filled copy with the
launch records, not in the repository.

## A. Owner (accounts, money, decisions)

1. [ ] Hetzner account with a payment method. CPX32 and Storage Box BX11 ordered in the same
       location: `________` (recommended FSN1; runbook 1.1–1.2).
2. [ ] SSH key added. Firewall allows TCP 22 from the owner's address only, plus TCP 80, TCP 443 and
       UDP 443 from anywhere (runbook 1.3–1.4).
3. [ ] Storage Box SSH support on (runbook 1.5).
4. [ ] Domain bought. A record **not** yet pointed (runbook 1.6).
5. [ ] SES: domain identity "Verified" (DKIM CNAMEs, SPF and DMARC TXT records in DNS) (runbook
       1.7).
6. [ ] SES: production access granted, so the account is out of the sandbox (runbook 1.7).
7. [ ] Read-only GitHub deploy key added (runbook 2.5).
8. [ ] **Backup passphrase stored offline, confirmed by the owner** (runbook 4.2).
9. [ ] **`API_KEY_PEPPER` and `WEBHOOK_SIGNING_SECRET` stored offline, confirmed by the owner**, and
       the canary key with them once made (runbook 4.2, 5.10). A restore writes them back; it never
       makes new ones (runbook "Restore after data loss", step 0).
10. [ ] Uptime monitor set up on /healthz and /readyz, its checks paused, alerting the same
        channel (runbook 6.2; turned on in 8.6).
11. [ ] **Blocker for 8.1:** the legal pages carry the operator's company name and registered
        address, and the legal review's L-1 fixes have landed in the deployed commit. The operator
        company is still to be decided. Naming it in the legal pages is a code change: a new
        commit, built and deployed ("Updating to a new commit") before go-live, so B.2's commit is
        that one.
12. [ ] Legal pages read on this server through the tunnel (runbook 8.1).
13. [ ] Go to deploy given (runbook 8.2).

## B. Server and configuration

1. [ ] Security updates on. Password logins off, and key login checked (runbook 2.2–2.3).
2. [ ] Commit deployed: `________`. `APP_IMAGE_TAG` was set with `git rev-parse --short=7 HEAD`,
       and the image is built with the same tag (runbook 3.3, 5.1).
3. [ ] `deploy/.env.prod` is mode 600, secrets were made on the server, and `dc config -q` prints
       nothing (runbook 3). `BILLING_PROVIDER` and `OAUTH_ENABLED` are empty (billing and OAuth
       off at launch; runbook 3.3).
4. [ ] `CHAT_ENABLED` and every `LLM_*` name are empty: chat and the model are off at launch
       (runbook 3.3).
5. [ ] `NEWS_ENABLED` and `NEWS_PROVIDER` are empty: news is off at launch (it feeds only chat;
       turning it on needs the data-sources page to name GDELT again) (runbook 3.3).
6. [ ] `SEC_USER_AGENT` names a mailbox someone reads (runbook 3.3).
7. [ ] Storage Box host key accepted, folder made. The timer units and the logrotate file
       installed, the timers **not** yet enabled (runbook 4.3–4.4; enabled in C.8).
8. [ ] The `seccache` volume is in no dump, backup or copy off the server (runbook 4, "The SEC
       cache is never exported").
9. [ ] Docker Engine and the compose plugin from Docker's apt repository: `docker compose version`
       works (runbook 2.4).
10. [ ] `ALERT_WEBHOOK_URL` set to the Slack or Discord channel the uptime monitor also uses (runbook
        3.3).
11. [ ] Sign-in email: `EMAIL_PROVIDER=smtp`, `EMAIL_FROM` on the verified domain, `SMTP_HOST`,
        `SMTP_PORT=587`, `SMTP_USE_TLS=true`, `SMTP_USERNAME` and `SMTP_PASSWORD` from SES (runbook
        3.4).

## C. Data (the full-size proof, on this server)

1. [ ] P3-final taken from the deployed commit's DB state, immediately before deploy (PM, 18 Dec),
       in this order, from a clean export with absolute paths, each exit code checked (runbook
       5.3.1; PM 23 Dec, QA F-102 to F-104):
       - export: commit `________` (the hash printed at export), at `__:__Z`; `alembic heads` =
         `alembic current` = `________`, one head;
       - approved data writes after QA's "Block 0 saved": rows `______`, guard misses `0`, at
         `__:__Z`;
       - leadership `refresh --dry-run`: exit `__`; `refresh`: exit `__`, `"applied": true`,
         `__:__Z`, `__` min; QA Block L passed at `__:__Z`;
       - flag run (`flag_implausible.py --record <file>`): exit `__`, `__` min, then `--dry-run`
         `{"companies": 0}`;
       - the last full `build_marts.py`: exit `__`, finished `__:__Z`, `__` min, disk `__` GB
         before / `__` GB after; QA Block M passed at `__:__Z`; QA's data re-tests passed;
       - `p3final_dump.py`: exit `__`, `__` min: folder `p3final-________`, alembic `________`,
         rows `________`; `shasum -a 256 -c --quiet SHA256SUMS` exit `__` (manifest.json
         included); `VACUUM FULL` only after this, if needed.
       Then copied, and `sha256sum -c --quiet SHA256SUMS` exits `0` on the server (runbook 5.4). `p3final-2026-12-14T2300Z` is a rehearsal artifact: it does
       not hold the stored data landed since (e.g. K-02c's 22,156 remarks rows, 18 Dec).
2. [ ] `pg_restore --jobs 4` done. Restore time: `________` (runbook 5.5).
3. [ ] `verify_restore.py` ok: every table equals the manifest, the schema-only tables are empty,
       alembic and the row total as in C.1. Rows: `________`. Then `vacuumdb --analyze` done
       (runbook 5.6).
4. [ ] `/srv/p3` deleted after the check. Free disk: `________` (runbook 5.6).
5. [ ] `migrate` done, before `app`, `scheduler` and `current8k` of this commit started; `dc run
       --rm migrate alembic current` = the commit's head `________` (runbook 5.7). Section 16 backfill: `box_read` `________`, `box_ticked` `________`;
       expected: the values measured on the database P3-final was taken from, written here at C.1
       `________` / `________` (P3-final carries the box already; rehearsal 648,422 and 27,132)
       (runbook 5.3, 5.7).
6. [ ] XML box file: `sha256sum -c` says OK; `applied` `________`, `skipped` `________`, `refused`
       `________`: expected applied 0, skipped every value P3-final holds `________` (rehearsal
       11,390), refused 0. A second run: the same (runbook 5.7).
7. [ ] App, scheduler and current8k up; `/readyz` ready (runbook 5.7–5.8).
8. [ ] Only now: both backup timers enabled and listed by `systemctl list-timers 'provenance-*'`
       (runbook 5.9).
9. [ ] The canary key made, in `/root/.config/provenance/canary-key` (mode 600), never revoked,
       before the first backup (runbook 5.10).

## D. Checks before DNS

1. [ ] First backup by hand, after C.9: the log says `backup ok`. Size: `________` (runbook 4.5).
2. [ ] Free disk before the drill: `________` (at least about 70 GB; runbook 6.1).
3. [ ] Full-size restore drill from the Storage Box (`--api-image`, `--env-file
       deploy/.env.prod`, `--canary-key-file`): ok, and its `keys` entry says the canary key
       authenticated. Restore time: `________` (runbook 6.1).
4. [ ] Test alert sent and received in the channel. The uptime monitor's test was received too
       (runbook 6.2, 6.3).
5. [ ] Load test on the real data at 2 workers: no 5xx. Bar: p95 under 300 ms for the overview
       (public and keyed) and fund holders: `________`. If one is over by less than 10%, re-run the
       mix once; if it's still over, or over by 10% or more, it's a finding and DNS waits (PM, 18
       Dec). The other endpoints noted: `________`. The seed and the drawn companies noted
       (`--seed` repeats the run): `________` (runbook 6.4). Before the load test, on a server
       idle for at least 2 minutes, time two cold reads once each inside the app container, as
       runbook 6.4 shows (F-048, F-049; 23 Dec: 9.5 s and 5.9 s cold on the developer's laptop
       under load, 0.2 to 0.4 s warm): /v1/public/ipos/pipeline status `___` time `________`, and
       /v1/nonprofits/search?q=american+national+red+cross+society+of+america status `___` time
       `________` (a FAILED line is not a time). Over 3 s on either is not a DNS blocker; it makes the TODO's
       background cache refresher (F-049) or search fix (F-048) a priority after deploy. The dated
       revenue screen (F-042, /v1/facts/screen?metric=revenue&year=2025&as_of=2026-03-31, printed
       twice): cold `________`, warm `________`. Over 15 s cold goes to the owner before DNS; the
       15 metrics too slow dated are refused at launch (DATED_SCREEN_BLOCKED), and F-042b's index
       after launch can open them again. The blocked screen (return_on_equity, the same year and
       as_of): status `400` (as_of_unavailable) in `________` s, under 1 s.
6. [ ] The temporary load-test key revoked, and its file deleted (runbook 6.4).
7. [ ] A sign-in email sent to the owner's address arrived, not in spam (runbook 6.5).
8. [ ] Full UI audit through the tunnel at production's per-minute limits (`--rpm`), the demo
       daily cap raised for it: `____ page views, 0 failure(s)`, 429 retries 0; CLS `46 page
       views, 0 over 0.1`. Its temporary key revoked and both copies deleted (runbook 6.6).
9. [ ] The demo daily cap put back: the running app prints `1500`, and the one-minute burst
       printed `60 answered, then 429` (runbook 6.6.6).

## E. Going live

1. [ ] DNS points at the server, and `dig +short` returns it (runbook 8.3).
2. [ ] Caddy up. `https://<domain>/healthz` gives 200 with `strict-transport-security` (runbook
       8.4).
3. [ ] SEC-01 probe through the public address: `13/13 passed`, no FAIL; its key revoked
       (runbook 8.5).
4. [ ] Uptime monitor's checks turned on (runbook 8.6).
5. [ ] No ERROR lines in the scheduler's first hour of log (runbook 8.7).
6. [ ] Newest filing date in `/v1/stats`: `________`. It must be today on a US business day after
       about 06:00 New York time, otherwise the last business day. An older date means the tracker
       is still catching up on the days since the dump: check it again after the next hourly run
       (runbook 8.7).
7. [ ] The first nightly at 02:30 UTC said `backup ok`, and no backup alert came (the next
       morning; runbook 8.8). Before it, the gap's 8-K texts fetched (runbook, "The days between
       the dump and go-live"): last run `missing ___`, `added ___`, `unreadable ___`, `stopped`
       null. The morning after, the leadership refresh ran: 0 "refresh refused" lines, job_state
       `refreshed_on` today and `data_through` `__________`, leadership_withheld rows `______`.
8. [ ] Every route answers HEAD as it answers GET: the loop prints `200` for /healthz, /readyz,
       /v1/stats, /v1/public/plans, /companies/320193 and / (runbook 8.4).
9. [ ] The officer-change poller runs (F-119, PM 23 Dec; it was off on the developer's machine from
       11 Dec, which is expected there, so only production proves it): the `current8k` service
       (deploy/compose.prod.yml, `python scripts/poll_current_8k.py`, a poll every 45 s) shows
       `Up` in `dc ps current8k`, and `dc logs --since 10m current8k | grep -c 'current 8-K poll'`
       prints more than 0. By the evening (New York time) of the first EDGAR business day after
       deploy, at least one new item 5.02 text arrived:
       `dc exec -T db sh -c 'psql -U "$POSTGRES_USER" -d "$POSTGRES_DB" -Atc "select count(*),
       max(fetched_at) from filing_sections where item = '"'"'5.02'"'"' and fetched_at > now() -
       interval '"'"'24 hours'"'"'"'` prints a count above 0: `________`. Item 5.02 8-Ks come in
       daily on business days, so 0 means the poller is not reading; send its log to the developer.
