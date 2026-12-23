# Runbook: Provenance on one Hetzner server

The owner's steps to run Provenance in production: one Hetzner Cloud CPX32 server (the app,
Postgres, Caddy and the daily jobs, from `deploy/compose.prod.yml`) and one Storage Box BX11 for
the nightly backups. Every step is a numbered instruction. Steps marked **OWNER** need the
owner's accounts, money or judgement. Engineering can run the others, on a shell the owner opens.
`docs/deploy-checklist.md` is the go/no-go list. Tick it as you go.

Conventions:

- Commands run as root on the server, from `/opt/provenance`, unless a step says otherwise.
- `dc` is the compose command for production. Define it in each new shell:

  ```bash
  cd /opt/provenance
  dc() { docker compose -f deploy/compose.prod.yml --env-file deploy/.env.prod "$@"; }
  ```

- Secrets are made on the server and stay there. Never paste one into chat, an issue, a commit or
  a screenshot. Write each value straight into a root-only file, as the commands below do.
- Write values in `deploy/.env.prod` without quotes. A name left empty takes the app's default.
- **The SSH tunnel.** Until DNS points at the server (section 8), nothing outside it reaches the
  app. To open a page from your own computer:
  1. on the server, find the app's address on the compose network:
     `docker inspect -f '{{range .NetworkSettings.Networks}}{{.IPAddress}}{{end}}' provenance-app-1`;
  2. on your computer, `ssh -N -L 8000:<that address>:8000 root@<server address>`, left running;
  3. open `http://localhost:8000/...` in a browser on your computer;
  4. stop it with Ctrl-C when done.
  Steps 6.5, 6.6 and 8.1 use it.

## 1. Accounts and machines (OWNER)

1. Create the Hetzner account and add a payment method.
2. Order a **CPX32** server (Ubuntu 24.04) and a **Storage Box BX11**, both in the same German
   location. The recommendation is Falkenstein (FSN1), with Nuremberg (NBG1) as the alternative;
   confirm the choice when ordering. Keeping both in one place makes the nightly copy and the
   restore drill fast and free of traffic charges.
3. On your own computer, make an SSH key for the server if you don't have one
   (`ssh-keygen -t ed25519`). Add its public half when ordering the server.
4. In Hetzner Cloud, create a firewall for the server:
   - inbound TCP 22, from your own address only. That is your computer's public address: search
     "what is my IP" in a browser on it (it changes on another network, so update the rule then);
   - inbound TCP 80, TCP 443 and UDP 443, from anywhere.

   If a firewall or SSH change ever locks you out, the Hetzner Cloud console is the way back in:
   the server's page, "Console", opens a root shell in the browser.
5. In the Storage Box's settings, turn on **SSH support**. Note its user name (`u123456`) and
   host (`u123456.your-storagebox.de`).
6. Buy the domain. Don't point DNS at the server yet: that comes in section 8, after the checks.
7. Sign-in email through Amazon SES. A new SES account starts in the **sandbox**, where it sends
   only to addresses you have verified, so sign-in mail to real users would fail. In the SES
   console, in one region:
   1. Create the AWS account.
   2. Verify the domain ("Create identity", domain). SES shows three DKIM CNAME records. Add them
      at your DNS provider, with an SPF TXT record (`v=spf1 include:amazonses.com ~all`; if the
      domain already has one, add `include:amazonses.com` to it) and a DMARC TXT record at
      `_dmarc.<domain>` (`v=DMARC1; p=none; rua=mailto:<a mailbox you read>`). These records can
      go in before the A record: they don't point the site anywhere. The identity shows
      "Verified" within the hour.
   3. Request production access ("Account dashboard", "Request production access"). Describe the
      mail as one-time sign-in links that users ask for. AWS answers within about a day.
   4. Create SMTP credentials ("SMTP settings"). Keep the user name and password for step 3.4,
      and note the region's SMTP host.

## 2. Prepare the server

1. Log in: `ssh root@<server address>`.
2. Update and turn on security updates:
   `apt update && apt -y upgrade && apt -y install unattended-upgrades rsync gnupg python3 git`.
3. Turn off password logins: in `/etc/ssh/sshd_config` set `PasswordAuthentication no`. On Ubuntu
   24.04 a file in `/etc/ssh/sshd_config.d/` (such as `50-cloud-init.conf`) overrides the main
   file: set it to `no` there too, or delete that line. Then `systemctl restart ssh`, and check
   what sshd actually uses: `sshd -T | grep -i '^passwordauthentication'` must print
   `passwordauthentication no`. Before you close this session, check from a second terminal that
   your key still logs in.
4. Install Docker Engine and the compose plugin from Docker's own apt repository (Docker's
   "Install Docker Engine on Ubuntu" page). Check it with `docker compose version`.
5. Get the code, with a read-only deploy key made on the server:

   ```bash
   ssh-keygen -t ed25519 -N '' -f /root/.ssh/github_deploy
   cat /root/.ssh/github_deploy.pub
   ```

   **OWNER:** on GitHub, open `eamax-code/provenance`, Settings, Deploy keys, "Add deploy key".
   Paste the one line `cat` printed (the public half; the private half never leaves the server),
   and leave "Allow write access" off. Then:

   ```bash
   GIT_SSH_COMMAND="ssh -i /root/.ssh/github_deploy" \
     git clone git@github.com:eamax-code/provenance.git /opt/provenance
   cd /opt/provenance && git checkout <commit to deploy>
   git config core.sshCommand "ssh -i /root/.ssh/github_deploy"   # later fetches use the key too
   ```

## 3. Secrets

