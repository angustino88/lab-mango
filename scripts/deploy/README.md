# Deploying workspace backends

One repository, one backend per workspace. You change code or configuration, push to `main`, and
every workspace server redeploys itself once CI passes. Nobody edits files on the servers.

```text
Developer ── git push ──► GitHub: ci ──► deploy workflow
                                           ├─ job workspace-a ─► runner on workspace-a server ─► decrypt with its key ─► docker compose up
                                           ├─ job workspace-b ─► runner on workspace-b server ─► ...
                                           └─ job workspace-c ─► runner on workspace-c server ─► ...
```

## Layout

```text
.sops.yaml                          who can decrypt which workspace (public keys, committed)
.envs/.production/
├── .backend.example                templates
├── .django.example
├── .postgres.example
├── workspace-a/
│   ├── .backend.enc                ports, profiles, BACKEND_ID         (encrypted)
│   ├── .django.enc                 Django settings                     (encrypted)
│   └── .postgres.enc               database settings                   (encrypted)
├── workspace-b/ ...
└── workspace-c/ ...
docker-compose.prod.yml             one stack per workspace
scripts/deploy/backend.sh           init / encrypt / edit / deploy / logs ...
scripts/deploy/backup.sh            backup and restore, used by backend.sh
.github/workflows/deploy.yml        automatic deploy through self-hosted runners
```

On each server, outside the checkout:

```text
/etc/labmango/age.key               the server's private key (only decrypts its own workspace)
/srv/labmango/<workspace>/
├── .backend .django .postgres      decrypted on every deploy (mode 600)
├── staticfiles/                    collectstatic output
├── media/                          uploaded files (USE_MINIO=False)
├── backups/                        database and uploads (mode 700)
└── ssl/server.crt, server.key      only for workspaces using the nginx profile
/srv/labmango/ca-certificates/*.crt optional extra CA certificates added to the image
```

Every workspace is its own Compose project `labmango-<workspace>` with containers
`labmango-<workspace>-django`, `-celeryworker`, `-celerybeat`, `-redis`, and optionally `-nginx`,
`-postgres` and `-agent-command-signer`, image `labmango-backend:<workspace>`, its own Redis and volumes. Workspaces can share
a server when their ports in `.backend` differ; `deploy` refuses a clash with a workspace that runs there.

## Access model

`.sops.yaml` encrypts each workspace folder to the admins plus that workspace's server key:

| Who | Can decrypt |
|---|---|
| Admin / developer keys | every workspace |
| workspace-a server key | workspace-a only |
| workspace-b server key | workspace-b only |
| workspace-c server key | workspace-c only |
| GitHub, CI logs, anyone with repo read access | nothing |

The private keys never go to GitHub: decryption happens on the server, inside the deploy job.

## One-time setup

### 1. Admin key (each person who edits configuration)

```bash
mkdir -p ~/.config/sops/age && age-keygen -o ~/.config/sops/age/keys.txt
```

The printed `age1...` public key goes into `.sops.yaml`. SOPS finds this private key automatically.
Install `sops` and `age` first: [scripts/sops/README.md](../sops/README.md).

### 2. Each workspace server

Requirements: Docker with Compose 2.20.2 or newer, `sops`, `git`, `curl`; `rsync` for copying backups to another machine.

```bash
sudo mkdir -p /etc/labmango /srv/labmango
```

```bash
sudo age-keygen -o /etc/labmango/age.key
```

