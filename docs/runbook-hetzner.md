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

## 1. Accounts and machines (OWNER)

1. Create the Hetzner account and add a payment method.
2. Order a **CPX32** server (Ubuntu 24.04, location of your choice) and a **Storage Box BX11** in
   the same location.
3. On your own computer, make an SSH key for the server if you don't have one
   (`ssh-keygen -t ed25519`). Add its public half when ordering the server.
4. In Hetzner Cloud, create a firewall for the server:
   - inbound TCP 22, from your own address only;
   - inbound TCP 80, TCP 443 and UDP 443, from anywhere.
5. In the Storage Box's settings, turn on **SSH support**. Note its user name (`u123456`) and
   host (`u123456.your-storagebox.de`).
6. Buy the domain. Don't point DNS at the server yet: that comes in section 8, after the checks.
7. For sign-in email, create the AWS account and SES SMTP credentials for your domain. Keep them
   for step 3.4.

## 2. Prepare the server

1. Log in: `ssh root@<server address>`.
2. Update and turn on security updates:
   `apt update && apt -y upgrade && apt -y install unattended-upgrades rsync gnupg python3`.
3. Turn off password logins: in `/etc/ssh/sshd_config` set `PasswordAuthentication no`, then
   `systemctl restart ssh`. Before you close this session, check from a second terminal that your
   key still logs in.
4. Install Docker Engine and the compose plugin from Docker's own apt repository (Docker's
   "Install Docker Engine on Ubuntu" page). Check it with `docker compose version`.
5. Get the code. **OWNER:** add a read-only deploy key for `eamax-code/provenance` on GitHub, from
   a key made on the server (`ssh-keygen -t ed25519 -f /root/.ssh/github_deploy`). Then:

   ```bash
   GIT_SSH_COMMAND="ssh -i /root/.ssh/github_deploy" \
     git clone git@github.com:eamax-code/provenance.git /opt/provenance
   cd /opt/provenance && git checkout <commit to deploy>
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

   Leave `ADMIN_TOKEN` empty if you want the admin route off.
3. Fill in the rest with an editor (`nano deploy/.env.prod`). Each name's comment in the file
   says what it is:
   - `APP_IMAGE_TAG`: the commit you checked out, for example `2c709dc`.
   - `SITE_DOMAIN`: the host name, for example `provenance.example`.
   - `PUBLIC_BASE_URL`: `https://` plus that host name.
   - `POSTGRES_USER` and `POSTGRES_DB`: `provenance`.
   - `SEC_USER_AGENT`: `Provenance/1.0 contact=<a mailbox you read>`. SEC asks for a real
     contact, and the app refuses a placeholder.
   - `LOG_LEVEL=INFO` and `LOG_JSON=true`.
   - `ALERT_WEBHOOK_URL`: a Slack or Discord incoming webhook. App alerts, backup failures and
     missing nightly backups all post there. Point the uptime monitor (section 7) at the same
     channel.
   - `CHAT_ENABLED` and the `LLM_*` names: **leave all of them empty.** Chat and the language
     model are off at launch. The app refuses to start with a model address or key set while
     `LLM_ENABLED` is false. See docs/operations.md, "Chat and the language model in
     production": while the model is off, new officer changes from 8-K item 5.02 are not
     extracted, and a daily operator alert says so.
   - `NEWS_ENABLED`: leave it empty (off), or `NEWS_PROVIDER=gdelt`. `google_rss` is refused.
4. Sign-in email (SES): `EMAIL_PROVIDER=smtp`, `EMAIL_FROM` (an address on your verified
   domain), `SMTP_HOST` (`email-smtp.<region>.amazonaws.com`), `SMTP_PORT=587`,
   `SMTP_USE_TLS=true`, and the SES SMTP user name and password from step 1.7.
5. Check the file without printing values: `grep -c '=$' deploy/.env.prod` counts the names still
   empty. `dc config -q` must print nothing.

## 4. Backups

The nightly job (`deploy/backup_prod.py`, systemd timer at 02:30 UTC) dumps the database,
encrypts it with a passphrase, sends it to the Storage Box, and keeps 7 daily and 4 weekly
copies there. An hourly check alerts when no backup has succeeded for 26 hours. A failed night
alerts at once.

1. The passphrase. Make it on the server, root-only:

   ```bash
   mkdir -p /root/.config/provenance
   install -m 600 /dev/null /root/.config/provenance/backup-passphrase
   python3 -c 'import secrets; print(secrets.token_urlsafe(48))' \
     > /root/.config/provenance/backup-passphrase
   ```

   Set `BACKUP_PASSPHRASE_FILE=/root/.config/provenance/backup-passphrase` in
   `deploy/.env.prod`. The backup refuses a passphrase file that others can read.
