# Moving a workspace from pg-nexus to the bundled PostgreSQL

Moves one workspace's database from an external server (pg-nexus) into the `postgres` container of its own stack.
Why: [ADR 012](../../docs/architecture/decisions/012-bundled-postgresql-and-backups.md). Uploads stay where they are.

The app is down from step 4 to step 6, which includes the CI run and the deploy. Do step 3 first: it is a full rehearsal
without downtime and shows how long the move takes. The old database is only read, so you can go back at any time.

Run the commands on the workspace server, in the repository checkout, with bash. Set these first; the names are
examples:

```bash
WS=workspace-a
STATE=/srv/labmango/$WS
PG=labmango-$WS-postgres
OLD_HOST=10.0.0.10; OLD_PORT=5432; OLD_USER=labmango; OLD_DB=labmango
read -rsp 'Password of the old database: ' PGPASSWORD; export PGPASSWORD
export PGSSLMODE=require
```

`require` encrypts the copy on its way. If the old server answers "server does not support SSL", everything would travel
readable: turn on TLS there, or, only if you trust the whole network between the two servers, set `PGSSLMODE=disable`.

`OLD_HOST` and `OLD_PORT` are the **PostgreSQL primary** (5432), not PgBouncer (6432): `pg_dump` needs one session with
its own settings, which transaction pooling does not give. The server's firewall and the old `pg_hba.conf` must allow
this server.

## 1. Start the empty container

`backend.sh edit $WS backend`: add `postgres` to `COMPOSE_PROFILES`, set `EXTERNAL_DATABASE=True` (the container runs but is
not in use yet; without it the deploy stops), and check that `POSTGRES_PORT` is free on the server.
`backend.sh edit $WS postgres`: set `POSTGRES_DB`, `POSTGRES_USER` (not `postgres`) and `POSTGRES_PASSWORD` for the new
database. **Leave `DATABASE_URL` as it is.** Commit, push and let it deploy. The app still uses pg-nexus, and backups of this
server still hold the uploads only.

Then **disable the `deploy` workflow** in GitHub (Actions, deploy, "..."): a push by someone else in step 4 or 5 would start the
app again in the middle of the copy.

## 2. Check the extensions

```bash
docker exec -e PGPASSWORD -e PGSSLMODE "$PG" psql -h "$OLD_HOST" -p "$OLD_PORT" -U "$OLD_USER" -d "$OLD_DB" -c '\dx'
```

Lab Mango needs `pg_trgm` and `btree_gist`; the container has both and the dump creates them. If the list shows an
extension that is not part of PostgreSQL itself, the restore stops at it: remove it from the old database first if
nothing uses it.

## 3. Copy the data (rehearsal, then for real)

Row counts of every table, saved as a query to run on both sides:

```bash
cat > "$STATE/counts.sql" <<'SQL'
SELECT relname, (xpath('/row/c/text()', query_to_xml(format('SELECT count(*) AS c FROM %I.%I', nspname, relname), false, true, '')))[1]::text
FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace
WHERE relkind = 'r' AND nspname = 'public' ORDER BY relname COLLATE "C";
SQL
```

Dump, load into a new empty database, compare. Go on to the next command only when the one before had no error:

```bash
(umask 077; docker exec -e PGPASSWORD -e PGSSLMODE "$PG" pg_dump -h "$OLD_HOST" -p "$OLD_PORT" -U "$OLD_USER" -d "$OLD_DB" --format=custom > "$STATE/move.dump") && ls -lh "$STATE/move.dump"
```

```bash
docker exec "$PG" sh -c 'dropdb --force -U postgres "$POSTGRES_DB" && createdb -U postgres -T template0 -O "$POSTGRES_USER" "$POSTGRES_DB"'
```

```bash
docker exec -i "$PG" sh -c 'pg_restore --exit-on-error --no-owner --no-privileges -U "$POSTGRES_USER" -d "$POSTGRES_DB"' < "$STATE/move.dump" && echo loaded
```

```bash
docker exec -i -e PGPASSWORD -e PGSSLMODE "$PG" psql -XAt -h "$OLD_HOST" -p "$OLD_PORT" -U "$OLD_USER" -d "$OLD_DB" < "$STATE/counts.sql" > "$STATE/counts-old.txt"
docker exec -i "$PG" sh -c 'psql -XAt -U "$POSTGRES_USER" -d "$POSTGRES_DB"' < "$STATE/counts.sql" > "$STATE/counts-new.txt"
wc -l "$STATE/counts-old.txt"; test -s "$STATE/counts-old.txt" && diff "$STATE/counts-old.txt" "$STATE/counts-new.txt" && echo "row counts are equal"
```

The load runs as `POSTGRES_USER`, so every table belongs to it and the old roles are not needed. Not as `postgres`: loading runs
functions of the dump. Roles, passwords and grants of pg-nexus do not move: recreate any extra role, for example a
read-only one for Grafana, and grant again after step 6: [Roles and grants](README.md#roles-and-grants).
In the rehearsal the app keeps writing, so a few counts may differ.

**Careful with `dropdb`:** it empties the *container's* database. Never run it after step 6.

## 4. Stop the app

```bash
docker stop "labmango-$WS-django" "labmango-$WS-celeryworker" "labmango-$WS-celerybeat"
docker stop "labmango-$WS-agent-command-signer"   # only with the profile agent-commands
```

## 5. Copy again

Repeat the last four commands of step 3. Now the row counts must be equal. If anything fails, start the app again on
pg-nexus with `docker start` and the same names.

## 6. Switch

`backend.sh edit $WS postgres`: point `DATABASE_URL` at `127.0.0.1:<POSTGRES_PORT>` with the new user, password and
database, and set `DB_PGBOUNCER_TRANSACTION_POOLING=False`. `backend.sh edit $WS backend`: remove `EXTERNAL_DATABASE`.
Enable the `deploy` workflow, commit, push and let it deploy. The deploy log must show
`Backing up`, because the bundled database now has data. Then sign in, open a booking and an uploaded picture, and run:

```bash
scripts/deploy/backend.sh backup "$WS" && scripts/deploy/backend.sh restore-test "$WS"
```

```bash
rm "$STATE/move.dump" "$STATE/counts.sql" "$STATE/counts-old.txt" "$STATE/counts-new.txt"; unset PGPASSWORD PGSSLMODE
```

Set up the [nightly backup](README.md#backup-and-restore) the same day: pg-nexus no longer protects this data.

## Going back

Set `DATABASE_URL` and `DB_PGBOUNCER_TRANSACTION_POOLING=True` back to the pg-nexus values, set `EXTERNAL_DATABASE=True`
in `.backend`, and deploy. Removing the container: [README](README.md#external-database). The old database is as it was at step 4: **everything entered after the switch is
missing there**. After more than a few hours, go back only by moving the data in the other direction, with the same
commands. Keep the old database, without letting anyone write to it, until the new one has run well for some weeks.

## Differences to expect

- The default image is Alpine, whose library sorts text by character code: capitals before small letters. pg-nexus
  uses Debian. To keep the Debian order set `POSTGRES_IMAGE=postgres:18.7` **before step 1**. Never switch an existing
  volume between the two: indexes on text would be wrong. Change it with a backup, an empty volume and a restore.
- No replica and no automatic failover: if this server is down, so is the workspace.
