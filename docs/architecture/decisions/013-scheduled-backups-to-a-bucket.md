# ADR 013 — Scheduled backups to a bucket

- Status: **Proposed**
- Date: 2027-01-02
- Risk: T2 (infrastructure, data retention, new external system, new dependency)
- Scope: `docker-compose.prod.yml` (service `backup`), `compose/production/backup/`, `scripts/deploy/`, `.envs/.production/.backend.example`

## Context

[ADR 012](012-bundled-postgresql-and-backups.md) made backups possible, but the nightly run and the copy to another machine are manual steps on
each server: a cron job and `BACKUP_COPY_TO`. If nobody does them, a broken disk loses everything. The owner's other app,
meas-viewer, saves to MinIO from a container, and the owner asked for the same here.

## Decision

1. **A container per workspace, off by default** (Compose profile `backup`). It saves the database and the uploads to a
   bucket of MinIO or another S3 storage at the times of `BACKUP_SCHEDULE`. Missed runs are made up.
   Failed ones are repeated after 15 minutes, then after longer and longer pauses of at most 4 hours.
2. **The format of `backend.sh backup`**, one folder per backup: `<workspace>/<id>/`. `fetch` downloads one, and the existing
   `restore-test` and `restore` do the rest. There is no second way to restore.
3. **`SHA256SUMS` is uploaded last.** A folder without it is unfinished and is never listed or fetched.
4. **The workspace's lock is held while the data is read, not while it is uploaded.** `restore` stops the container.
   Reading may take 1 hour and the whole backup `BACKUP_S3_MAX_HOURS`, so that a database or bucket that hangs neither blocks
   deploys for long nor looks healthy.
5. **An empty server saves nothing.** If the bucket already has backups, that is an error, so that an empty database never
   replaces the good ones.
6. **Retention after a good upload only**: what is older than `BACKUP_S3_KEEP_DAYS` is deleted, but the newest 3 and the newest
   one with a database stay. With `0`
   nothing is deleted, and the key needs no right to delete.
7. **Few rights**: no Docker socket, no state folder, no `.django`. It runs as the owner of the uploads, never as root, and without any
   capability. Read-only root file system. Only this container gets the keys of the bucket.
8. **An upload that failed is deleted from the bucket**, if the bucket answers and the key may delete.

Decided by the repository owner on 2027-01-02. This does not accept the ADR as a whole:

- **Backups are kept for 14 days** (`BACKUP_S3_KEEP_DAYS=14`, the default). The exceptions of point 6 stay longer.
- **Only administrators may read the bucket.** The key of a server is the one exception: it can read the backups of its own
  workspace, because the list and `fetch` need that.

## Alternatives

| Alternative | Why not |
| --- | --- |
| Cron and `BACKUP_COPY_TO` | Still works. But it needs cron, an SSH key or a mounted share, and working mail on every server |
| pgBackRest or a WAL archive (point-in-time recovery) | Would lose minutes instead of hours. More to operate, a second way to restore, and the uploads need their own solution. The next step if the schedule is not enough |
| Send only new and changed files, as meas-viewer does | Much less traffic with many uploads, but a restore must put the files of one time together, and one damaged file is missing in every backup. Full copies fit the sizes of today |
| Root with the capability `DAC_READ_SEARCH`, to read files of every owner | With it a container can open files of the server that are not mounted into it, such as the secrets of other workspaces |
| Run `backend.sh` in a container with the Docker socket | The least new code, but that socket is root on the server |

## Dependency record (AGENTS.md rule 7)

- **Purpose:** rclone copies, lists and deletes files in the bucket. It uploads large files in parts, compares checksums and takes its keys from the environment.
- **Alternatives considered:** the MinIO client `mc` (made for MinIO first, while meas-viewer already uses
  rclone); the AWS CLI (needs Python, much larger); `curl` with its own signatures (no upload in parts).
- **Where:** only in the backup image, from Alpine's package repository, MIT licence. Not in `uv.lock`, not in the app image.
  The version follows the Alpine release of the pinned base image, because Alpine removes older packages.
- **Maintenance owner:** the repository owner. Update by raising the base image version. Dependabot does not watch it.

## Consequences

- Up to the time between two runs can still be lost, and there is no point-in-time recovery.
- Every backup is a full copy: traffic and space grow with the size of the uploads.
- The server needs room for one more copy while a backup is made.
- With the profile on, a deploy also builds the backup image. That needs Alpine's package mirror, so the deploy fails when the
  mirror cannot be reached and the image is not in the build cache.
- A deploy of a new commit replaces the container. That ends a running upload, and the backup is made again.
- **For the owner to confirm:** nobody is told when a backup fails. The container becomes `unhealthy`; something has to watch that.
- **For the owner to confirm:** whether the bucket has versioning or object lock. Deleted backups then stay as old versions until a
  lifecycle rule removes them, so the data lives longer than 14 days.
- Backups are not encrypted: whoever may read the bucket can read all data.
- Roll back: take `backup` out of `COMPOSE_PROFILES` and deploy. The bucket is not touched, and no data format or schema changes.