2. **OWNER: keep a second copy of the passphrase offline, in your password manager.** Without it
   every offsite backup is unreadable. If the server is lost, the copy on it is lost too. Show it
   once to copy it (`cat /root/.config/provenance/backup-passphrase`), then clear the terminal.
3. The Storage Box key and folder:

   ```bash
   ssh-keygen -t ed25519 -N '' -f /root/.ssh/storagebox
   ssh-copy-id -p 23 -s -i /root/.ssh/storagebox.pub u123456@u123456.your-storagebox.de
   echo "mkdir provenance" | sftp -P 23 -i /root/.ssh/storagebox u123456@u123456.your-storagebox.de
   ```

   In `deploy/.env.prod` set:
   - `STORAGE_BOX_TARGET=u123456@u123456.your-storagebox.de:provenance`;
   - `STORAGE_BOX_PORT=23`;
   - `STORAGE_BOX_SSH_KEY=/root/.ssh/storagebox`.

   Leave `BACKUP_DIR` and `BACKUP_STATE` empty for the defaults: `/var/backups/provenance`
   holds one plain local dump, and `/var/lib/provenance/backup-state.json` records the last
   good run.
4. Install the timers and the log rotation:

   ```bash
   cp deploy/systemd/provenance-backup*.service deploy/systemd/provenance-backup*.timer /etc/systemd/system/
   systemctl daemon-reload
   systemctl enable --now provenance-backup.timer provenance-backup-check.timer
   cp deploy/logrotate/provenance /etc/logrotate.d/provenance
   systemctl list-timers 'provenance-*'
   ```

   Both timers must be listed. The backup log is `/var/log/provenance-backup.log`, rotated
   weekly with 8 kept. Container logs are capped by compose (5 files of 50 MB each).
5. After the data is loaded (section 5), run one backup by hand and read the log's last line:
   `systemctl start provenance-backup.service; tail -3 /var/log/provenance-backup.log`. It must
   say `backup ok`.

**The SEC cache is never exported.** The `seccache` volume holds raw SEC submissions, including
individual filers' addresses. It is a cache: never parsed for those addresses and never served.
It is not part of any backup, dump, support bundle or shared volume, and it must stay that way.
Never copy it off the server. If it is lost, it refills from SEC.

## 5. First start and the data

1. Build the image for the checked-out commit, from the repository root:
   `docker build -f deploy/Dockerfile -t provenance:$(git rev-parse --short HEAD) .`.
   The tag must equal `APP_IMAGE_TAG`.
2. Start only the database: `dc up -d db`, then wait for `dc ps` to show it healthy.
3. **OWNER, from the computer holding the P3 dump** (`provenance-backups/p3-2026-12-10T2258Z/`,
   6.2 GB, with `manifest.json` and `SHA256SUMS`): copy it to the server.

   ```bash
   rsync -a --partial provenance-backups/p3-2026-12-10T2258Z/ root@<server>:/srv/p3/
   ```

4. Check it arrived whole: `cd /srv/p3 && sha256sum -c SHA256SUMS | grep -vc ': OK$'` must print
   `0`. Then `cd /opt/provenance`.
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
   The last line must start with `ok`.
7. Migrations, then the rest of the stack, but not Caddy yet:
   `dc run --rm migrate && dc up -d app scheduler current8k`.
8. Check the API from inside the server:
   `dc exec app python -c "import urllib.request as u; print(u.urlopen('http://localhost:8000/readyz').read())"`.
   It must print `{"status":"ready"}`.

## 6. Checks before anyone can reach it

Do all of these before DNS (section 8). The checklist has a line for each.

1. **Restore drill at full size.** Run one backup (step 4.5). Then restore the newest Storage Box
   copy into a throwaway database, and serve the API from it:

   ```bash
   set -a; eval "$(grep -E '^(STORAGE_BOX_[A-Z_]+|BACKUP_PASSPHRASE_FILE)=' deploy/.env.prod)"; set +a
   python3 deploy/restore_drill.py --api-image provenance:$(git rev-parse --short HEAD) \
     --env-file deploy/.env.prod --record /root/drill-$(date +%F).json
   ```

   It must end with `ok`. Write the restore time from the record into the checklist. The drill
   cleans up after itself.
