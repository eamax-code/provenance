# Migrations runbook: the production stack (P2)

For the compose stack in `deploy/` (one Hetzner server; local staging is the same stack). Below,
`dc` means:

```bash
dc() { docker compose -f deploy/compose.prod.yml --env-file deploy/.env.prod "$@"; }
# local staging: docker compose -p provenance-staging -f deploy/compose.prod.yml \
#   -f deploy/compose.staging.yml --env-file deploy/.env.staging "$@"
```

**Set `APP_IMAGE_TAG` first.** Before any `dc` command, the env file's `APP_IMAGE_TAG` must name
an image that exists, built from a clean export of that commit (`git archive <commit>`, then
`docker build -f deploy/Dockerfile -t provenance:<commit> <export>`). If the image is missing,
compose builds it from `build: context: ..`, the working tree with whatever uncommitted work it
holds, under that tag (14 Dec, local staging: a read-only `alembic current` did this). Never
remove an image the env file still names.

**Local staging reads no SEC by default.** Its `scheduler` and `current8k` carry the
`sec-readers` profile, so `dc up -d` starts app, Caddy and the database only, and staging serves
the data it holds. One IP gets one SEC reader: on 13 Dec staging's scheduler read SEC beside this
Mac's jobs, and a missing-object 403 counted as a rate 403 halted it. Start the readers only when
a rehearsal needs live SEC, with nothing else on the machine reading, and stop them after:
`dc --profile sec-readers up -d scheduler current8k`, then `dc stop scheduler current8k`. On the
production server there is no profile: it is the one SEC reader, and local jobs stop once it is
live (docs/operations.md, "One SEC reader per IP").

## The rule

Migrations run before code. The `migrate` service runs `alembic upgrade head` and exits. `app`,
`scheduler` and `current8k` wait for it to finish successfully (`depends_on:
service_completed_successfully`). Every process also refuses to start on a schema that is not at
the code's head: `/readyz` answers 503 with a `schema` field, and jobs exit 2 with "schema
behind code" (docs/operations.md, "Migrations before code").

## Deploying a commit that adds a migration

1. Dump first, outside the server's disk:

   ```bash
   dc exec -T db sh -c 'pg_dump -U "$POSTGRES_USER" -Fc "$POSTGRES_DB"' > provenance-pre-<commit>.dump
   ```

   (the variables are the database container's own, so the quotes keep the host shell from
   expanding them). Check that `pg_restore --list` reads it, then copy it to the Storage Box.
2. Build the image for the commit and set `APP_IMAGE_TAG=<commit>` in `.env.prod`.
3. `dc run --rm migrate`, then `dc run --rm migrate alembic current`. It must print the new
   head.
4. `dc up -d app scheduler current8k caddy`.
5. Check that `/readyz` is ready, and that the status page shows today's filings once the poller
   has run.

A create-table-only migration is safe while jobs run. A migration that alters facts or
companies waits until no job holds their locks: stop `scheduler` and `current8k` first and
start them again after step 4.

## Rolling back

- **Code only (the commit has no migration):** set `APP_IMAGE_TAG` back to the previous commit
  and run `dc up -d app scheduler current8k`.
- **Code and schema:**
  1. `dc stop app scheduler current8k`.
  2. `dc run --rm migrate alembic downgrade <previous head>`. The previous head is the
     `down_revision` of the commit's migration; `alembic history` shows it.
  3. Set `APP_IMAGE_TAG` to the previous commit, then `dc up -d app scheduler current8k`.

  A downgrade drops what the migration added, with its data. Rows written since the deploy into
  a new table are lost.
- **A migration that changed data and went wrong:** restore the step 1 dump (operations.md,
  "Restore"). Then `alembic upgrade` to the previous head if needed.

## Tested

Up-and-down recorded only to head `b4d6f8a0c2e5` (10 Dec); the revisions since (through
`f4a6c8e0b2d3`, 23 Dec: create-only tables and an index) were applied up on local and staging but
not taken down and up again: TODO before the next schema change.

10 Dec 2026, on local staging (image `provenance:0d51866`, head `b4d6f8a0c2e5`, 95 revisions),
on a scratch database in the staging db container:
- `alembic upgrade head` from empty;
- `alembic downgrade base`, through every revision (only `alembic_version` left);
- `alembic upgrade head` again.

The schema after the round trip is identical to the first (`pg_dump -s`, 96 tables; the only
differing lines are pg_dump's random `\restrict` token). Record:
provenance-review/2026-12-10/prod/migtest.log and migtest_schema.diff.

Repeat this before deploying any new migration. The URL is derived inside the container, so no
password is typed or logged:

```bash
docker exec <db container> createdb -U <user> provenance_migtest
M='export DATABASE_URL="${DATABASE_URL%/*}/provenance_migtest";'
dc run --rm --no-deps -T migrate sh -c "$M alembic upgrade head"
docker exec <db container> pg_dump -U <user> -s -d provenance_migtest > before.sql
dc run --rm --no-deps -T migrate sh -c "$M alembic downgrade base && alembic upgrade head"
docker exec <db container> pg_dump -U <user> -s -d provenance_migtest > after.sql
diff before.sql after.sql   # only the \restrict lines
docker exec <db container> dropdb -U <user> provenance_migtest
```