1. `cp deploy/.env.prod.example deploy/.env.prod && chmod 600 deploy/.env.prod`.
2. Make each random secret on the server, straight into the file. Don't print it:

   ```bash
   gen() { python3 -c 'import secrets; print(secrets.token_urlsafe(48))'; }
   sed -i "s|^API_KEY_PEPPER=$|API_KEY_PEPPER=$(gen)|" deploy/.env.prod
   sed -i "s|^WEBHOOK_SIGNING_SECRET=$|WEBHOOK_SIGNING_SECRET=$(gen)|" deploy/.env.prod
   sed -i "s|^ADMIN_TOKEN=$|ADMIN_TOKEN=$(gen)|" deploy/.env.prod
   sed -i "s|^POSTGRES_PASSWORD=$|POSTGRES_PASSWORD=$(gen)|" deploy/.env.prod
   ```

   To keep the admin route off, skip the `ADMIN_TOKEN` line: an empty `ADMIN_TOKEN` turns it off.

   **Only on a first install.** `API_KEY_PEPPER` and `WEBHOOK_SIGNING_SECRET` are made once and
   never again: every API key is stored as a hash of the pepper and the key, and every webhook is
   signed with the secret, so new values would lock out every customer's key and break every
   signature. Step 4.2 keeps them offline; a restore on a new server writes them back ("Restore
   after data loss", step 0) instead of running these two lines.
3. Fill in the rest with an editor (`nano deploy/.env.prod`). **At launch leave `BILLING_PROVIDER`,
   `OAUTH_ENABLED` and `MCP_ANONYMOUS_DEMO` empty** (billing off: every billing route answers 503
   billing_not_enabled; OAuth off in production; the keyless MCP demo on) until the owner and PM
   switch them ("Billing, MCP sign-in and the keyless MCP demo", with each way back). Each name's
   comment in the file
   says what it is:
   - `APP_IMAGE_TAG`: set it from the checkout, so the tag and the image always agree:
     `sed -i "s|^APP_IMAGE_TAG=.*|APP_IMAGE_TAG=$(git rev-parse --short=7 HEAD)|" deploy/.env.prod`.
   - `SITE_DOMAIN`: the host name, for example `provenance.example`.
   - `PUBLIC_BASE_URL`: `https://` plus that host name.
   - `POSTGRES_USER` and `POSTGRES_DB`: `provenance`.
   - `SEC_USER_AGENT`: `Provenance/1.0 contact=<a mailbox you read>`. SEC asks for a real
     contact, and the app refuses a placeholder.
   - `LOG_LEVEL=INFO` and `LOG_JSON=true`.
   - `ALERT_WEBHOOK_URL`: a Slack or Discord incoming webhook. App alerts, backup failures and
     missing nightly backups all post there. Point the uptime monitor (step 6.2) at the same
     channel.
   - `CHAT_ENABLED` and the `LLM_*` names: **leave all of them empty.** Chat and the language
     model are off at launch. The app refuses to start with a model address or key set while
     `LLM_ENABLED` is false. See docs/operations.md, "Chat and the language model in
     production": while the model is off, new officer changes from 8-K item 5.02 are not
     extracted, and a daily operator alert says so. Turning chat on later is a code change too:
     site/plans.json is generated with chat off and must be regenerated with `--chat on` and
     deployed, or the plans keep hiding the chat lines (same section).
   - `NEWS_ENABLED` and `NEWS_PROVIDER`: **leave both empty.** News is off at launch: headlines
     feed only chat's forecasts, and chat is off. Turning news on later also needs the
     data-sources legal page to name GDELT again (the launch edits drop that section). The app
     refuses `google_rss` in production.
4. Sign-in email (SES): `EMAIL_PROVIDER=smtp`, `EMAIL_FROM` (an address on your verified
   domain), `SMTP_HOST` (`email-smtp.<region>.amazonaws.com`), `SMTP_PORT=587`,
   `SMTP_USE_TLS=true`, `SMTP_USERNAME` and `SMTP_PASSWORD` (the SES SMTP user name and password
   from step 1.7).
5. Check the file without printing values: `grep -c '=$' deploy/.env.prod` counts the names still
   empty. `dc config -q` must print nothing.

## 4. Backups

The nightly job (`deploy/backup_prod.py`, systemd timer at 02:30 UTC) dumps the database in
pg_dump's custom format (`-Fc`, not SQL: it restores with `pg_restore`), encrypts it with a
passphrase, sends it to the Storage Box, and keeps 7 daily and 4 weekly copies there. An hourly
check alerts when no backup has succeeded for 26 hours. A failed night alerts at once. A
database that looks empty or partial (no alembic version, or under 1,000,000 filings) is never
dumped, sent or recorded as ok: the run fails and alerts, so it cannot replace the good copies.

1. The passphrase. Make it on the server, root-only:

   ```bash
   mkdir -p /root/.config/provenance
   install -m 600 /dev/null /root/.config/provenance/backup-passphrase
   python3 -c 'import secrets; print(secrets.token_urlsafe(48))' \
     > /root/.config/provenance/backup-passphrase
   ```

   Set `BACKUP_PASSPHRASE_FILE=/root/.config/provenance/backup-passphrase` in
   `deploy/.env.prod`. The backup refuses a passphrase file that others can read.
2. **OWNER: keep these offline, in your password manager** (or the whole `deploy/.env.prod` as a
   secure note): the backup passphrase, `API_KEY_PEPPER` and `WEBHOOK_SIGNING_SECRET`. Without
   the passphrase every offsite backup is unreadable; without the pepper every customer's API key
   stops working after a restore, and without the secret every webhook signature changes. If the
   server is lost, the copies on it are lost too. The pepper is kept apart from the database on
   purpose: it protects the key hashes if a database copy leaks, so it is never in a backup. Show
   each once to copy it, then clear the terminal:

   ```bash
   cat /root/.config/provenance/backup-passphrase
   grep -E '^(API_KEY_PEPPER|WEBHOOK_SIGNING_SECRET)=' deploy/.env.prod
   clear
   ```

   (The canary key of step 5.10 joins them once it exists.)
3. The Storage Box key and folder. `u123456` stands for your Storage Box's user name (step 1.5),
   here and below. `ssh-copy-id` logs in once with the Storage Box's password: **OWNER:** set it
   in the Hetzner console (the Storage Box's page, "Reset password"), and type it when asked.
   Nothing stores it; from then on the key logs in.

   ```bash
   ssh-keygen -t ed25519 -N '' -f /root/.ssh/storagebox
   ssh-copy-id -p 23 -s -i /root/.ssh/storagebox.pub u123456@u123456.your-storagebox.de
   # answer "yes" to the host key: the backup checks it strictly from then on
   echo "mkdir provenance" | sftp -P 23 -i /root/.ssh/storagebox u123456@u123456.your-storagebox.de
   ```

   In `deploy/.env.prod` set:
   - `STORAGE_BOX_TARGET=u123456@u123456.your-storagebox.de:provenance`;
   - `STORAGE_BOX_PORT=23`;
   - `STORAGE_BOX_SSH_KEY=/root/.ssh/storagebox`.

   Leave `BACKUP_DIR` and `BACKUP_STATE` empty for the defaults: `/var/backups/provenance`
   holds one unencrypted local dump (custom format, `-Fc`), and
   `/var/lib/provenance/backup-state.json` records the last good run.
4. Install the timer units and the log rotation, but **don't enable the timers yet**: the
   database is still empty. They are enabled in step 5.9, after the data is loaded and checked.

   ```bash
   cp deploy/systemd/provenance-backup*.service deploy/systemd/provenance-backup*.timer /etc/systemd/system/
   systemctl daemon-reload
   cp deploy/logrotate/provenance /etc/logrotate.d/provenance
   ```

   The backup log is `/var/log/provenance-backup.log`, rotated weekly with 8 kept. Container logs
   are capped by compose (5 files of 50 MB each).
5. After step 5.10 (the data loaded and checked, the timers on, the canary key made), run one
   backup by hand and read the log's last line:
   `systemctl start provenance-backup.service; tail -3 /var/log/provenance-backup.log`. It must
   say `backup ok`.

**The SEC cache is never exported.** The `seccache` volume holds raw SEC submissions, including
individual filers' addresses. It is a cache: never parsed for those addresses and never served.
It is not part of any backup, dump, support bundle or shared volume, and it must stay that way.
Never copy it off the server. If it is lost, it refills from SEC.

## 5. First start and the data

1. Build the image for the checked-out commit, from the repository root:
   `docker build -f deploy/Dockerfile -t provenance:$(git rev-parse --short=7 HEAD) .`.
   The build context is the working copy, so build only from a clean checkout or export of the
   commit (`git status --porcelain` prints nothing), never from a working copy with uncommitted
   edits: the image would carry them under the commit's tag. The same holds for a local staging
   image (PM, 23 Dec).
   The tag equals `APP_IMAGE_TAG` (step 3.3 set it with the same command).
2. Start only the database: `dc up -d db`, then wait for `dc ps` to show it healthy.
3. **P3-final**, the data this server starts from, is taken from the deployed commit's DB state
   immediately before deploy (PM, 18 Dec; checklist C.1). The 14 Dec dump
   (`p3final-2026-12-14T2300Z`) was a rehearsal; its numbers below are examples only.
   1. **ENGINEERING, on the machine that holds the local database** (not this server), with the
      owner's go. The whole sequence runs in this order, from a clean export of the landed commit,
      never from a shared working copy that holds other sessions' uncommitted edits or untracked
      migrations, and every long step under `caffeinate -i -s` (or detached with
      `scripts/detach.sh ... --awake`): the local Mac idle-sleeps after a minute, and a sleep in
      the middle stalls a step past the dump watcher's 03:45 cut-off (docs/operations.md). An
      export has no `.venv` and a relative `../provenance-backups` resolves elsewhere from it, so
      every command uses absolute paths (QA F-103), and every step's own exit code is checked
      (QA F-104). Write each step's exit code, finish time and duration into checklist C.1
      (PM, 23 Dec: the tonight order, QA F-102).

      ```bash
      REPO=/absolute/path/to/the/main/checkout   # holds .venv; the commands never run in it
      PY="$REPO/.venv/bin/python"
      BK="$(cd "$REPO/../provenance-backups" && pwd)"   # absolute
      C=$(git -C "$REPO" rev-parse --short=7 HEAD); echo "commit $C"   # the landed commit: C.1
      EX="$(mktemp -d)/provenance-$C" && mkdir "$EX" && git -C "$REPO" archive "$C" | tar -x -C "$EX"
      cd "$EX"
      ```

      The export has no `.git`: the commit is the hash printed at export, not `git status`.
      1. **The schema.** `"$PY" -m alembic heads` prints one revision, and `"$PY" -m alembic
         current` (with `DATABASE_URL` in the environment, never printed) prints the same one.
      2. **The approved data writes** (texts, overrides, fixes), each guarded per row by the
         stored value's hash and with its rollback record written and fsynced first, only after
         QA's "Block 0 saved".
      3. **The leadership refresh,** a dry run first:

         ```bash
         caffeinate -i -s "$PY" scripts/leadership_withheld_tables.py refresh --dry-run "$BK/lw-dry-$C.json"; echo "exit $?"
         caffeinate -i -s "$PY" scripts/leadership_withheld_tables.py refresh; echo "exit $?"
         ```

         Both must print `exit 0` and the refresh `"applied": true`; `exit 3` is a refusal
         (yesterday's rows kept): stop and send its JSON to the PM. Send the JSON to QA, who then
         runs Block L.
      4. **The flag run** (rules S, S-Q and their repeats):

         ```bash
         caffeinate -i -s "$PY" scripts/flag_implausible.py --record "$BK/flags-$(date -u +%FT%H%MZ).jsonl"; echo "exit $?"
         "$PY" scripts/flag_implausible.py --dry-run
         ```

         `exit 0`, then `{"companies": 0}`.
      5. **The last full rebuild:** `caffeinate -i -s "$PY" scripts/build_marts.py; echo "exit $?"`
         prints `exit 0` (about 36 minutes). QA then runs Block M.
      6. **QA's data re-tests,** and QA's written pass on Blocks L and M. A data write after a
         block means that block runs again. P3-final waits for the pass.
      7. **P3-final,** below, then its verification (5.3.2). `VACUUM FULL`, if needed at all, only
         after P3-final.

      Take it clear of the local nightly dump: the script refuses to start from 03:44 to 04:30
      local time. **Free disk:** it refuses to start unless free disk is at least the estimated
      dump plus 5 GB (the newest P3-final or nightly dump beside it, times 1.10: about 12.3 GB for
      a 6.6 GB dump; 20 GB when there is none to measure; PM, 23 Dec); its `--dry-run` prints
      `free_gb`, `estimated_dump_gb` and `needed_gb`. A watcher, from the start (the row counts
      included), stops the dump under 3 GB free or at 03:45 local time, repeating the kill until
      the dumper has gone. Measure again just before. Also check that the F-042 index is valid (an
      interrupted concurrent build would leave it invalid): `select indisvalid from pg_index where
      indexrelid = 'ix_facts_metric_class_unit_period_end'::regclass` prints `t`. With
      `DATABASE_URL` in the environment (never printed) and `P3_PG_CONTAINER` if the local
      Postgres container is not `provenance-local-pg`:

      ```bash
      P3="$BK/p3final-$(date -u +%Y-%m-%dT%H%MZ)"   # absolute; must not exist yet
      "$PY" scripts/p3final_dump.py --dry-run "$P3"   # the plan: free disk, the trim
      caffeinate -i -s "$PY" scripts/p3final_dump.py "$P3" > "$P3.log"; echo "exit $?"
      ```

      It must print `exit 0` (a refusal is `exit 2`, a stopped or failed dump `exit 1` with
      `FAILED.json` in the folder). It refuses a relative folder, and removes a stopped
      `provenance-p3-dump` container an earlier run left (a running one refuses the start).

      About 8 minutes (453 s in the rehearsal). One repeatable-read snapshot: the row counts and
      the dump (`pg_dump -Fd -j 4`) describe the same instant; user and operational tables are
      schema-only. It writes `manifest.json` (every table's row count, the schema-only tables,
      alembic, the server version, every file's SHA-256 and size) and `SHA256SUMS`, which
      lists `manifest.json` too.
   2. **Verify it** before anything else:
      - `(cd "$P3" && shasum -a 256 -c --quiet SHA256SUMS); echo "exit $?"` prints `exit 0`
        (shasum's own exit code: any missing or changed file, `manifest.json` included, fails
        it; `sha256sum` on Linux);
      - `manifest.json`: `alembic` is the deployed commit's head; the sum of `row_counts` is the
        row total (rehearsal: 104,669,121);
      - `pg_restore --list` with the production-pinned image (step 5.5's image) counts one
        `TABLE DATA` per data table and none for a schema-only one (rehearsal: 97 tables, 79
        with data);
      - `manifest.json` `row_counts` has `leadership_withheld` above 0 and `leadership_8k_text`
        above 0 (the F-038 tables, seeded; production's nightly refresh starts from them);
      - write the folder name, commit, alembic and row total into checklist C.1, and the box
        counts measured on the same database into C.5 and C.6.
   3. **OWNER, from the computer holding it:** copy it to the server.

      ```bash
      rsync -a --partial <P3-final folder>/ root@<server>:/srv/p3/
      ```

4. Check it arrived whole: `(cd /srv/p3 && sha256sum -c --quiet SHA256SUMS); echo "exit $?"` must
   print `exit 0` (its own exit code; `manifest.json` is checked too). Then `cd /opt/provenance`.
5. Restore it with four jobs, and time it. The password goes in through the environment, not the
   command line:

   ```bash
   set -a; eval "$(grep -E '^(POSTGRES_USER|POSTGRES_DB|POSTGRES_PASSWORD)=' deploy/.env.prod)"; set +a
   time PGPASSWORD="$POSTGRES_PASSWORD" docker run --rm --network provenance_default -e PGPASSWORD \
     -v /srv/p3/db:/dump:ro \
     pgvector/pgvector@sha256:484e838076e04939d27d3e176e91c86eea96236126023be8d3059761122e579f \
     pg_restore -h db -U "$POSTGRES_USER" -d "$POSTGRES_DB" --jobs 4 --no-owner --exit-on-error /dump
   unset POSTGRES_PASSWORD PGPASSWORD
   ```

   Write the `real` time into the checklist.
6. Compare with the manifest. Every table with data must hold its exact row count, the
   schema-only tables must be empty, and alembic must match:
   `python3 deploy/verify_restore.py /srv/p3/manifest.json --record /root/p3-verify.json`.
   The last line must start with `ok`. Then refresh the planner's statistics, which a restore
   does not carry (QA F-107; a few minutes):
   `dc exec -T db vacuumdb -U "$POSTGRES_USER" -d "$POSTGRES_DB" --analyze --jobs 4`. Then free its space (6.2 GB in the rehearsal), which the
   restore drill needs (the owner's computer keeps the original): `rm -rf /srv/p3 && df -h /`.
7. Migrations, then the Section 16 box backfill, then the rest of the stack, but not Caddy yet:

   ```bash
   dc run --rm migrate
   dc run --rm --no-deps -T app python scripts/backfill_sec16_box.py --download --dir /tmp/insiders \
     | tail -1
   (cd deploy/data && sha256sum -c sec16_box_xml.csv.sha256)
   dc run --rm --no-deps -T -v "$PWD/deploy/data:/data:ro" app \
     python scripts/backfill_sec16_box.py --from-file /data/sec16_box_xml.csv
   dc up -d app scheduler current8k
   ```

   `migrate` must finish before any container of the new commit starts (PM, 23 Dec): `app`,
   `scheduler` and `current8k` read the new schema at once (since 1b8bf8fe9688 every query that
   loads an API key selects `api_keys.billing_plan`). Compose already orders it (each depends on
   `migrate` completing), so never start them first, or with `--no-deps`, on a commit whose
   migrations have not run. 1b8bf8fe9688 adds that nullable column to `api_keys` (no default, so
   no rewrite) under a brief exclusive lock, which waits behind any open transaction on the table:
   here nothing else is running yet.

   The backfill reads the "no longer subject to Section 16" box onto the insider filings the dump
   holds (G-1d). It downloads the 20 quarterly insider data sets the dump was loaded from, one at
   a time through the SEC limiter (a few minutes), into a folder the container drops afterwards.
   P3-final already carries the box, so this confirms it rather than adds it: its last line gives
   `box_read` and `box_ticked`, expected: the values measured on the database P3-final was taken
   from (checklist C.5; rehearsal 648,422 and 27,132). New quarters carry the box already.

   The second command applies the box for filings the dump holds that were read from their XML,
   not from a data set. The values were read locally from those XMLs (deploy/data, with its
   sha256), so the server makes no SEC reads for them. The `sha256sum -c` line must say `OK`.
   The apply prints `applied`, `skipped` and `refused` counts (expected: see checklist C.6; P3-final
   already holds the values, so it applies 0 and skips them all: 11,390 in the rehearsal). A second run
   applies nothing. It stops without writing if any value differs from one already
   stored. Filings read after the dump get the box from the server's own XML reads.
8. Check the API from inside the server:
   `dc exec app python -c "import urllib.request as u; print(u.urlopen('http://localhost:8000/readyz').read())"`.
   It must print `{"status":"ready"}`.
9. Now, with the data in and checked, enable the backup timers (installed in step 4.4); step 4.5
   follows step 5.10:

   ```bash
   systemctl enable --now provenance-backup.timer provenance-backup-check.timer
   systemctl list-timers 'provenance-*'
   ```

   Both timers must be listed.
10. The canary key (PM, 18 Dec): one key made only to prove, after any restore, that the pepper
    still verifies the stored keys. Make it before step 4.5, so every backup holds it:

    ```bash
    dc run --rm --no-deps -T app python scripts/create_api_key.py ops@<your domain> --plan free \
      --label "restore canary: never revoke" > /root/canary.out
    install -m 600 /dev/null /root/.config/provenance/canary-key
    sed -n 's/^API key (shown once): //p' /root/canary.out > /root/.config/provenance/canary-key
    rm /root/canary.out
    ```

    **OWNER:** add it to the password manager with the pepper (step 4.2):
    `cat /root/.config/provenance/canary-key`, then `clear`. Never revoke it. The restore drill
    (step 6.1) and "Restore after data loss" check that it still authenticates.

**The days between the dump and go-live.** P3-final is taken on `<P3-final date>`, and in it the
EDGAR daily indexes are read through `<the last daily index the local tracker read>` (rehearsal:
taken 14 Dec 2026 23:00Z, indexes through 4 Dec). From step 7 the scheduler fills the gap by
itself:

- the hourly filings tracker reads every daily index not yet read, one request per business day
  from the day after the dump's last index to yesterday, so every filing of the gap is recorded. It then refreshes the
  companies those filings name, oldest first, up to 1,500 a run: their filings, their XBRL facts
  after a periodic report, and their Forms 3, 4 and 5 after an insider filing. A gap of two or
  three weeks names a few thousand companies, which takes a few hourly runs;
- the daily connections job loads any quarterly insider data set newer than the one loaded, and
  the fails-to-deliver files published since its last run;
- the nightly leadership refresh first reads, from SEC, the item 5.02 text of each 8-K it needs
  and no source holds (F-061; one reader, at most 300 a night, rules only). For the gap, run it
  by hand before the first nightly, so the first refresh is not refused for missing texts. First
  wait until the tracker has read the gap: `/v1/stats` `filings.latest_filing_date` is today (or
  the last business day; step 8.7), since before that the gap's 8-Ks are not yet recorded and the
  fetch would report `missing 0` falsely. Then, with no refresh running (the scheduler's daily
  one starts with its first run after 00:00 UTC: `dc logs --since 10m scheduler | grep -c
  leadership_withheld` prints `0`), repeat `dc run --rm --no-deps -T app python scripts/leadership_withheld_tables.py fetch
  --cap 2000 | tail -1` until its JSON shows `missing` 0, or only filings that cannot be read are
  left (`missing` no longer falls and `no_item_text` + `not_found` equal it); write `missing`,
  `added`, `unreadable` and `stopped` (must be `null`) of the last run into checklist E.7. Each text
  is saved as it is read, and a text stored by a run alongside is skipped (F-069); an 8-K without an
  item 5.02 text is tried once a day and left alone after three days (`unreadable`, F-070).

  What to expect (F-061, 23 Dec): the first fetch's `missing` is about 37 per business day
  between the dump's day and go-live (the local refresh of 23 Dec found 447 new 8-Ks with item
  5.02 at the companies it examines in the 12 business days from 7 Dec), so about 75 for two
  days and about 190 for a week; a first `missing` far above that (over 60 per business day),
  or `missing` 0 with a gap of a day or more, means the tracker has not read the gap yet:
  stop and check `filings.latest_filing_date` again. Why it must reach 0 before the first
  nightly: that refresh is refused, and every row kept as it was, when at least 3 of the 8-Ks
  filed after the last applied run's day (job_state `data_through`, carried in the dump) have no
  text and their share is above 10%, or above twice the share of the last 7 applied runs (also
  carried in the dump; on 23 Dec 4 of 447, 0.9%, so twice it is 1.8%: 3 missing out of 75
  already refuses). A refusal is logged as `leadership_withheld refresh refused: no text for N
  of M new 8-Ks (share …)`; the fix is this fetch again, after which the next day's run
  applies. If the first nightly refuses, run this fetch again and the next run applies; nothing
  is lost. An 8-K whose text cannot be read counts toward the share until it is given up, three
  days after its first try (`unreadable`, F-070).

Not filled: officer changes from 8-K item 5.02. `current8k` reads only new 8-Ks as they are
filed, and with the model off it extracts nothing anyway (docs/operations.md, "Chat and the
language model in production"). The latest-filings feed and full-text search cover only today
and yesterday; the daily indexes cover the rest.

## 6. Checks before anyone can reach it

Do all of these before DNS (section 8). The checklist has a line for each. The SEC-01 probe
needs the public address, so it comes in section 8.

1. **Restore drill at full size.** Run one backup (step 4.5). Check the free space first with
   `df -h /`: the drill fetches and decrypts the nightly copy and restores a second full database
   (about 51 GB) beside the live one, so it needs about 70 GB free. The 80% disk alert may fire
   during the drill; that is expected, and the space comes back when the drill cleans up. Then
   restore the newest Storage Box copy into a throwaway database, and serve the API from it:

   ```bash
   set -a; eval "$(grep -E '^(STORAGE_BOX_[A-Z_]+|BACKUP_PASSPHRASE_FILE)=' deploy/.env.prod)"; set +a
   python3 deploy/restore_drill.py --api-image provenance:$(git rev-parse --short=7 HEAD) \
     --env-file deploy/.env.prod --canary-key-file /root/.config/provenance/canary-key \
     --record /root/drill-$(date +%F).json
   ```

   It must end with `ok`. Its `keys` entry must say the canary key authenticated: the pepper in
   `deploy/.env.prod` verifies the keys in the restored copy. Write the restore time from the record into the checklist. The drill
   cleans up after itself.
2. **Uptime monitor (OWNER), created paused.** Its checks go live in step 8.6, once the domain
   points here:
   1. Pick an external uptime monitor (any with a free tier that can post to Slack or Discord).
   2. Add two checks every minute, **paused**: `https://<domain>/healthz` (must be 200) and
      `https://<domain>/readyz` (must be 200 with `"ready"`).
   3. Send alerts to the same channel as `ALERT_WEBHOOK_URL`.
3. **A test alert, sent and received.**

   ```bash
   set -a; eval "$(grep -E '^ALERT_WEBHOOK_URL=' deploy/.env.prod)"; set +a
   python3 -c "import sys; sys.path.insert(0, 'deploy'); import backup_prod as b; b.alert('test alert from the runbook')"
   ```

   Check that it reached the channel. Then send the uptime monitor's own test notification (step
   6.2), and check that it arrives too.
4. **The load-test key, two cold reads, then the load test, at 2 workers** (checklist D.5; F-048,
   F-049). Make a temporary key (revoked right after), then, with the app idle for at least 2
   minutes and before the load test warms it, time the two cold reads, then a dated revenue
   screen twice (cold, then warm; F-042), then one dated screen of a metric the launch list
   blocks, inside the app container (no DNS or Caddy needed; the nonprofit search and the screens
   need the key, passed in the environment, never printed). The first four lines must show `200`
   and the last `400` (as_of_unavailable) in under 1 s; a `FAILED` line's time means nothing.
   Write the five results into D.5:

   ```bash
   dc run --rm --no-deps -T app python scripts/create_api_key.py ops@<your domain> --plan enterprise \
     --label "P6 load test" > /root/load.out
   chmod 600 /root/load.out
   KEY_ID=$(sed -n 's/^key_id=\([^ ]*\).*/\1/p' /root/load.out)
   K=$(sed -n 's/^API key (shown once): //p' /root/load.out) dc exec -T -e K app python - <<'PY'
   import os, time, urllib.request as u
   SCREEN = "/v1/facts/screen?metric=revenue&year=2025&as_of=2026-03-31"  # F-042: allowed
   BLOCKED = "/v1/facts/screen?metric=return_on_equity&year=2025&as_of=2026-03-31"  # 400
   for path, key in (("/v1/public/ipos/pipeline", None), ("/v1/nonprofits/search?q=american+"
                     "national+red+cross+society+of+america", os.environ["K"]),
                     (SCREEN, os.environ["K"]), (SCREEN, os.environ["K"]),  # cold, then warm
                     (BLOCKED, os.environ["K"])):
       t = time.time()
       try:
           r = u.urlopen(u.Request("http://localhost:8000" + path,
                                   headers={"X-API-Key": key} if key else {}), timeout=60)
           print(path.split("?")[0], r.status, round(time.time() - t, 2))
       except u.HTTPError as e:  # the blocked screen: 400 as_of_unavailable
           print(path.split("?")[0], e.code, round(time.time() - t, 2))
       except Exception as e:
           print(path.split("?")[0], "FAILED", type(e).__name__, round(time.time() - t, 2))
   PY
   PROVENANCE_LOAD_KEY=$(sed -n 's/^API key (shown once): //p' /root/load.out) dc run --rm --no-deps -T \
     -e PROVENANCE_LOAD_KEY app python scripts/load_smoke.py --base http://app:8000 --rps 25 --random 40 \
     --seconds 240 --endpoints "search names,company,overview,keyed overview,fund holders,graph depth 1,graph depth 2,filings,calendar,market calendar" \
     > /root/p6-load.json
   dc run --rm --no-deps -T app python scripts/revoke_api_key.py "$KEY_ID"
   rm /root/load.out
   ```

   In `/root/p6-load.json` no endpoint may have a 5xx under `errors`. **Bar: p95 under 300 ms for
   the overview (public and keyed) and fund holders. If one is over by less than 10%, re-run the
   mix once; if it's still over, or over by 10% or more, it's a finding and DNS waits** (PM, 18 Dec).
   Compare the rest with docs/operations.md, "P6 load test", "O-1 overview latency" and "O-2 fund
   holders". The companies are the showcase plus 40 drawn at random from those with filings; the output names them and the seed (`--seed N` repeats a run). A slow endpoint on a
   drawn company is a finding, not bad luck: note the company and the seed.
5. **A sign-in email arrives (OWNER).** Open the SSH tunnel (Conventions), then go to
   `http://localhost:8000/account/` and ask for a sign-in link to your own address. The email
   must arrive within a few minutes, from `EMAIL_FROM`, and not in spam. Its link points to
   `https://<domain>`, which only works after section 8; arrival is what this step checks. If
   nothing comes, check the SES identity is "Verified" and production access is granted (step
   1.7), and read `dc logs --since 10m app | grep -i smtp`.
6. **The full UI audit and the CLS pass, through the tunnel (OWNER's computer: Node 22 or later,
   and Chrome).** Every page the site has, at production's own per-minute limits, before anyone
   else can reach it. A full audit sends about 989 public, 793 stats, 1,255 demo and 6 keyed API
   requests, all from one address through the tunnel. `check.mjs --rpm` paces them under the
   per-minute limits (public 60, stats 120, demo 60). 1,255 demo requests fit the demo key's
   1,500 a day only once: a second run the same day, after a failed one, would not, so that one
   cap is raised for the audit window and put back after it (PM, 15 and 17 Dec). The audit takes
   about 60 to 75 minutes at its three widths (1440, 1280×720 and 390, since 23 Dec); the CLS
   pass, 46 page views, about 5 more.
   1. On the server, raise the demo daily cap for the audit only:

      ```bash
      grep -n '^DEMO_REQUESTS_PER_DAY=' deploy/.env.prod   # note the value (empty: the default, 1500)
      # pre-DNS UI audit only: put back in step 6.6.6
      sed -i 's|^DEMO_REQUESTS_PER_DAY=.*|DEMO_REQUESTS_PER_DAY=5000|' deploy/.env.prod
      dc up -d app
      dc exec app python -c "import urllib.request as u; print(u.urlopen('http://localhost:8000/readyz').read())"
      ```

      It must print `{"status":"ready"}`, as in step 5.8.
   2. On the server, a temporary key for the one view that needs one, revoked in step 6.6.5:

      ```bash
      dc run --rm --no-deps -T app python scripts/create_api_key.py ui-audit@<your domain> --plan free \
        --label "pre-DNS UI audit" > /root/ui.out
      chmod 600 /root/ui.out
      ```
   3. On your computer: open the SSH tunnel (Conventions), left running. Check
      `node --version`: it must be 22 or later (if not, install the current LTS from nodejs.org, or
      `brew install node`). The audit uses Google Chrome from /Applications; if Chrome is elsewhere,
      put `CHROME_PATH="<path to the Google Chrome binary>"` before each `node` command in step
      6.6.4 (for example
      `CHROME_PATH="$HOME/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"`).
      Make a checkout of the commit the server runs. To find it, on the server:
      `grep '^APP_IMAGE_TAG=' deploy/.env.prod` (the image tag is the commit, step 3.3), or
      `git -C /opt/provenance rev-parse --short=7 HEAD`. If you have no clone of the repository,
      clone it with your own GitHub access (it is a private repository):
      `git clone git@github.com:eamax-code/provenance.git <your clone>`. The commit the server runs
      must be pushed. Then put the key in the file the audit reads, without printing it:

      ```bash
      git -C <your clone> fetch && git -C <your clone> worktree add /tmp/prv-audit <deployed commit>
      mkdir -p ~/.config/provenance
      ssh root@<server address> "sed -n 's/^API key (shown once): //p' /root/ui.out" \
        > ~/.config/provenance/ui-test-key
      chmod 600 ~/.config/provenance/ui-test-key
      ```
   4. The audit, then the CLS pass, in the checkout:

      ```bash
      cd /tmp/prv-audit
      LOG=~/prv-ui-audit-$(date +%F).log; CLS=~/prv-cls-$(date +%F).log; echo "$LOG"
      node scripts/ui_checks/check.mjs --base http://localhost:8000 --rpm "public=50,stats=100,demo=50" \
        > "$LOG" 2>&1
      tail -3 "$LOG"
      sleep 60
      node scripts/ui_checks/cls.mjs --base http://localhost:8000 > "$CLS" 2>&1
      tail -1 "$CLS"
      ```

      The names are set once, so a run that crosses midnight keeps one file. The audit prints
      nothing on screen while it runs (60 to 75 minutes: it visits every page at 1440, 1280×720 and
      390 wide since 23 Dec); to watch it, run `tail -f` on the file the
      first line printed, in a second window. A line per page view appears as it goes.

      The audit's last line must read `N page views, 0 failure(s). 7 skipped: chat is off on this
      server. 429 retries: 0.`, with no "skipped for want of the ui test key" (N was 1206 on the
      release candidate, 23 Dec, run without the key; with it, one view more); the line above it
      gives the API requests by class, each busiest minute inside its budget. CLS must give
      `46 page views, 0 over 0.1` (the home page counts since 22 Dec). A failure is a finding: do not go on to section 8, and send the
      logs to the developer. A 429 retry means a budget was too close; note it.
   5. Revoke the key and delete both copies. On your computer: `rm ~/.config/provenance/ui-test-key`,
      stop the tunnel (Ctrl-C) and `git -C <your clone> worktree remove /tmp/prv-audit`. On the server:

      ```bash
      KEY_ID=$(sed -n 's/^key_id=\([^ ]*\).*/\1/p' /root/ui.out)
      dc run --rm --no-deps -T app python scripts/revoke_api_key.py "$KEY_ID"
      rm /root/ui.out
      ```
   6. Put the demo daily cap back to the value step 6.6.1 showed (empty, the default, here):

      ```bash
      sed -i 's|^DEMO_REQUESTS_PER_DAY=.*|DEMO_REQUESTS_PER_DAY=|' deploy/.env.prod
      dc up -d app
      dc exec -T app python -c "from app.core.config import get_settings; print(get_settings().demo_requests_per_day)"
      ```

      It must print `1500`: the value the running app uses. Then show the demo limiter is live after
      the recreate with a one-minute burst from inside the app: it waits for a fresh clock minute
      (the limiter's windows start on the minute) and sends 61 demo-key requests:

      ```bash
      dc exec -T app python - <<'EOF'
      import time, urllib.request as u, urllib.error as e
      time.sleep(62 - time.time() % 60)          # two seconds into a fresh minute
      codes, t0 = [], time.time()
      for _ in range(61):                        # /splits answers fast: the burst stays in the minute
          r = u.Request('http://localhost:8000/v1/companies/320193/splits', headers={'X-API-Key': 'demo'})
          try: codes.append(u.urlopen(r).status)
          except e.HTTPError as x: codes.append(x.code)
      print(codes.count(200), 'answered, then', codes[-1], '(%.1f s)' % (time.time() - t0))
      EOF
      ```

      It must print `60 answered, then 429` in well under a minute (0.6 s on a gate server limited
      to 60 a minute). A slower endpoint such as the overview can run past the minute's end and
      pass all 61: that is a probe that took too long, not a limiter that failed. (The 1,500-a-day
      cap itself is not probed: 1,501 requests at 60 a minute take 25 minutes; the setting read
      above covers it.)

## 7. Uptime monitor (OWNER)

Set up in step 6.2 (its checks created paused, its test notification in step 6.3), and turned on
in step 8.6.

## 8. Go live

1. **OWNER:** read the legal pages this server serves, before DNS, through the SSH tunnel
   (Conventions; nothing else can reach the app yet):
   1. Open the tunnel, and leave it running.
   2. In a browser on your computer, open `http://localhost:8000/legal/terms/`,
      `/legal/privacy/`, `/legal/acceptable-use/` and `/legal/data-sources/`. Check that they
      carry the operator's company name and registered address, and the fixes from the legal
      review (checklist A).
   3. Stop the tunnel with Ctrl-C.
2. **OWNER:** give the go to deploy.
3. **OWNER:** point the domain's A record (and AAAA, if the server has IPv6) at the server.
   Wait until `dig +short <domain>` returns the server's address.
4. Start Caddy: `dc up -d caddy`. It fetches the TLS certificate on the first request. Check that
   `curl -sI https://<domain>/healthz` shows `200` and a `strict-transport-security` header.
   Uptime monitors and link checkers send HEAD, so every kind of route must answer it as GET does
   (200, no body):

   ```bash
   for p in /healthz /readyz /v1/stats /v1/public/plans /companies/320193 /; do
     printf '%s %s\n' "$p" "$(curl -sI -o /dev/null -w '%{http_code}' https://<domain>$p)"
   done
   ```
5. **SEC-01 probe** through the public address, with a temporary key revoked right after:

   ```bash
   dc run --rm --no-deps -T app python scripts/create_api_key.py ops@<your domain> --plan enterprise \
     --label "SEC-01 probe" > /root/probe-key.out
   chmod 600 /root/probe-key.out
   KEY_ID=$(sed -n 's/^key_id=\([^ ]*\).*/\1/p' /root/probe-key.out)
   PROVENANCE_PROBE_KEY=$(sed -n 's/^API key (shown once): //p' /root/probe-key.out) dc run --rm \
     --no-deps -T -e PROVENANCE_PROBE_KEY app python scripts/security_probe.py \
     --base https://<domain> --out /dev/stdout > /root/probe.txt
   dc run --rm --no-deps -T app python scripts/revoke_api_key.py "$KEY_ID"
   rm /root/probe-key.out
   grep -c '^FAIL' /root/probe.txt
   ```

   The last command must print `0`, and `/root/probe.txt` must end with `13/13 passed` (the JSON
   record is written above that line). It uses up the server's own admin attempts for an hour,
   which is harmless.
6. Turn on the uptime monitor's two checks (created paused in step 6.2).
7. Check the first polls. After an hour,
   `dc logs --since 1h scheduler | grep -c '"level": "ERROR"'` should print `0`. Read the newest
   filing date:
   `curl -s https://<domain>/v1/stats | python3 -c "import json,sys; print(json.load(sys.stdin)['filings']['latest_filing_date'])"`.
   On a US business day, after filings begin (about 06:00 New York time), it should be today. At
   other times it should be the last business day. A date further back means the tracker has not
   caught up yet (see "The days between the dump and go-live"). Check it again after the next
   hourly run, and look at the scheduler's log if it hasn't moved.
8. **The next morning:** the first nightly ran at 02:30 UTC.
   `tail -3 /var/log/provenance-backup.log` must say `backup ok` for today's dump, and no backup
   alert came. `systemctl list-timers 'provenance-*'` shows the next runs. The scheduler also
   rebuilt the leadership withheld slots (once a UTC day; the tables came with the dump, seeded):
   `dc logs --since 24h scheduler | grep -c 'leadership_withheld refresh refused'` should print
   `0`, and the refresh must have run (a run that never happened also logs no refusal):
   `dc exec -T db sh -c 'psql -U "$POSTGRES_USER" -d "$POSTGRES_DB" -Atc "select name, value from
   job_state where name like '"'"'leadership_withheld.%'"'"'"'` must show `refreshed_on` as today
   (UTC) and `data_through` as today or yesterday, and `select count(*) from leadership_withheld`
   more than 0. A refusal keeps yesterday's rows and names its reason (a row's 8-K text gone, a row that
   would drop without a reason, or too many new 8-Ks without text): send it to the developer;
   nothing is lost. A WARNING line "kept N companies' rows" is normal: those companies have an
   8-K whose text could not be read yet, and their rows wait for it.
   **Read the stale override lines after every refresh** (QA and PM, 23 Dec):
   `dc logs --since 24h scheduler | grep 'slot overrides contradicted'` lists the slots whose hand-confirmed
   `withhold` line no longer applies because another person's newer Form 3/4/5 now holds the slot.
   Each one is served from the forms; send the list to the developer, who checks the new holder
   against the company's 8-Ks and updates or removes the line (app/data/leadership_slot_overrides.csv).

## Billing, MCP sign-in and the keyless MCP demo

**At launch** (PM, 23 Dec): billing **off** (`BILLING_PROVIDER` empty), OAuth sign-in for MCP
clients **off** (`OAUTH_ENABLED` empty, which is off in production) and the keyless MCP demo **on**
(`MCP_ANONYMOUS_DEMO` empty, which is on). `curl -s https://<domain>/v1/stats | python3 -c "import
json,sys; print(json.load(sys.stdin)['features'])"` shows the three as `'billing': False, 'oauth':
False, 'mcp_anonymous_demo': True`, and the site hides checkout and sign-in from them. Each switch
below is the owner's and the PM's call, one at a time, and each has its way back. Every step that
edits `deploy/.env.prod` ends with `dc up -d app scheduler`, so both read the new value.

### Switching billing on

1. The migration `1b8bf8fe9688` (the billing and OAuth tables and the nullable
   `api_keys.billing_plan` column) is already applied: it came with the
   commit. `dc run --rm migrate alembic current` prints the head, which comes after it.
2. The Stripe account, products, prices, launch coupons, customer portal and webhook endpoint exist
   in live mode (PAYMENTS_HANDOFF.md, "Runbook lines for go-live", steps 1 to 3; the owner's).
3. In `deploy/.env.prod`: `BILLING_PROVIDER=stripe`, `STRIPE_SECRET_KEY` (the live key),
   `STRIPE_WEBHOOK_SECRET`, **all six** `BILLING_PRICE_*` and the three `BILLING_LAUNCH_COUPON_*`.
   With a provider named and any of the six prices missing, the app refuses to start and names the
   missing variables (QA F-079); a missing launch coupon starts but logs a WARNING naming it (that
   plan's launch customers would pay list).
4. `dc run --rm --no-deps -T app python scripts/billing_catalog.py` must print
   `catalog matches plans.py` and exit 0 (2: billing is still off, and the line says why; 1: a
   mismatch, each one printed).
5. `dc up -d app scheduler`, then check: `dc logs --since 5m app | grep -i 'launch coupon'` prints
   nothing; `/readyz` answers 200; `/v1/stats` shows `'billing': True`.
6. Smoke: one real checkout on the cheapest plan with the owner's card, the key's plan changes,
   cancel in the portal, refund by hand (PAYMENTS_HANDOFF.md step 8).

**Way back:** blank `BILLING_PROVIDER` and `dc up -d app scheduler`. Every billing route answers 503
`billing_not_enabled` again and `/v1/stats` shows `'billing': False`. Customers' rows and their
keys' plans stay as they are. Stripe retries webhooks it could not deliver for up to three days, so
a switch back on within that time catches up; past it, run
`dc run --rm --no-deps -T app python scripts/billing_reconcile.py` after switching on (exit 0: all
read back).

### Switching MCP sign-in (OAuth) on

1. QA has passed OAuth on this commit (the PM says so in writing).
2. `OAUTH_ENABLED=true` in `deploy/.env.prod`, `dc up -d app scheduler`.
3. Check: `curl -s https://<domain>/.well-known/oauth-protected-resource` answers 200 with
   `"resource": "https://<domain>/mcp"`; `/v1/stats` shows `'oauth': True`. Sign in once from a
   real MCP client (Claude Code: `claude mcp add --transport http provenance https://<domain>/mcp`,
   then sign in when asked), call one tool, and revoke the agents' key on `/account/` afterwards.
4. Add llms.txt's OAuth section (ui's text) in the next deploy.

**Way back:** blank `OAUTH_ENABLED`, `dc up -d app scheduler`. Agents signed in by OAuth lose access
until it is on again; API keys and the demo work as before. Remove llms.txt's OAuth section with
it (ui's file).

### Ending the keyless MCP demo

Only together with the change to `site/llms.txt`'s `POST /mcp` line, in **one deploy**: that line
says a call without a key gets the demo key (ui owns the file and has the replacement text).

1. Commit ui's llms.txt change; build and deploy that commit (Updating to a new commit).
2. In the same deploy, `MCP_ANONYMOUS_DEMO=false` in `deploy/.env.prod`, `dc up -d app scheduler`.
3. Check a keyless call: `curl -s -o /dev/null -w '%{http_code}\n' -X POST https://<domain>/mcp -H
   'content-type: application/json' -d '{"jsonrpc":"2.0","id":1,"method":"tools/list"}'` prints
   `401`: with OAuth on it carries the sign-in challenge (`WWW-Authenticate: Bearer
   resource_metadata=...`); with OAuth off it is `missing_api_key` (QA F-083). The same call with
   `-H 'X-API-Key: demo'` still answers 200 (the demo key itself stays). `/v1/stats` shows
   `'mcp_anonymous_demo': False`.

**Way back:** blank `MCP_ANONYMOUS_DEMO`, `dc up -d app scheduler`, and put llms.txt's demo sentence
back in the next deploy.

## Updating to a new commit

Follow docs/runbook-migrations.md: dump first, build the image for the commit, run `migrate`,
then `dc up -d app scheduler current8k caddy`, and check `/readyz`. For rolling back, see the
same file.

## Image refresh

The base images are pinned by digest: Python in `deploy/Dockerfile`, and Postgres and Caddy in
`deploy/compose.prod.yml`. Once a month, or sooner for a security release:

1. On a machine with Docker, run `docker pull python:3.12-slim` (and `pgvector/pgvector:pg16`,
   `caddy:2-alpine`). Read each new digest with
   `docker image inspect --format '{{index .RepoDigests 0}}' <image>`.
2. Replace the digest in the file. Keep the same major version for Postgres: a new major needs a
   dump and restore, not a new image.
3. Run the full test gate, commit, and deploy as above. Caddy and Postgres restart with
   `dc up -d db caddy`. Postgres restarts take the API down for a few seconds.

## Disk

The operator alert fires when the disk is 80% full. What uses the disk:

- the database volume (`pgdata`): the largest, about 51 GB after the first load, and it grows
  with every day of filings;
- one local plain dump in `/var/backups/provenance` (the nightly keeps only the newest);
- Docker images: about 400 MB per app image, and every deployed commit leaves one;
- the `seccache` volume (raw SEC responses; it refills if lost);
- container logs, capped at 250 MB per service.

When the alert fires:

1. Look: `df -h /`, `docker system df`, `du -sh /var/backups/provenance`.
2. Remove app images of old commits, keeping the current tag and the one you would roll back to
   (`docker image prune -a` would remove the rollback image too, since no container runs it: do
   not use it). Set the two tags, list what would go, then remove it:

   ```bash
   KEEP_NOW=$(grep '^APP_IMAGE_TAG=' deploy/.env.prod | cut -d= -f2); KEEP_BACK=<the rollback tag>
   docker images provenance --format '{{.Tag}}' | grep -vxF -e "$KEEP_NOW" -e "$KEEP_BACK"
   docker images provenance --format '{{.Tag}}' | grep -vxF -e "$KEEP_NOW" -e "$KEEP_BACK" \
     | xargs -r -I{} docker rmi provenance:{}
   docker image prune -f   # only dangling layers; never -a
   ```
3. Never delete the database volume or the Storage Box copies to make room. Never delete the
   local dump while a backup is running.
4. If the database itself is the cause, the server needs more disk. **OWNER:** attach a Hetzner
   Volume, or resize to a larger server. That is a cost decision. The database moves to it with a
   dump and restore (section 5), with the API stopped.

## When something goes wrong

- **A backup alert.** Read the end of `/var/log/provenance-backup.log`. "database not reachable"
  means the `db` container is down (`dc ps`). An ssh error means the Storage Box key or its SSH
  support setting has changed. "the database looks empty or partial" means the database has no
  alembic version or under 1,000,000 filings: nothing was dumped or sent, and the Storage Box
  copies are untouched. Find out why before anything else (a restore not yet done, the wrong
  database), and never turn the check off to get a backup through. Once fixed, run step 4.5 again.
- **SEC halt.** After a 403 from SEC, the SEC readers stop machine-wide: a `sec-rate.halt` file
  in the `secstate` volume. Leave it in place until the cause is known (usually too many requests
  or a missing contact in `SEC_USER_AGENT`). The API keeps serving stored data meanwhile.
- **Restore after data loss.** See the next section.

## Restore after data loss

Every command is here, in order. Everything except accounts, keys, watches and usage can be
rebuilt from public sources, but those cannot, so restore before rebuilding anything.

0. **On a new server** (or when the disk did not survive), first:
   1. Redo sections 2 and 3, **except step 3.2's `API_KEY_PEPPER` and `WEBHOOK_SIGNING_SECRET`
      lines**: write those two back from your password manager instead (step 4.2), typed into this
      server's shell, never into chat or a file. `read -rs` shows nothing as you paste:

      ```bash
      read -rsp 'API_KEY_PEPPER: ' V && sed -i "s|^API_KEY_PEPPER=.*|API_KEY_PEPPER=$V|" deploy/.env.prod; unset V; echo
      read -rsp 'WEBHOOK_SIGNING_SECRET: ' V && sed -i "s|^WEBHOOK_SIGNING_SECRET=.*|WEBHOOK_SIGNING_SECRET=$V|" deploy/.env.prod; unset V; echo
      grep -c '^API_KEY_PEPPER=.\+' deploy/.env.prod; grep -c '^WEBHOOK_SIGNING_SECRET=.\+' deploy/.env.prod
      ```

      Both counts must print `1`. `ADMIN_TOKEN` and `POSTGRES_PASSWORD` may be made new (step 3.2's
      lines), and the SES credentials entered again (step 3.4).
   2. Redo section 4 without enabling the timers and without step 4.5 (the database is empty: the
      timers come on in step 7). Write the passphrase from your password manager into
      `/root/.config/provenance/backup-passphrase` with step 4.1's `install -m 600` line and an
      editor instead of the generator, and the canary key into
      `/root/.config/provenance/canary-key` the same way (step 5.10's file).
   3. Build the image for the deployed commit (step 5.1), with `APP_IMAGE_TAG` set from the
      checkout first (step 3.3), so the two agree.
   4. Start only the database, and wait until `dc ps` shows it healthy (step 5.2):
      `dc up -d db`. It starts empty; the restore below fills it.
   Then use the newest copy on the Storage Box (step 3 below), and come back for step 9 at the end.
1. Load the settings into the shell, and stop everything that writes:

   ```bash
   cd /opt/provenance
   dc() { docker compose -f deploy/compose.prod.yml --env-file deploy/.env.prod "$@"; }
   set -a; eval "$(grep -E '^(POSTGRES_USER|POSTGRES_DB|POSTGRES_PASSWORD|STORAGE_BOX_TARGET|STORAGE_BOX_PORT|STORAGE_BOX_SSH_KEY|BACKUP_PASSPHRASE_FILE)=' deploy/.env.prod)"; set +a
   dc stop app scheduler current8k
   PG=pgvector/pgvector@sha256:484e838076e04939d27d3e176e91c86eea96236126023be8d3059761122e579f
   ```

2. Pick the copy.
   - **On a new server**, step 0 is done: use the newest copy on the Storage Box (step 3).
   - **If the server's disk survived,** the newest nightly is in `/var/backups/provenance`,
     unencrypted (custom format, `-Fc`): `ls -l /var/backups/provenance/`. Set
     `DIR=/var/backups/provenance` and `DUMP=<that file's name>`, then go to step 4.
3. Fetch and decrypt the newest Storage Box copy:

   ```bash
   mkdir -p /root/restore && cd /root/restore
   SSH="ssh -p ${STORAGE_BOX_PORT:-23} -i $STORAGE_BOX_SSH_KEY"
   rsync -e "$SSH" --list-only "$STORAGE_BOX_TARGET/daily/"
   NAME=provenance-YYYY-MM-DD.dump.gpg   # the newest name in that list
   rsync -t --partial -e "$SSH" "$STORAGE_BOX_TARGET/daily/$NAME" .
   G=$(mktemp -d) && chmod 700 "$G"
   gpg --homedir "$G" --batch --pinentry-mode loopback --no-symkey-cache \
     --passphrase-file "$BACKUP_PASSPHRASE_FILE" --output "${NAME%.gpg}" --decrypt "$NAME"
   rm -rf "$G" "$NAME"
   DIR=/root/restore; DUMP=${NAME%.gpg}
   cd /opt/provenance
   ```

   A wrong passphrase stops gpg here, with nothing written.
4. Check that the dump is readable:
   `docker run --rm -v "$DIR":/d:ro $PG pg_restore --list "/d/$DUMP" | grep -c 'TABLE DATA'`
   must print a number near 80.
5. **On a new server, skip this step:** the database is new and empty (the container created it).
   Otherwise, put the damaged database aside, and create an empty one. Check `df -h /` first:
   keeping the damaged copy needs room for two databases (about 110 GB in all).

   ```bash
   # with room: keep it, renamed, until the restore checks out
   dc exec -T db psql -U "$POSTGRES_USER" -d postgres \
     -c "ALTER DATABASE \"$POSTGRES_DB\" RENAME TO damaged_$(date +%Y%m%d)"
   # without room, drop it instead:
   #   dc exec -T db dropdb -U "$POSTGRES_USER" --force "$POSTGRES_DB"
   dc exec -T db createdb -U "$POSTGRES_USER" "$POSTGRES_DB"
   ```

6. Restore with four jobs, and time it:

   ```bash
   time PGPASSWORD="$POSTGRES_PASSWORD" docker run --rm --network provenance_default -e PGPASSWORD \
     -v "$DIR":/d:ro $PG pg_restore -h db -U "$POSTGRES_USER" -d "$POSTGRES_DB" --jobs 4 \
     --no-owner --exit-on-error "/d/$DUMP"
   unset POSTGRES_PASSWORD PGPASSWORD
   ```

   Then refresh the planner's statistics, which a restore does not carry (QA F-107):
   `dc exec -T db vacuumdb -U "$POSTGRES_USER" -d "$POSTGRES_DB" --analyze --jobs 4`.
7. Migrate and start the stack: `dc run --rm migrate && dc up -d app scheduler current8k`. Then
   check `/readyz` as in step 5.8, and that the keys still work: the canary key must
   authenticate (a refusal means the pepper is not the one the keys were made with: stop, and
   write back the right `API_KEY_PEPPER` from step 4.2):

   ```bash
   A=$(docker inspect -f '{{range .NetworkSettings.Networks}}{{.IPAddress}}{{end}}' provenance-app-1)
   printf 'X-API-Key: %s\n' "$(cat /root/.config/provenance/canary-key)" \
     | curl -s -o /dev/null -w '%{http_code}\n' -H @- "http://$A:8000/v1/companies/search?q=apple"
   ```

   It must print `200`. The tracker catches up on filings since the dump by itself ("The days
   between the dump and go-live"). On a new server, now enable the backup timers (step 5.9) and
   run step 4.5.
8. Once the site and the status page look right, remove the spare copies:
   `dc exec -T db dropdb -U "$POSTGRES_USER" damaged_<date>` and `rm -rf /root/restore` (on a new
   server there is no damaged copy: only `rm -rf /root/restore`).
9. **On a new server, go live again.** It has a new IP address:
   1. **OWNER:** in the Hetzner Cloud firewall, allow SSH (TCP 22) from your own address to the new
      server, and TCP 80, TCP 443 and UDP 443 from anywhere (step 1.4).
   2. **OWNER:** point the domain's A record (and AAAA, if the server has IPv6) at the new server,
      and wait until `dig +short <domain>` returns its address (step 8.3).
   3. Start Caddy and check every kind of route answers HEAD as GET: `dc up -d caddy`, then the
      `curl -sI` check and the HEAD loop of step 8.4.
   4. Check the uptime monitor's two checks turn green again (step 6.2's monitor): `/healthz` and
      `/readyz` at the domain.