Give the deploy user (the runner's user, which must be in the `docker` group) ownership:

```bash
sudo chown -R <runner-user> /etc/labmango /srv/labmango && sudo chmod 600 /etc/labmango/age.key
```

Put the printed public key in `.sops.yaml` for that workspace. For workspaces using the `nginx`
profile, copy `server.crt` and `server.key` to `/srv/labmango/<workspace>/ssl/`.

### 3. Self-hosted runner on each server

In GitHub: **Settings → Actions → Runners → New self-hosted runner**, follow the Linux steps on the
server, and give it the label `labmango-<workspace>` (e.g. `labmango-workspace-a`). Install it as a
service (`sudo ./svc.sh install <runner-user> && sudo ./svc.sh start`). The runner only makes
outbound HTTPS connections to GitHub; the server needs no open inbound port. A server that hosts
two workspaces gets both labels.

Optional: under **Settings → Environments**, add required reviewers to `workspace-a`, `workspace-b`, `workspace-c`
to approve each production deploy.

### 4. Recipients file

```bash
cp .sops.yaml.example .sops.yaml
```

Replace the placeholder keys and workspace names, then commit `.sops.yaml`.

### 5. Create each workspace's configuration

```bash
scripts/deploy/backend.sh init workspace-a
```

Fill in every `replace-with-*` value in `.envs/.production/workspace-a/.backend`, `.django` and
`.postgres` (plaintext, git-ignored), then encrypt. This deletes the plaintext:

```bash
scripts/deploy/backend.sh encrypt workspace-a
```

Repeat for `workspace-b` and `workspace-c`, then commit `.envs/.production/*/*.enc` and push.

## Everyday use

Change a value (opens your editor on the decrypted file, saves it encrypted):

```bash
scripts/deploy/backend.sh edit workspace-b django
```

Commit and push to `main`: CI runs, then every workspace redeploys. To deploy only some
workspaces, or without a code change, use **Actions → deploy → Run workflow** and enter e.g.
`workspace-a,workspace-c`. To limit automatic deploys, set the repository variable `DEPLOY_WORKSPACES`
(e.g. `workspace-a,workspace-b`); unset means all workspaces.

Each deploy decrypts the configuration, builds the image from the pushed commit, backs up the bundled
database and the uploads (a failed backup stops the deploy), starts the stack,
and fails the job unless `/health/ready` answers 200 (the app and its database are up) within 15
minutes. The job fails sooner when the container stops or keeps crashing.

On a server, for diagnosis:

```bash
scripts/deploy/backend.sh ps workspace-a
```

```bash
scripts/deploy/backend.sh logs workspace-a -f django
```

```bash
scripts/deploy/backend.sh deploy workspace-a
```

`down <workspace>` stops a workspace and keeps its database volume and uploads.

## Database

By default the workspace runs its own PostgreSQL 18 container (`postgres` in `COMPOSE_PROFILES`), reachable only from
the server itself. The first start creates the database and the app's user from `POSTGRES_*` in `.postgres`; changing
`POSTGRES_PASSWORD` later does not change the database. Memory, connections and image are optional settings in
`.backend`; their defaults suit a server with 8 GB or more. Changing one restarts the database at the next deploy.

The app's user owns the database but is no superuser. To look at the data, use it:

```bash
docker exec -it labmango-workspace-a-postgres sh -c 'psql -U "$POSTGRES_USER" -d "$POSTGRES_DB"'
```

The administrator `postgres` has no password and works only inside the container. Use it for roles and whole databases, connected to
the database `postgres`. **Do not open the app's database as `postgres`:** the app's user can leave functions there that would
then run with administrator rights.

```bash
docker exec -it labmango-workspace-a-postgres psql -U postgres -d postgres
```

([A database from the first version](#a-database-from-the-first-version) has no role `postgres`; there `POSTGRES_USER` is the
administrator.)

### External database

An external database still works: leave `postgres` out of `COMPOSE_PROFILES` and use the pg-nexus lines of the
`.postgres` template. **`backend.sh` never backs it up**: whoever runs that database must, and nothing here reminds you.
`backup`, `restore` and the backup before a deploy then cover the uploads only. With MinIO as well there is nothing to
back up on this server, `backup` fails and says so: do not schedule it.

Moving existing data into the container: [move-to-bundled-postgres.md](move-to-bundled-postgres.md). Moving away from it:

1. Move the data, change `DATABASE_URL`, take `postgres` out of `COMPOSE_PROFILES`, and set `EXTERNAL_DATABASE=True` in
   `.backend`. Without that setting `deploy` and `backup` stop while the old container or its volume exists, because a
   typing error in the configuration looks the same.
2. Deploy. It warns that the old container still runs: `docker stop labmango-workspace-a-postgres`, then `docker rm` the same
   name. The data stays in the volume `labmango-workspace-a_postgres_data`; the backups made before stay too.

### First deploy with this version

- Tasks waiting in Redis at that moment are lost once: Redis had no volume before.
- Uploads made with `USE_MINIO=False` were inside the container and disappeared with every deploy; from now on they stay.
- The volume `labmango-<workspace>_postgres_data_backups` is no longer used and stays behind. Look into it before you remove it.

### A database from the first version

A PostgreSQL container that was started before this version made the app's user a superuser. It keeps working, and
`deploy` warns. To change it, load the data into a new volume. The app is down for the whole time, a few minutes plus
the restore:

```bash
WS=workspace-a; V=labmango-${WS}_postgres_data
docker stop "labmango-$WS-django" "labmango-$WS-celeryworker" "labmango-$WS-celerybeat"
docker stop "labmango-$WS-agent-command-signer"   # only with the profile agent-commands
scripts/deploy/backend.sh backup "$WS" && scripts/deploy/backend.sh restore-test "$WS" && scripts/deploy/backend.sh backups "$WS"
```

Go on only when both passed, and note the name of the newest backup. Then keep a copy of the old volume and start with an empty one:

```bash
scripts/deploy/backend.sh down "$WS"
docker run --rm --network none -v "$V:/from:ro" -v "${V}_old:/to" postgres:18.7-alpine cp -a /from/. /to/ && docker volume rm "$V"
scripts/deploy/backend.sh deploy "$WS" && scripts/deploy/backend.sh wait-ready "$WS"
scripts/deploy/backend.sh restore "$WS" <the backup>
```

Remove `${V}_old` when everything has run well for some weeks.

## Uploaded files

With `USE_MINIO=False` uploads are in `/srv/labmango/<workspace>/media`, shared by the web and Celery containers.
Private files (certificates, procurement documents, ticket attachments) are downloaded through the API, which checks
permissions. nginx accepts uploads up to 26 MB, enough for the largest file the API takes (25 MB).

Pictures and 3D models are shown by URL, and only the `nginx` profile serves those: resource pictures and avatars
(`resources/`, without license pictures) and `visual_models/`. Every other path under `/media/` is 404. These files are
open to anyone who has the exact URL; the names contain a random part.

**Behind the router (no `nginx` profile) nothing serves `/media/`**, so pictures and 3D models do not load. Use MinIO there.

## Backup and restore

```bash
scripts/deploy/backend.sh backup workspace-a
```

writes `/srv/labmango/workspace-a/backups/workspace-a-<UTC time>-regular/` with `database.dump`, `uploads.tar`, a
manifest and checksums. The app keeps running. A backup gets its final name only after the dump was read back
completely and the checksums match; on any failure the command exits non-zero and leaves nothing behind.

| Setting in `.backend` | Default | Meaning |
|---|---|---|
| `BACKUP_KEEP` | 14 | Backups made by `backup` that stay on the server. Each is a full copy: check the disk |
| `BACKUP_KEEP_AUTOMATIC` | 10 | The same for those made before a deploy, and for those made before a restore. Deploying the release that already runs counts separately, and only two of those stay: retries do not push out the backup of the last good release |
| `BACKUP_COPY_TO` | empty | Copy each `backup` to `user@host:/folder` or to a folder on a mounted share. No spaces or `$` |

A backup or a restore refuses to start when it would leave less than 1 GB free. A restore needs room for a second copy of
the database and the uploads.

To keep a backup forever, move it out of `backups/`. What is **not** in a backup: an external database, files in MinIO
(both are named in a warning), the configuration (encrypted in git), TLS files, and the server's age key.

### Every night, and off the server

Nothing runs by itself: add it on each server, as the deploy user (`crontab -e`). `/opt/lab-mango` is a clone of this
repository. Cron mails only when something failed, so the server must be able to send mail:

```cron
MAILTO=lab-admins@example.com
15 2 * * * cd /opt/lab-mango && out=$(scripts/deploy/backend.sh backup workspace-a 2>&1) || echo "$out"
30 3 * * 0 cd /opt/lab-mango && out=$(scripts/deploy/backend.sh restore-test workspace-a 2>&1) || echo "$out"
```

With an external database these two lines cover the uploads only.

A backup on the same disk does not survive the loss of that disk. Set `BACKUP_COPY_TO`, give the deploy user an SSH key
without passphrase for that machine, and connect once by hand to accept its host key. For a mounted share, create the
marker once while it is mounted: `touch /mnt/share/.labmango-backups`. Without it the copy is refused, because the folder
of an unmounted share is an ordinary folder on this server. If the copy fails, the command fails and the local backup
stays. Backups made by deploy and restore are not copied. Old copies are not deleted: the other machine needs its own
clean-up. A copy without `SHA256SUMS` is incomplete.

### Who may read and write backups

- **Backups are not encrypted.** They hold the whole database with password hashes, and the uploads with RDP files,
  certificates and documents. Limit who can read the server's `backups/` and the target.
- Personal data deleted in the app stays in older backups until those are deleted. Set how long copies are kept accordingly.
- A restore trusts the backup: someone who can change a copy controls the data, accounts and roles after a restore from it.
  The checksums find damage, not manipulation. Use a separate SSH key that may only write to that folder, and let the
  target make its own snapshots that this server cannot delete.

### Restore drill

`restore-test` loads the newest backup that has a database into a throwaway container without network, compares tables and
files, and prints its age and how long the test took. With an external database it tests the newest backup and says that the
database is not covered. It never touches the running workspace. Run it weekly as above, and once after every change to the
backup setup.

### Restore

```bash
scripts/deploy/backend.sh backups workspace-a
```

```bash
scripts/deploy/backend.sh restore workspace-a workspace-a-20261229T021500Z-regular
```

It checks the checksums, asks you to type the workspace name, takes a safety backup, and loads the data next to the live
data. Only then the app stops, the two are swapped, queued background tasks and caches are cleared, and the app starts. If
a step fails, you press Ctrl-C or the connection drops before the swap is done, the old database and uploads are put back and
the app is started again. After the swap the restored data stays and the app is started. The messages of the last restore are
also in `/srv/labmango/<workspace>/restore.log`. At the end it shows how to undo a finished restore.

- `--confirm workspace-a` replaces typing the name, for scripts.
- `--no-safety-backup` is for a database too damaged to back up; the old data then stays beside the new.
- If the app does not become ready, the restored data stays live and the message names the old copies, database
  `<name>_old_<time>` and folder `media.old-<time>`. Delete them yourself when you no longer need them.
- `media/` must not be a mount point of its own, because a restore swaps it by renaming; `restore` refuses before it changes
  anything. To keep uploads on another disk, mount that disk at `/srv/labmango/<workspace>`.

### After a restore

The restored database also has the accounts, roles and access tokens of that time. What was taken away since then works
again, so check:

- **Accounts and roles**: deactivate accounts again and remove roles that were withdrawn, `extra_labs_roles` in particular. The
  URS sync corrects only the active flag and the groups of the accounts it manages.
- **Passwords** changed since the backup: the old ones work again. Set a new one where the old one was changed because
  others knew it.
- **Microsoft accounts** whose link to an account was removed since the backup: the link is back, so remove it again. The same
  for social accounts and their stored tokens in the admin site, if a workspace uses them.
- **Sign-ins**: refresh tokens that were revoked by a sign-out are valid again for up to 7 days after they were issued. This
  ends all sessions; everyone signs in again. Access tokens that were already issued last up to 10 more minutes. It runs
  as the app's user, not as `postgres`, for the reason given under [Database](#database):

```bash
docker exec labmango-workspace-a-postgres sh -c 'psql -U "$POSTGRES_USER" -d "$POSTGRES_DB" -c "TRUNCATE token_blacklist_outstandingtoken, token_blacklist_blacklistedtoken, django_session"'
```

- **Other access**: calendar feed links, agent identities and their enrollment grants, and API keys that were revoked after the backup.

### An interrupted restore

A power cut or `kill -9` during the swap can leave the database from one side and the uploads from the other. So can a
message that the workspace stays stopped. The file `/srv/labmango/<workspace>/.restore-unfinished` marks this: while it
exists, `deploy`, `backup`, `restore`, `restart` and `down` refuse to run. (The scripts of older releases do not know the file, so do
not deploy one now.) Go back to the old data by hand. First see what was swapped:

```bash
WS=workspace-a; STATE=/srv/labmango/$WS; DB=labmango
ADMIN=postgres   # a database from the first version: the value of POSTGRES_USER
TIME=$(sed -n 's/^time=//p' "$STATE/.restore-unfinished"); echo "$TIME"; ls -d "$STATE"/media*
docker stop "labmango-$WS-django" "labmango-$WS-celeryworker" "labmango-$WS-celerybeat"
docker stop "labmango-$WS-agent-command-signer"   # only with the profile agent-commands
docker start "labmango-$WS-postgres"
docker exec "labmango-$WS-postgres" psql -U "$ADMIN" -d postgres -c "\l $DB*"
```

If `labmango_old_<time>` is in the list, the database was swapped; if not, skip this command:

```bash
docker exec "labmango-$WS-postgres" psql -U "$ADMIN" -d postgres -v ON_ERROR_STOP=1 --single-transaction -c "ALTER DATABASE \"$DB\" RENAME TO \"${DB}_new_$TIME\"" -c "ALTER DATABASE \"${DB}_old_$TIME\" RENAME TO \"$DB\""
```

If the folder `media.old-<time>` is there, the uploads were swapped, or half swapped, and then `media` is missing. This checks it:

```bash
if [ -d "$STATE/media.old-$TIME" ]; then
  if [ -d "$STATE/media" ]; then mv -T "$STATE/media" "$STATE/media.new-$TIME"; fi
  mv -T "$STATE/media.old-$TIME" "$STATE/media"
fi
```

Now no name with `_old_` or `.old-` and this time may be left. This checks it, and only then deletes the marker and starts the
app. Restore again afterwards if you still want to:

```bash
DBS=$(docker exec "labmango-$WS-postgres" psql -U "$ADMIN" -d postgres -XAt -c 'SELECT datname FROM pg_database')
if [ -n "$TIME" ] && grep -qxF "$DB" <<<"$DBS" && ! grep -qiF "_old_$TIME" <<<"$DBS" && [ ! -e "$STATE/media.old-$TIME" ]; then
  rm "$STATE/.restore-unfinished"; scripts/deploy/backend.sh deploy "$WS"
else
  echo "NOT repaired: the marker stays, look at the messages above"
fi
```

Two cases where you delete the marker yourself (`rm "$STATE/.restore-unfinished"`) and then deploy:

- **External database:** there is no PostgreSQL container, so skip every command with `psql`. The marker can go as soon as no
  folder `media.old-<time>` is left.
- **No time is printed** by the first commands: the marker is empty, which means that nothing was swapped yet.

The copies `labmango_new_<time>` and `media.new-<time>` hold the data of the backup. Delete them when all is well.

### Roles and grants

A backup holds the grants, but not the roles: extra ones, for example a read-only role for Grafana, belong to the server. Where
such a role is missing, `restore` restores everything else and warns with its name. `restore-test` lists the roles that a
backup expects. Create the role as the administrator, and grant again as the app's role, which owns the tables:

```bash
docker exec -it labmango-workspace-a-postgres psql -U postgres -d postgres -c 'CREATE ROLE grafana LOGIN' -c '\password grafana'
docker exec labmango-workspace-a-postgres sh -c 'psql -U "$POSTGRES_USER" -d "$POSTGRES_DB" -c "GRANT SELECT ON ALL TABLES IN SCHEMA public TO grafana"'
```

Settings of the database itself are in no backup: `REVOKE CONNECT ON DATABASE ...` and `ALTER DATABASE ... SET ...`. Lab Mango
needs none. If you made any, repeat them after a restore.

### Restore on a new server

Set it up as above, with the same configuration. You need an age key that can decrypt the workspace: keep an admin key outside
the server. Create extra database roles before the restore ([Roles and grants](#roles-and-grants)); `restore-test` names them.

```bash
scripts/deploy/backend.sh deploy workspace-a && scripts/deploy/backend.sh wait-ready workspace-a
install -d -m 700 /srv/labmango/workspace-a/backups
```

Copy the backup folder, with its name unchanged, into that `backups/` folder. Then run `restore-test` and `restore`.

### What you can lose, and how long it takes

| | With nightly backups |
|---|---|
| Data lost if the database or disk breaks (RPO) | Everything since the last good backup: up to 24 hours, more if a failed night goes unnoticed. There is no point-in-time recovery |
| Data lost if the whole server is lost | The same with `BACKUP_COPY_TO`; **everything** without it |
| Time to restore on the same server (RTO) | Not measured with real data. A nearly empty test database took under a minute; it grows with the data. `restore-test` shows the time for yours |
| Time to restore on a new server | Mostly the manual server setup: plan for hours |

## Rolling back a release

**Code only**, when the release had no migration or a compatible one: revert the commit on `main` and push. Nothing is lost.

**Code and data**, when a migration damaged data or the old code cannot work with the new schema. Everything entered
since the deploy is lost. In a full clone of the repository on the server:

1. Stop automatic deploys: disable the `deploy` workflow in GitHub, or the next push brings the bad release back.
2. `scripts/deploy/backend.sh backups workspace-a` shows for each `-before-deploy` backup the release that was running and the
   one being deployed. Take the newest one whose `release` is the **last good release**, `before deploying` the bad one. The
   newest backup of all may already come from a retry with the bad release.
3. `git checkout <the last good release>` and `scripts/deploy/backend.sh deploy workspace-a`. This also brings back the
   configuration of that release. The app may show errors until step 5.
4. If that release has no `restore` command yet, `git checkout` the newest one again, for its scripts only: **do not deploy it**.
   `restore` starts the containers that are there, so the last good release keeps running.
5. `scripts/deploy/backend.sh restore workspace-a <the backup from step 2>`.
6. Revert the commit on `main`, then enable the workflow again.

Do not restore before step 3: the bad release would start on the restored data and run its migrations again.

A release without `restore` also has no lasting place for uploads. With `USE_MINIO=False` it does not show the restored ones,
and what is uploaded to it is lost at the next deploy. The restored files wait in `media/` and are back when a newer release
is deployed.

## Adding a workspace or rotating keys

- New workspace: add its key and rule to `.sops.yaml`, run `init` and `encrypt`, register a
  runner with label `labmango-<workspace>`, push.
- New admin or replaced server key: update `.sops.yaml`, then re-encrypt each affected workspace
  (needs an admin key):

```bash
scripts/deploy/backend.sh updatekeys workspace-a
```

Removing a key from `.sops.yaml` stops future access only; rotate the secrets themselves if that
key may have leaked, because old commits stay decryptable with it.

## Without GitHub-hosted automation

If a server cannot reach GitHub Actions, the same command works from a cron job or by hand on
the server, in a clone of the repository:

```bash
git pull --ff-only && scripts/deploy/backend.sh deploy workspace-a
```
