# Single mode: one backend and the frontend, no Router

Use single mode when one workspace is enough: one backend, one frontend, no LabMango Router. Everyone
signs in on the same address, and roles and permissions work exactly as in router mode. To serve
several workspaces behind one address later, add the Router (section 8); the backend does not change.

```text
Browser ──HTTPS──► frontend nginx (443, e.g. labmango.example.com)
                     ├─ /, /assets/ ...        the app (static files)
                     └─ /api/ /ws/ /media/ ──HTTPS──► backend nginx (8443)
                                                        ├─ /internal/  404 (router sync, not public)
                                                        ├─ /static/    Django static files
                                                        └─ /  ──HTTP──► Uvicorn 127.0.0.1:9001 (Django)
                                                                         Celery worker and beat
                                                                         Redis, PostgreSQL
```

The frontend and the backend can share a server or run on two servers. The guide uses one server and
the workspace name `main`; replace `labmango.example.com` with your host name.

## 1. Before you start

| You need | For |
|---|---|
| Docker Engine with Compose v2 on the server | both stacks |
| A clone of this repository and of the frontend repository on the server | building the images |
| `sops` and `age` (see [scripts/sops/README.md](../sops/README.md)) | the backend's encrypted settings |
| A DNS name and a TLS certificate for it | the frontend (public) |
| Any TLS certificate for the backend nginx (self-signed is fine) | the internal hop; the frontend does not verify it |
| A Microsoft Entra app registration (single-page application) | sign-in |
| A PostgreSQL database, or the bundled container (profile `postgres`) | data |
| Optional: a URS access token | creating accounts and roles from URS groups |

## 2. Microsoft Entra app registration

Register a single-page application with the redirect URI `https://labmango.example.com/about`. Its
values go to both repositories and must match:

| Entra value | Backend `.django` | Frontend `.env` |
|---|---|---|
| Application (client) ID | `AAD_AUDIENCE` | `VITE_CLIENT_ID` |
| Directory (tenant) ID | `AAD_TENANT_ID` | `VITE_TENANT_ID` |
| Signing keys | `AAD_JWKS_URL=https://login.microsoftonline.com/<tenant>/discovery/v2.0/keys` | — |
| Redirect URI | — | `VITE_REDIRECT_URI=https://labmango.example.com/about` |

## 3. Backend

Do the one-time setup of [the deployment guide](README.md) (admin key, server key, `.sops.yaml` rule for
`main`; the self-hosted runner is optional), then create the configuration:

```bash
scripts/deploy/backend.sh init main
```

Fill in `.envs/.production/main/.backend`, `.django` and `.postgres`. The values that make it single mode:

| File | Setting | Single-mode value | Why |
|---|---|---|---|
| `.backend` | `BACKEND_NAME` | `main` | must equal the folder name |
| `.backend` | `COMPOSE_PROFILES` | `nginx` (or `nginx,postgres`) | `nginx` terminates TLS when no Router is in front |
| `.backend` | `UVICORN_PORT`, `REDIS_PORT`, `NGINX_HTTP_PORT`, `NGINX_HTTPS_PORT` | `9001`, `6380`, `8081`, `8443` | host ports; they must be free |
| `.django` | `UVICORN_HOST` | `127.0.0.1` | only the local nginx talks to Uvicorn |
| `.django` | `FORWARDED_ALLOW_IPS` | `127.0.0.1` | trust forwarded headers from the local nginx only |
| `.django` | `DJANGO_ALLOWED_HOSTS` | `labmango.example.com,localhost,127.0.0.1` | the frontend nginx forwards the browser's host name, so **the frontend's host must be listed**; otherwise every API call answers `400` |
| `.django` | `DJANGO_CSRF_TRUSTED_ORIGINS` | `https://labmango.example.com` | sign-in and every change are `POST`s from that origin |
| `.django` | `DJANGO_CORS_ALLOWED_ORIGINS` | empty | the browser calls the backend on its own origin through the frontend nginx |
| `.django` | `AAD_AUDIENCE`, `AAD_TENANT_ID`, `AAD_JWKS_URL` | section 2 | sign-in |
| `.django` | `ENTRA_BIND_ALLOWED_DOMAINS` | your sign-in domain, e.g. `example.com` (default: `EMAIL_USER_DOMAIN`, else `bosch.com`) | which accounts can sign in for the first time |
| `.django` | `ROUTING_SYNC_STATIC_TOKEN_HASHES` | empty | no Router |
| `.django` | `URS_ACCESS_TOKEN` | the token, or empty | empty turns the URS sync off (section 5) |
| `.django` | `BOOKING_SLOT_WATCH_APP_URL` | `https://labmango.example.com` | links in slot-alert messages |
| `.postgres` | `DATABASE_URL` | your database; with profile `postgres`: `postgresql://<user>:<password>@127.0.0.1:<POSTGRES_PORT>/labmango` | data |

Fill in every remaining `replace-with-*` value (secret key, email), then encrypt and commit:

```bash
scripts/deploy/backend.sh encrypt main
git add .envs/.production/main/*.enc && git commit -m "Add workspace main" && git push
```

On the server, put the backend nginx certificate in place and deploy:

