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
.github/workflows/deploy.yml        automatic deploy through self-hosted runners
```

On each server, outside the checkout:

```text
/etc/labmango/age.key               the server's private key (only decrypts its own workspace)
/srv/labmango/<workspace>/
├── .backend .django .postgres      decrypted on every deploy (mode 600)
├── staticfiles/                    collectstatic output
└── ssl/server.crt, server.key      only for workspaces using the nginx profile
/srv/labmango/ca-certificates/*.crt optional extra CA certificates added to the image
```

Every workspace is its own Compose project `labmango-<workspace>` with containers
`labmango-<workspace>-django`, `-celeryworker`, `-celerybeat`, `-redis`, and optionally `-nginx` and
`-postgres`, image `labmango-backend:<workspace>`, its own Redis and volumes. Workspaces can share
a server when their ports in `.backend` differ; `deploy` refuses a clash.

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

Requirements: Docker with Compose v2, `sops`, `git`, `curl`.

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

Each deploy decrypts the configuration, builds the image from the pushed commit, starts the stack,
and fails the job unless `/health/ready` answers 200 (the app and its database are up) within about 2.5
minutes.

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

`down <workspace>` stops a workspace and keeps its database volumes.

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