2. **A test alert, sent and received.**

   ```bash
   set -a; eval "$(grep -E '^ALERT_WEBHOOK_URL=' deploy/.env.prod)"; set +a
   python3 -c "import sys; sys.path.insert(0, 'deploy'); import backup_prod as b; b.alert('test alert from the runbook')"
   ```

   Check that it reached the channel. Then send the uptime monitor's own test notification
   (section 7).
3. **Load test on the real data, at 2 workers.** Use a temporary key, and revoke it right after:

   ```bash
   dc run --rm --no-deps -T app python scripts/create_api_key.py ops@<your domain> --plan enterprise \
     --label "P6 load test" > /root/load.out
   chmod 600 /root/load.out
   KEY_ID=$(sed -n 's/^key_id=\([^ ]*\).*/\1/p' /root/load.out)
   PROVENANCE_LOAD_KEY=$(sed -n 's/^API key (shown once): //p' /root/load.out) dc run --rm --no-deps -T \
     -e PROVENANCE_LOAD_KEY app python scripts/load_smoke.py --base http://app:8000 --rps 25 \
     --seconds 240 --endpoints "search names,company,graph depth 1,graph depth 2,filings,calendar,market calendar" \
     > /root/p6-load.json
   dc run --rm --no-deps -T app python scripts/revoke_api_key.py "$KEY_ID"
   rm /root/load.out
   ```

   In `/root/p6-load.json` no endpoint may have a 5xx under `errors`. Compare the p95 values with
   docs/operations.md, "P6 load test".
4. **Security headers and limits.** After Caddy is up (section 8, step 3), run the SEC-01 probe
   against the public address. Make a temporary key as in step 3, labelled "SEC-01 probe", then:

   ```bash
   PROVENANCE_PROBE_KEY=$(sed -n 's/^API key (shown once): //p' /root/load.out) dc run --rm \
     --no-deps -T -e PROVENANCE_PROBE_KEY app python scripts/security_probe.py \
     --base https://<domain> --out /tmp/probe.json
   dc run --rm --no-deps -T app python scripts/revoke_api_key.py "$KEY_ID"
   rm /root/load.out
   ```

   Every line must say PASS. It uses up the server's own admin attempts for an hour, which is
   harmless.

## 7. Uptime monitor (OWNER)

1. Pick an external uptime monitor (any with a free tier that can post to Slack or Discord).
2. Add two checks every minute: `https://<domain>/healthz` (must be 200) and
   `https://<domain>/readyz` (must be 200 with `"ready"`).
3. Send alerts to the same channel as `ALERT_WEBHOOK_URL`.
4. Send its test notification, and check that it arrives.

## 8. Go live

1. **OWNER:** read the legal pages on the running site and give the go to deploy.
2. **OWNER:** point the domain's A record (and AAAA, if the server has IPv6) at the server.
   Wait until `dig +short <domain>` returns the server's address.
3. Start Caddy: `dc up -d caddy`. It fetches the TLS certificate on the first request. Check that
   `curl -sI https://<domain>/healthz` shows `200` and a `strict-transport-security` header.
4. Turn on the uptime monitor (section 7).
5. Watch the first poll: within the hour, `/v1/stats` should show today's filings, and
   `dc logs --since 1h scheduler | grep -c '"level": "ERROR"'` should print `0`.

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
2. Remove app images of old commits that no container uses: `docker image prune -a` removes every
   image without a container. Keep the current tag and the one you would roll back to.
3. Never delete the database volume or the Storage Box copies to make room. Never delete the
   local dump while a backup is running.
4. If the database itself is the cause, the server needs more disk. **OWNER:** attach a Hetzner
   Volume, or resize to a larger server. That is a cost decision. The database moves to it with a
   dump and restore (section 5), with the API stopped.

## When something goes wrong

- **A backup alert.** Read the end of `/var/log/provenance-backup.log`. "database not reachable"
  means the `db` container is down (`dc ps`). An ssh error means the Storage Box key or its SSH
  support setting has changed. Once fixed, run step 4.5 again.
- **SEC halt.** After a 403 from SEC, the SEC readers stop machine-wide: a `sec-rate.halt` file
  in the `secstate` volume. Leave it in place until the cause is known (usually too many requests
  or a missing contact in `SEC_USER_AGENT`). The API keeps serving stored data meanwhile.
- **Restore after data loss.** Stop `app scheduler current8k`. Restore the newest nightly as in
  step 5.5 (the drill shows how to fetch and decrypt it). Run `migrate`, then start the stack
  again. Everything except accounts, keys, watches and usage can be rebuilt from public sources.
