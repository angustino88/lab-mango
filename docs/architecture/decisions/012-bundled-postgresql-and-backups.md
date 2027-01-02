# ADR 012 — PostgreSQL in the workspace stack, uploads on disk, and backups

- Status: **Accepted** (repository owner, 2026-12-30). Still open: the points marked "for the owner to confirm" below.
- Date: 2026-12-29
- Risk: T2 (infrastructure, data retention)
- See also: [ADR 013](013-scheduled-backups-to-a-bucket.md) (proposed), a container that makes the backups on a schedule and saves them on another machine
- Scope: `docker-compose.prod.yml`, `nginx/templates/default.conf.template`, `scripts/deploy/`, `.envs/.production/*.example`

## Context

Lab Mango usually runs on one server with one or a few workspaces. The production template pointed at pg-nexus, a
separate Patroni and PgBouncer cluster that someone has to run. The stack could start its own PostgreSQL, but with default
settings (100 connections, while one workspace may open 220), no health check and no backup. Uploaded files had no
volume: with `USE_MINIO=False` the container could not even create its media folder.

## Decision

1. **The database runs in the workspace's Compose stack by default** (profile `postgres`), one container per workspace.
   An external database stays possible by configuration. If a container or volume of the workspace exists but the
   configuration does not use it, `deploy` and `backup` stop unless `EXTERNAL_DATABASE=True` says it is on purpose.
2. **No PgBouncer.** The app's own pool bounds the connections, and `max_connections=300` covers them.
3. **Uploads live in `$LABMANGO_DATA_DIR/<workspace>/media`**, mounted into the web and Celery containers.
4. **The app's database user is no superuser.** It owns the database. The administrator has no password and can log in only
   inside the container, because the app containers read the same settings file. Nothing in the app's database runs as the
   administrator: a restore loads the dump as the app's user, and its grants one by one afterwards.
5. **nginx serves an allowlist of two upload folders** and mounts only those. Certificates, RDP files, documents, ticket
   attachments, 5S photos and license pictures are not on it. Accepted risk below.
6. **`backend.sh` makes, verifies, tests and restores backups** with `pg_dump` and `tar`, and takes one before every deploy.
   With an external database it backs up the uploads and warns, instead of refusing, so the uploads are still protected.
7. **A restore loads the data beside the live data and swaps by renaming**, so a failure never leaves half of each.
   After a power cut in the middle a marker file stops `deploy`, `backup`, `restore`, `restart` and `down` until someone has looked.

## Alternatives

| Alternative | Why not |
| --- | --- |
| Keep pg-nexus as the default | Failover and point-in-time recovery, but a second system to run for a single server |
| Point-in-time recovery (WAL archive, pgBackRest) | Would lose minutes instead of up to a day. More to operate; the next step if a day is too much |
| Copy the data volume | Not consistent while running, and tied to one PostgreSQL version |
| Serve uploads through Django with a permission check | The right long-term answer for 5S photos, but an API change |

## Consequences

- **For the owner to confirm:** up to 24 hours of data can be lost, and only if someone schedules the nightly backup and the copy to another machine. Both
  are manual steps on each server.
- If the server is down, the workspace is down. There is no replica.
- Database, app and backups share one disk. A backup refuses to start when it would leave less than 1 GB free.
- **Accepted risk, for the owner to confirm:** resource pictures, avatars and 3D models can be opened without signing in by anyone who
  has the exact URL, also after the person lost access. The name contains a random part, so it cannot be guessed. A
  permission check needs an API change.
- A restore also brings back accounts, roles and tokens that were revoked since the backup. The deployment guide lists what to check.
- Backups are not encrypted and keep deleted personal data until they are deleted themselves. **For the owner to confirm:** who may
  read them, and how long copies are kept.
- Behind the router nothing serves pictures and 3D models unless MinIO is used.
- Roll back by pointing `DATABASE_URL` at the external database again; data entered in between has to be moved.
