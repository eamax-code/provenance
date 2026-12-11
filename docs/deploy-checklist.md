# Deploy checklist: production on Hetzner

The go/no-go list for the first production deploy. Each line points to the step in
docs/runbook-hetzner.md that does it. The server is not public (no DNS) until every line in
sections A to D is ticked. Write the values asked for in place, and keep the filled copy with the
launch records, not in the repository.

## A. Owner (accounts, money, decisions)

1. [ ] Hetzner account with a payment method; CPX32 and Storage Box BX11 ordered (runbook 1.1–1.2).
2. [ ] SSH key added; firewall allows 22 from the owner's address only, and 80/443 (runbook 1.3–1.4).
3. [ ] Storage Box SSH support on (runbook 1.5).
4. [ ] Domain bought; DNS **not** yet pointed (runbook 1.6).
5. [ ] SES SMTP credentials for the domain (runbook 1.7).
6. [ ] Read-only GitHub deploy key added (runbook 2.5).
7. [ ] **Backup passphrase stored offline, confirmed by the owner** (runbook 4.2).
8. [ ] Uptime monitor set up on /healthz and /readyz, alerting the same channel (runbook 7).
9. [ ] Legal pages read on the running site (runbook 8.1).
10. [ ] Go to deploy given (runbook 8.1).

## B. Server and configuration

1. [ ] Security updates on; password logins off and key login checked (runbook 2.2–2.3).
2. [ ] Commit deployed: `________`; `APP_IMAGE_TAG` equals it; image built (runbook 2.5, 5.1).
3. [ ] `deploy/.env.prod` is mode 600; secrets made on the server; `dc config -q` silent (runbook 3).
4. [ ] `CHAT_ENABLED` and every `LLM_*` name empty: chat and the model are off at launch
       (runbook 3.3).
5. [ ] `SEC_USER_AGENT` names a mailbox someone reads (runbook 3.3).
6. [ ] Backup timers listed by `systemctl list-timers 'provenance-*'`; logrotate file installed
       (runbook 4.4).
7. [ ] The `seccache` volume is in no dump, backup or copy off the server (runbook 4, "The SEC
       cache is never exported").

## C. Data (the full-size proof, on this server)

1. [ ] P3 dump copied; `sha256sum -c` finds no file other than OK (runbook 5.3–5.4).
2. [ ] `pg_restore --jobs 4` done. Restore time: `________` (runbook 5.5).
3. [ ] `verify_restore.py`: ok. Every table equals the manifest, the schema-only tables are
       empty, alembic `b4d6f8a0c2e5` (runbook 5.6). Rows: `________`.
4. [ ] `migrate` done; app, scheduler and current8k up; `/readyz` ready (runbook 5.7–5.8).

## D. Checks before DNS

1. [ ] First backup by hand: the log says `backup ok`. Size: `________` (runbook 4.5).
2. [ ] Full-size restore drill from the Storage Box (`--api-image`, `--env-file
       deploy/.env.prod`): ok. Restore time: `________` (runbook 6.1).
3. [ ] Test alert sent and received in the channel. Uptime monitor test received too
       (runbook 6.2, 7.4).
4. [ ] Load test on the real data at 2 workers: no 5xx. Search, company, graph depth 1 and 2,
       filings and calendar p95 written down: `________` (runbook 6.3).
5. [ ] The temporary load-test key revoked and its file deleted (runbook 6.3).

## E. Going live

1. [ ] DNS points at the server; `dig +short` returns it (runbook 8.2).
2. [ ] Caddy up; `https://<domain>/healthz` 200 with `strict-transport-security` (runbook 8.3).
3. [ ] SEC-01 probe against the public address: every check passes (runbook 6.4).
4. [ ] Uptime monitor on (runbook 8.4).
5. [ ] First poll seen: today's filings in `/v1/stats`, no ERROR lines in the scheduler's log
       (runbook 8.5).
6. [ ] The first nightly at 02:30 UTC said `backup ok` (next morning).
