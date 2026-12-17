# GlitchTip (error tracking)

One self-hosted GlitchTip for the company. Every department backend and the frontend send their errors to
it. It groups identical errors into issues, shows the stack trace and request, and alerts on new issues.
Logs still go to Loki and Grafana; GlitchTip does not replace them. Design and data rules:
[`docs/proposals/error-tracking-glitchtip.md`](../../../docs/proposals/error-tracking-glitchtip.md).

| | |
| --- | --- |
| Version | GlitchTip `7.0.1` (`GLITCHTIP_VERSION`), MIT licence |
| Containers | `web` (HTTP, task worker and scheduler in one process), `postgres` 18, `valkey` 9 |
| Size | 1 GB RAM recommended (upstream); disk about 30 GB per million events a month |
| Port | `127.0.0.1:${GLITCHTIP_PORT:-8010}`, behind the company TLS reverse proxy |
| Data kept | 90 days (`GLITCHTIP_MAX_EVENT_LIFE_DAYS`), then deleted automatically |

## First installation

1. On the server, copy this folder, then create the settings file. It holds secrets: keep it out of git,
   owner-only (`chmod 600 .env`).

   ```bash
   cp .env.example .env
   openssl rand -hex 32   # paste as SECRET_KEY
   openssl rand -hex 32   # paste as POSTGRES_PASSWORD
   ```

   Also set `GLITCHTIP_DOMAIN` (public URL with `https://`), `GLITCHTIP_HOST` (the same host name without
   the scheme), `DEFAULT_FROM_EMAIL` and `EMAIL_URL` (SMTP for alert e-mails).
2. Start it. The first start creates the database tables.

   ```bash
   docker compose up -d
   docker compose ps          # web must become "healthy"
   ```

3. Put the reverse proxy in front: TLS and the public host name. Upstream recommends a proxy that buffers
   requests, such as nginx. The 20 MB body limit below is a suggestion for large events, not an upstream
   figure. An nginx example:

   ```nginx
   server {
       listen 443 ssl;
       server_name glitchtip.example.com;
       client_max_body_size 20m;
       location / {
           proxy_pass http://127.0.0.1:8010;
           proxy_set_header Host $host;
           proxy_set_header X-Forwarded-Proto $scheme;
           proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
       }
   }
   ```

4. Open `GLITCHTIP_DOMAIN` and register. The first account becomes the administrator. With
   `ENABLE_USER_REGISTRATION=false` (the default here), nobody else can sign up: invite colleagues from the
   organization settings.
5. Create one organization (for example *Lab Mango*) and two projects:
   - **backend** (platform *Django*): its DSN goes into each department's Django settings as `SENTRY_DSN`
     (`.envs/.production/<department>/.django.enc`, see `.envs/.production/.django.example`). All
     departments share this project; the tag `backend_id` tells them apart.
   - **frontend** (platform *React*): its DSN goes into the frontend build as `VITE_SENTRY_DSN`, and
     `ERROR_TRACKING_ORIGIN` (the GlitchTip origin, for example `https://glitchtip.example.com`) into the
     frontend nginx settings, so the browser's Content-Security-Policy allows sending to it (beauty
     `docs/deployment.md`).

   The DSN is under *Project settings → Client keys (DSN)*.
6. Set up alerts in each project (*Project settings → Alerts*), for example an e-mail when a new issue
   appears. Whether GlitchTip's webhook alerts work with your Teams channel is not verified.
7. Redeploy the backends and the frontend so they pick up the DSNs.

## Operations

| Task | Command or place |
| --- | --- |
| Status and logs | `docker compose ps`, `docker compose logs -f web` |
| Health | `curl http://127.0.0.1:8010/_health/` (also the container health check) |
| Upgrade | Read the [release notes](https://gitlab.com/glitchtip/glitchtip-backend/-/releases), set `GLITCHTIP_VERSION`, `docker compose pull && docker compose up -d`. Migrations run on start. |
| Backup | `docker compose exec postgres pg_dump -U glitchtip glitchtip > glitchtip-$(date +%F).sql` (Valkey holds only queues and cache; no backup needed) |
| Retention | `GLITCHTIP_MAX_EVENT_LIFE_DAYS` in `.env`, then `docker compose up -d` |
| Turn error reporting off | Empty `SENTRY_DSN` / `VITE_SENTRY_DSN` and redeploy; the apps send nothing |

## What the apps send

No user identity, cookies, request or response bodies, SQL parameters, task arguments or local variables.
Sensitive header and query values are replaced by `[Filtered]`. Events carry the error, its stack trace
(file, function, source lines), the URL, the release (git commit), the environment and, for backends, the
`backend_id`. The rules and their tests are in the design note.
