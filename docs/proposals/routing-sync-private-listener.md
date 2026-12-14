# Routing sync: a private TLS listener for `/internal/*`

> Status: **proposed, not implemented.** Tier **T2** (authn transport, deployment topology, two repositories):
> needs Architecture, Security and Operations review and human approval before any change.
> Spec references: [routing-sync.md](../agent-platform/routing-sync.md) AUTH-4, AUTH-5, AUTH-6, CNS-1, CNS-11.

## 1. Problem

In a Router deployment there is no encrypted path from the Router to a backend's sync API. Either the sync
fails, or its bearer credential crosses the network in clear text.

| Fact | Where |
|---|---|
| With the Router, the backend runs **without** its nginx (the `nginx` profile is "when the backend runs without the router") | `docker-compose.prod.yml:13`, `nginx/templates/default.conf.template:1` |
| Uvicorn then serves plain HTTP on `0.0.0.0:${UVICORN_PORT}` with `--forwarded-allow-ips "*"` | `compose/production/django/start:11-16` |
| The Router's docs register the backend as `https://backend-a:8443`, which is that nginx | router `docs/deployment.md:57` |
| That nginx answers `404` to `/internal/` on its only listener | `nginx/templates/default.conf.template:34` |
| The Router's internal nginx proxies `/t/<prefix>/internal/*` to the **same** `upstream_url` as user traffic | router `deploy/nginx/snippets/internal-server.conf` |

Consequences:

1. **Documented setup (`https://…:8443`)**: every sync request gets `404`; the Router never syncs.
2. **Working setup (`http://host:UVICORN_PORT`)**: the sync token (and all user API traffic, including user
   access tokens) crosses hosts unencrypted (AUTH-4, AUTH-5). With the companion Router change, the Router
   refuses to send the credential to an `http://` backend unless `SYNC_ALLOW_INSECURE_UPSTREAM` (development
   only) is on, so this setup now fails closed instead of leaking.
3. `/internal/*` shares the public API's port; nothing but the credential separates it from user traffic (AUTH-6
   asks for a dedicated private listener).
4. `--forwarded-allow-ips "*"` lets any direct caller choose its own client address. Per-address budgets (auth
   throttles, the new sync failure budget) and audit logs then record what the caller claims.

## 2. Proposal

### 2.1 Backend (this repository)

- **Always run nginx** in production, including behind the Router (drop the "without the router" condition of
  the `nginx` profile, or move nginx out of the profile).
- **Public server** (`NGINX_HTTPS_PORT`, unchanged): API, WebSockets, static; `/internal/` stays `404`.
- **New private server** `NGINX_SYNC_PORT` (TLS, same certificate or a dedicated one): serves **only**
  `location /internal/` (GET/HEAD, `limit_except GET { deny all; }`), every other path `404`. Its
  `proxy_read_timeout` is at least long-poll wait + 5 s (spec 8.8). It sets `X-Forwarded-For $remote_addr`
  (overwrite, not append) so the backend sees the true peer.
- **Uvicorn binds to `127.0.0.1`** (`UVICORN_HOST`) and trusts forwarded headers only from it
  (`FORWARDED_ALLOW_IPS=127.0.0.1`), so nothing reaches Django except through nginx.
- **Firewall**: `NGINX_SYNC_PORT` is open only to the platform's internal segment (AUTH-6); this is defense in
  depth, the credential is still required (AUTH-1).
- No Router-specific setting is added to the backend (AUTH-11): the private port is open to a network segment,
  not to a named client.

### 2.2 Router (`labmango-router`)

- **Registry gets a separate `sync_url`** next to `upstream_url` (CNS-1 "private sync URL"), for example
  `https://backend-a:8444`. User traffic keeps using `upstream_url`; the internal listener proxies
  `/t/<prefix>/internal/*` to `sync_url`. A second nginx map (`prefix_key -> sync_url`) is written beside the
  current one.
- `sync_url` must be `https://` unless `SYNC_ALLOW_INSECURE_UPSTREAM` is on; the existing check in
  `jobs::credentials::check_destination` moves from `upstream_url` to `sync_url`.
- The internal listener keeps `proxy_ssl_verify on` with the configured CA bundle (AUTH-4) and adds
  `proxy_ssl_protocols TLSv1.2 TLSv1.3` explicitly (AUTH-5).
- Migration: an empty `sync_url` falls back to `upstream_url` for one release, with an admin-page problem
  "sync uses the public URL", then becomes required.

## 3. Rollout

1. Backend: add the private server and the `127.0.0.1` binding behind a new compose setting; deploy per
   department; open the firewall for the sync port to the Router's segment.
2. Router: add `sync_url` (nullable column, admin field, map, nginx config); deploy.
3. Register each backend's `sync_url`; confirm on the admin page that each stream syncs (no `401`/`404`).
4. Make `sync_url` required; remove the fallback.

Rollback: clear `sync_url` (Router falls back to `upstream_url` during step 2–3) and revert the compose
setting on the backend.

## 4. Tests

- Backend: nginx config test (`nginx -t`) for both servers; a request to `/internal/info` on the public port
  answers `404`, on the sync port `401` without a credential and `200` with one; any non-`/internal/` path on
  the sync port answers `404`; Django is unreachable from outside the host.
- Router: map and config generation with and without `sync_url`; `check_destination` against `sync_url`;
  an end-to-end sync against a backend with a self-signed certificate in `deploy/certs/`.

## 5. Open questions

- One certificate for both listeners, or a dedicated certificate for the sync port?
- Should the platform terminate TLS for the sync port instead (service mesh or ingress), which would also allow
  the optional mTLS profile of the spec (Appendix C) without Router-specific settings in the backend?