```bash
sudo mkdir -p /srv/labmango/main/ssl
sudo cp server.crt server.key /srv/labmango/main/ssl/
scripts/deploy/backend.sh deploy main
```

`deploy` decrypts the settings, builds the image, runs the migrations and reference data, collects the
static files and starts `django`, `celeryworker`, `celerybeat`, `redis` and `nginx` (and `postgres`).

## 4. Frontend

In the frontend repository on the server (its [deployment guide](https://github.com/angustino88/beauty/blob/main/docs/deployment.md)):

```bash
cp .env.example .env
```

| Setting | Single-mode value |
|---|---|
| `VITE_API_MODE` | `direct` |
| `VITE_API_URL`, `VITE_ROUTER_URL` | empty (same origin) |
| `VITE_CLIENT_ID`, `VITE_TENANT_ID`, `VITE_REDIRECT_URI` | section 2 |
| `VITE_APP_URL` | `https://labmango.example.com/` |
| `BACKEND_UPSTREAM` | `https://host.docker.internal:8443` (same server), or `https://<backend-host>:8443` |
| `SERVER_NAME` | `labmango.example.com` |
| `SSL_DIR`, `SSL_CERT_NAME` | folder and base name of the public certificate (`<name>.crt`, `<name>.key`) |

```bash
docker compose -f docker-compose.prod.yml up -d --build
```

The `VITE_*` values are built into the app: rebuild after changing them.

## 5. First administrator, roles and users

1. **Django administrator** (for configuration, not for the app). Create one on the server:

   ```bash
   docker exec -it labmango-main-django python manage.py createsuperuser
   ```

   Sign in at `https://<backend-host>:8443/admin/`. The Django admin is served by the backend nginx only;
   the frontend does not forward `/admin/`, so restrict port 8443 to your administrators' network.
   A superuser cannot sign in to the app with Microsoft (the first-login binding refuses staff and
   superuser accounts).

2. **Roles.** In the Django admin, **URS groups (roles)**: add one row per URS group, link it to a Django
   group, and choose its Labs role (`admin`, `coord` or `member`). What each role may do is in the
   [access matrix](../../docs/architecture/access-matrix.md).

3. **Accounts.** With `URS_ACCESS_TOKEN` set, select the URS groups and run **Sync selected URS groups**.
   The sync creates an account for each new member and adds it to the linked group. No sync runs on a
   schedule by default; to run it regularly, add a periodic task for `core.users.tasks.scan_urs_group`
   under **Periodic tasks**.

4. **First sign-in.** Users open `https://labmango.example.com` and sign in with Microsoft. The first
   sign-in links their Microsoft account to the account whose username matches their sign-in name
   (`ENTRA_BIND_ALLOWED_DOMAINS`); sign-in never creates accounts.

Without URS, create accounts in the Django admin (**Users**: username = the Microsoft sign-in name or its
part before `@`), add them to the Django group linked to a role, and leave `URS_ACCESS_TOKEN` empty so no
sync changes those groups.

## 6. Checks

| Request | Expected |
|---|---|
| `curl -k https://<backend-host>:8443/healthz` | `200` |
| `curl -k https://<backend-host>:8443/internal/routing/sync/snapshot` | `404` |
| `curl https://labmango.example.com/` and any app route, e.g. `/bookings` | `200`, the app |
| `curl https://labmango.example.com/api/csrf-token` | `200`, `{"data": {"csrf_token": ...}}`, a `Secure` `csrftoken` cookie |
| Sign in with Microsoft | the dashboard; the account menu shows no workspace and no "Switch workspace" |

`scripts/deploy/backend.sh ps main` and `scripts/deploy/backend.sh logs main -f django` show the backend.

## 7. Common problems

| Symptom | Cause | Fix |
|---|---|---|
| Every API call answers `400 Bad Request` | the frontend host is not in `DJANGO_ALLOWED_HOSTS` | add it, redeploy |
| `403` on sign-in or on any change | the frontend origin is not in `DJANGO_CSRF_TRUSTED_ORIGINS` | add `https://<frontend-host>`, redeploy |
| `502` from the frontend on `/api/` | the backend nginx is down or `BACKEND_UPSTREAM` is wrong | `backend.sh ps main`; from the frontend server `curl -k <BACKEND_UPSTREAM>/healthz` |
| Microsoft sign-in succeeds, the app says sign-in failed | no matching account, a domain outside `ENTRA_BIND_ALLOWED_DOMAINS`, or `AAD_AUDIENCE` ≠ `VITE_CLIENT_ID` | section 5; section 2 |
| Signed in, but menus are missing | the account has no role | add it to a group linked to a URS group with a Labs role |
| Settings changed in `.env` have no effect | `VITE_*` values are built in | `docker compose -f docker-compose.prod.yml up -d --build` |

## 8. Moving to the Router later

Build the frontend with `VITE_API_MODE=router` and `ROUTER_UPSTREAM`, deploy the Router, and give the
Router this backend's sync credential (`ROUTING_SYNC_*`, [routing sync](../../docs/agent-platform/routing-sync.md)).
The backend keeps its data and settings; it can keep its own nginx or sit behind the Router's.
