# Environment variables

Status: **Adopted**. Every environment variable the backend reads, with its default and meaning. The templates
(`.env.example`, `.envs/*/*.example`) list only what a developer or an operator usually sets; everything else
keeps the default shown here. `tests/unit/test_environment_variable_docs.py` fails when `config/settings/` reads a
variable, or a template sets one, that this page does not list.

## How configuration is loaded

| Run | Settings module | Values come from | Copy from |
| --- | --- | --- | --- |
| `python manage.py ...` or `uvicorn config.asgi:application` on your machine | `config.settings.local` (default in `manage.py` and `config/asgi.py`) | `.env` in the repository root (read while `DJANGO_READ_DOT_ENV_FILE=True`), then the process environment | `.env.example` |
| `docker-compose.dev.yml` | `config.settings.local` | `.envs/.local/.django`, `.envs/.local/.postgres` | `.envs/.local/*.example` |
| Production (`scripts/deploy/backend.sh`) | `config.settings.production` | `.envs/.production/<workspace>/.django`, `.postgres`, `.backend` | `.envs/.production/*.example` |
| Tests | `config.settings.test` | process environment | — |

A value set in the process environment wins over `.env`. "Required" means startup fails when it is unset.
Where local and production defaults differ, both are given as *local / production*.

## Django

| Variable | Default | Meaning |
| --- | --- | --- |
| `DJANGO_SETTINGS_MODULE` | `config.settings.local` | Settings module: `local`, `production` or `test` |
| `DJANGO_READ_DOT_ENV_FILE` | `True` | Read `.env` from the repository root. `False` in the Docker env files |
| `DJANGO_DEBUG` | `True` / `False` | Django debug mode. Also turns `API_SERVER_TIMING_ENABLED` on |
| `DJANGO_SECRET_KEY` | local development key / required | Signing key. Long and random in production |
| `ALLOWED_HOSTS` | `localhost,127.0.0.1,0.0.0.0` | Local only: accepted `Host` headers |
| `CSRF_TRUSTED_ORIGINS` | local dev origins | Local only: trusted origins for CSRF |
| `DJANGO_ALLOWED_HOSTS` | `example.com` | Production only: accepted `Host` headers |
| `DJANGO_CSRF_TRUSTED_ORIGINS` | empty | Production only: frontend origins trusted for CSRF |
| `DJANGO_CORS_ALLOWED_ORIGINS` | empty | Production only: frontend origins allowed by CORS |
| `DJANGO_CORS_ALLOWED_ORIGIN_REGEXES` | empty | Production only: CORS origins as regular expressions |
| `DJANGO_SECURE_SSL_REDIRECT` | `True` | Production only: redirect HTTP to HTTPS (never `/internal/`, the routing sync API) |
| `DJANGO_SECURE_HSTS_INCLUDE_SUBDOMAINS` | `True` | Production only: HSTS covers subdomains |
| `DJANGO_SECURE_HSTS_PRELOAD` | `True` | Production only: HSTS preload flag |
| `DJANGO_SECURE_CONTENT_TYPE_NOSNIFF` | `True` | Production only: `X-Content-Type-Options: nosniff` |
| `DJANGO_NUM_PROXIES` | unset / `1` | Reverse-proxy hops trusted in `X-Forwarded-For` for client-IP throttles (0 = use `REMOTE_ADDR`) |
| `DJANGO_ADMIN_FORCE_ALLAUTH` | `False` | Send admin logins through allauth. Forced `False` in production |
| `DJANGO_ACCOUNT_ALLOW_REGISTRATION` | `True` | allauth sign-up. Forced `False` in production |
| `USE_DOCKER` | `no` | Local only: `yes` enables the Docker debug-toolbar IP handling |

## Database

Details and sizing: [database-connections.md](database-connections.md).

| Variable | Default | Meaning |
| --- | --- | --- |
| `DATABASE_URL` | required | PostgreSQL URL. Use `127.0.0.1`, not `localhost`: a failed IPv6 `::1` attempt first can cost up to `DB_CONNECT_TIMEOUT` per new connection |
| `PROD_DATABASE_URL` | unset | Optional second alias `prod`, for scripts that copy from production |
| `DB_POOL_ENABLED` | `False` / `True` | Django's psycopg pool. Without it every request opens a new connection |
| `DB_POOL_MIN_SIZE` | `2` | Connections kept open per process |
| `DB_POOL_MAX_SIZE` | `20` | Upper bound per process; at least `API_MAX_CONCURRENT_SYNC_HANDLERS` + 1 |
| `DB_POOL_TIMEOUT` | `10` s | Wait for a free pooled connection, then `PoolTimeout` |
| `DB_POOL_MAX_IDLE` | `300` s | Idle connections above the minimum are closed after this |
| `DB_POOL_MAX_LIFETIME` | `1800` s | Every pooled connection is replaced after this |
| `DB_POOL_RECONNECT_TIMEOUT` | `300` s | How long the pool keeps trying to refill after the server goes away |
| `DB_PGBOUNCER_TRANSACTION_POOLING` | `False` | `True` behind PgBouncer `pool_mode=transaction` (pg-nexus): disables server-side cursors |
| `DB_CONNECT_TIMEOUT` | `5` s | libpq `connect_timeout` |
| `DB_KEEPALIVES_IDLE` | `30` s | TCP keepalive idle time |
| `DB_KEEPALIVES_INTERVAL` | `10` s | TCP keepalive probe interval |
| `DB_KEEPALIVES_COUNT` | `3` | TCP keepalive probes before the connection is dropped |
| `DB_APPLICATION_NAME` | `labmango-<BACKEND_ID>` | Name shown in `pg_stat_activity` and PgBouncer `SHOW CLIENTS` |
| `CONN_MAX_AGE` | `0` | Used only with the pool off. Forced to `0` with the pool |

## Redis, cache and Celery

| Variable | Default | Meaning |
| --- | --- | --- |
| `CELERY_BROKER_URL` | required | Celery broker and result backend |
| `CELERY_TASK_DEFAULT_QUEUE` | `labmango_backend` | Default Celery queue |
| `CELERY_TASK_DEFAULT_EXCHANGE` | `labmango_backend` | Default Celery exchange |
| `CELERY_TASK_DEFAULT_ROUTING_KEY` | `labmango_backend` | Default Celery routing key |
| `CELERY_BEAT_SCHEDULER` | `django_celery_beat.schedulers:DatabaseScheduler` | Beat scheduler class |
| `REDIS_URL` | required in production | Production cache (django-redis) |
| `REDIS_SOCKET_CONNECT_TIMEOUT` | `0.5` s | Production only: Redis connect timeout |
| `REDIS_SOCKET_TIMEOUT` | `0.5` s | Production only: Redis read/write timeout |
| `CACHE_URL` | `redis://localhost:6379/1` | Local only: Redis used when `LOCAL_USE_REDIS_CACHE=True` |
| `LOCAL_USE_REDIS_CACHE` | `False` | Local only: Redis cache instead of the in-process cache |
| `CACHE_CIRCUIT_BREAKER_SECONDS` | `5` | Skip optional cache calls this long after a cache failure |

## API performance

| Variable | Default | Meaning |
| --- | --- | --- |
| `IDEMPOTENCY_KEY_RETENTION_HOURS` | `24` | How long an `Idempotency-Key` and its stored response are kept; must be greater than 0 |
| `API_MAX_CONCURRENT_SYNC_HANDLERS` | `16` | Concurrent sync (ORM) dispatches per ASGI worker (0 = unlimited) |
| `API_READ_CACHE_ENABLED` | `True` (tests: `False`) | Read-through cache with ETag/304 for opted-in GET views |
| `API_READ_CACHE_STALE_SECONDS` | `300` | Serve the previous entry this long while a slow rebuild runs (0 = off) |
| `API_READ_CACHE_MAX_BYTES` | `2097152` | Larger responses are served but not cached (0 = no cap) |
| `API_PAGINATION_COUNT_CACHE_TTL` | `15` s | Cache for paginated total counts |
| `CACHE_SINGLEFLIGHT_LOCK_TIMEOUT` | `30` s | Lifetime of the rebuild lock |
| `CACHE_SINGLEFLIGHT_WAIT_TIMEOUT` | `10` s | Waiters give up on the rebuild after this |
| `API_AUTH_CACHE_ENABLED` | `True` (tests: `False`) | Cache Labs roles and Entra binding checks |
| `API_AUTH_CACHE_TTL` | `120` s | Lifetime of those entries |
| `API_SERVER_TIMING_ENABLED` | `DJANGO_DEBUG` | `Server-Timing` response header with database and handler time |

## Throttling

Rates use DRF syntax (`10/min`). Counters live in the default cache.

| Variable | Default | Meaning |
| --- | --- | --- |
| `THROTTLE_ANON` | `60/min` | Anonymous requests per client |
| `THROTTLE_USER` | `300/min` | Authenticated requests per user |
| `THROTTLE_AUTH_LOGIN` | `10/min` | Password login per username |
| `THROTTLE_AUTH_SSO_LOGIN` | `THROTTLE_AUTH_LOGIN` | Entra login per client IP |
| `THROTTLE_AUTH_OTP` | `5/min` | OTP requests per caller |
| `THROTTLE_AUTH_REFRESH` | `30/min` | Token refresh per user |
| `THROTTLE_AUTH_IP` | `300/min` | Login and refresh per client IP |

## Authentication

| Variable | Default | Meaning |
| --- | --- | --- |
| `AAD_AUDIENCE` | Lab Mango Entra app ID | Entra ID token audience. An empty value fails check `users.E013` |
| `AAD_TENANT_ID` | Bosch tenant | Entra tenant |
| `AAD_JWKS_URL` | tenant's Microsoft JWKS URL | Entra signing keys |
| `ENTRA_FRONTEND_LOGIN_URL` | `/` | Where unauthenticated users are sent to sign in |
| `ENTRA_API_ACCESS_TOKENS_ENABLED` | `True` | Accept Entra delegated access tokens (desktop audit tool) |
| `ENTRA_API_AUDIENCES` | `api://<AAD_AUDIENCE>,<AAD_AUDIENCE>` | Accepted access-token audiences |
| `ENTRA_API_AUDIT_SCOPE` | `LabMango.Audit` | Required access-token scope |
| `ENTRA_BIND_BY_USERNAME` | `True` | First Entra login binds to the existing user with the same username |
| `ENTRA_BIND_ALLOWED_DOMAINS` | `EMAIL_USER_DOMAIN` | UPN domains allowed for that binding |
| `ENTRA_BIND_DORMANT_WARNING_DAYS` | `180` | Binding an account older than this is logged for review |
| `ENTRA_STUB_ISSUER_ENABLED` | `False` | Local only: trust the stub issuer in `tools/stubs`. Forced off in production |
| `LDAP_AUTH_URL` | `ldaps://de.bosch.com:3269` | LDAP server (local login only) |
| `LDAP_AUTH_SEARCH_BASE` | `dc=bosch,dc=com` | LDAP search base |
| `LDAP_AUTH_WHITELIST` | `admin,adminlab` | Accounts that log in locally without LDAP |
| `LDAP_AUTH_CA_CERT_FILE` | unset | CA bundle for verifying LDAPS |
| `API_KEY_ACCESS_ENABLED` | `True` / `False` | Allow API-key requests (API testing only) |
| `API_KEY_WRITE_ACCESS_ENABLED` | `False` | Allow API keys to write. Forced `False` in production |
| `REFRESH_TOKEN_COOKIE_SECURE` | `True` (local settings: `False`) | `Secure` flag on the refresh-token cookie |

## Agents and routing sync

| Variable | Default | Meaning |
| --- | --- | --- |
| `BACKEND_ID` | `workspace_a` (compose: `BACKEND_NAME`) | Identity of this backend, used by the router and in names |
| `AGENT_REQUEST_MAX_SKEW_S` | `300` | Accepted clock skew for signed agent requests |
| `AGENT_HEALTH_ONLINE_S` | `180` | Agent shown online if seen within this |
| `AGENT_HEALTH_OFFLINE_S` | `900` | Agent shown offline if not seen within this |
| `AGENT_COMMAND_VERIFY_KEYS` | empty | Public keys published to agents: `key_id=base64url_spki;...` |
| `AGENT_COMMAND_KEY_ID` | empty | Key that signs agent commands. Commands are off until it names a key in `AGENT_COMMAND_VERIFY_KEYS` |
| `AGENT_COMMAND_SIGNING_KEY_PATH` | empty | Ed25519 private key file. Set only on workers that consume the signer queue, never on the web process |
| `AGENT_COMMAND_IS_SIGNER` | `False` | Marks the signer worker; set by its start script. Any other process refuses to start when the key path is set |
| `AGENT_COMMAND_SIGNER_QUEUE` | `agent_command_signer` | Celery queue of the command signer |
| `AGENT_COMMAND_RESULT_RETENTION_DAYS` | `30` | Days a finished agent command keeps its result; `0` keeps it forever |
| `SOFTWARE_ARTIFACTORY_URL` | empty | NuGet v2 address of the software repository, `https://<server>/artifactory/api/nuget/<repository>`. Installing software is off until it and the token are set |
| `SOFTWARE_ARTIFACTORY_TOKEN` | empty | Secret. Read-only token the server uses for the package list |
| `SOFTWARE_ARTIFACTORY_USER` | empty | User name of that token. Set: `Basic`; empty: `Bearer` |
| `SOFTWARE_ARTIFACTORY_COMPUTER_TOKEN` | empty | Secret. Read-only token handed to a computer while it installs. Empty: the server's token |
| `SOFTWARE_ARTIFACTORY_COMPUTER_USER` | empty | User name of the computers' token. Set: `Basic`; empty: `Bearer` |
| `ROUTING_SYNC_AUDIENCE` | `api://labmango-<BACKEND_ID>` | Token audience for the routing sync API |
| `ROUTING_SYNC_REQUIRED_ROLE` | `Routing.Sync.Read` | App role required for routing sync |
| `ROUTING_SYNC_ENTRA_TENANT_IDS` | `AAD_TENANT_ID` | Tenants accepted for routing sync tokens |
| `ROUTING_SYNC_JWKS_URL` | `AAD_JWKS_URL` | Signing keys for routing sync tokens |
| `ROUTING_SYNC_STATIC_TOKEN_HASHES` | empty | SHA-256 hashes of static routing sync tokens |
| `ROUTING_SYNC_LONGPOLL_POLL_INTERVAL_S` | `1.0` | How often held long-polls re-read the stream head |

## Email

| Variable | Default | Meaning |
| --- | --- | --- |
| `DJANGO_EMAIL_BACKEND` | console / SMTP | Django email backend |
| `EMAIL_HOST` | empty | SMTP host |
| `EMAIL_PORT` | `25` | SMTP port |
| `EMAIL_HOST_USER` | empty | SMTP user |
| `EMAIL_HOST_PASSWORD` | empty | SMTP password |
| `EMAIL_USE_TLS` | `True` | STARTTLS |
| `DEFAULT_FROM_EMAIL` | `noreply@bosch.com` | Sender, non-production settings |
| `DJANGO_DEFAULT_FROM_EMAIL` | `Lab Mango <noreply@labmango.local>` | Sender, production |
| `DJANGO_SERVER_EMAIL` | `DJANGO_DEFAULT_FROM_EMAIL` | Production only: sender of error emails |
| `DJANGO_EMAIL_SUBJECT_PREFIX` | `[Lab Mango]` | Production only: subject prefix of error emails |
| `EMAIL_USER_DOMAIN` | `bosch.com` | Domain for user email addresses and the default Entra binding domain |

## Booking notifications and slot alerts

Details: `core/labs/features/bench_bookings/docs/notifications.md`.

| Variable | Default | Meaning |
| --- | --- | --- |
| `BOOKING_NOTIFICATIONS_ENABLED` | `False` | Master switch for email and Teams booking notifications |
| `BOOKING_NOTIFICATIONS_EMAIL_ENABLED` | `False` | Email channel |
| `BOOKING_NOTIFICATIONS_TEAMS_ENABLED` | `False` | Teams channel |
| `BOOKING_NOTIFICATIONS_IN_APP_ENABLED` | `False` | Web bell, toast and desktop notification |
| `BOOKING_NOTIFICATIONS_ENABLEMENT_CUTOFF` | empty | UTC timestamp; events before it are never sent. Required when enabled |
| `BOOKING_NOTIFICATIONS_TEAMS_WORKFLOW_URL` | empty | Power Automate workflow URL (HTTPS) for booking notifications and slot alerts; each body carries a ready-made Adaptive Card. Contract: `core/labs/features/bench_bookings/docs/power-automate.md` |
| `BOOKING_NOTIFICATIONS_TEAMS_ALLOWED_HOSTS` | empty | Exact hosts the workflow URL may use |
| `BOOKING_NOTIFICATIONS_TEAMS_EXPECTED_TENANT_ID` | empty | Tenant UUID required when Teams is enabled |
| `BOOKING_NOTIFICATIONS_QUEUE` | `booking_notifications` | Celery queue for notification tasks |
| `BOOKING_SLOT_WATCH_LEAD_MINUTES` | `15` | Slot alert lead time (1-120 min) |
| `BOOKING_SLOT_WATCH_APP_URL` | empty | Frontend address for "Book now" links and the "View booking" button in booking Teams cards |
| `BENCH_SLOT_WATCH_COLLECT_INTERVAL_SECONDS` | `60` | How often freed benches are collected (15-300 s) |

## Service desk notifications

Details: `core/service_desk/features/tickets/docs/spec.md` section 3.4.

| Variable | Default | Meaning |
| --- | --- | --- |
| `SERVICE_DESK_TEAMS_WORKFLOW_URL` | empty | Power Automate flow ("When a HTTP request is received") that receives service desk ticket events as JSON data with a ready-made Adaptive Card (`card`) to post. Contract: `core/service_desk/features/tickets/docs/power-automate.md`. Empty turns it off. Secret |
| `SERVICE_DESK_TEAMS_ALLOWED_HOSTS` | empty | Exact hosts the workflow URL may use; startup fails if the URL's host is not listed |
| `BENCH_SLOT_WATCH_DELIVER_INTERVAL_SECONDS` | `15` | How often slot alerts are sent (5-60 s) |
| `BENCH_BOOKING_RECONCILE_INTERVAL_SECONDS` | `60` | How often booking statuses are reconciled |

## Shared Teams notifications

Monitoring, telemetry, licenses, license checks, procurement, equipment loans and storage quota. Details:
`core/websocket/features/teams_delivery/docs/power-automate.md`.

| Variable | Default | Meaning |
| --- | --- | --- |
| `NOTIFICATIONS_TEAMS_WORKFLOW_URL` | empty | Power Automate flow that receives these notifications, each with a ready-made Adaptive Card. Empty turns Teams off for them (nothing is queued). Secret |
| `NOTIFICATIONS_TEAMS_ALLOWED_HOSTS` | empty | Exact hosts the workflow URL may use; startup fails if the URL's host is not listed |
| `NOTIFICATIONS_TEAMS_EXPECTED_TENANT_ID` | empty | Microsoft Entra tenant UUID; required with the URL. Private chats go only to verified identities in it |
| `NOTIFICATIONS_APP_URL` | empty | Lab Mango web address for card buttons; empty = cards without a button |
| `NOTIFICATIONS_TEAMS_DELIVER_INTERVAL_SECONDS` | `30` | How often queued Teams messages are sent (10-300 s) |

## Integrations

| Variable | Default | Meaning |
| --- | --- | --- |
| `HTTP_PROXY` | empty | Outbound HTTP proxy (Power Automate, URS) |
| `HTTPS_PROXY` | empty | Outbound HTTPS proxy |
| `NO_PROXY` | — | Hosts that bypass the proxy (read by HTTP libraries, not by the settings) |
| `OTP_PA_API` | empty | Power Automate workflow that sends the login OTP (local/LDAP login only) |
| `MONITORING_PA_API` | empty | Power Automate workflow for monitoring alerts |
| `BOOKING_PA_API` | empty | Power Automate workflow for booking messages |
| `EQUIPMENT_PA_API` | empty | Power Automate workflow for equipment messages |
| `BOOKING_APPROVAL_PA_API` | empty | Power Automate workflow for booking approvals |
| `URS_API_URL` | Bosch URS endpoint | URS group sync endpoint. Empty disables the sync |
| `URS_ACCESS_TOKEN` | empty | URS service token. The sync fails closed without it |
| `URS_API_VERIFY_SSL` | `False` | Verify the URS certificate |
| `URS_API_TIMEOUT_S` | `15` | URS request timeout per group |
| `URS_SYNC_SAFETY_BRAKE` | `False` | Block a group sync that would remove too many members |
| `URS_SYNC_MAX_REMOVAL_RATIO` | `0.5` | Brake: largest share of members one sync may remove |
| `URS_SYNC_BRAKE_MIN_MEMBERS` | `10` | Brake: groups smaller than this skip the ratio check |
| `LABS_EXCHANGE_RATE_URL` | `https://open.er-api.com/v6/latest/{base}` | Reference exchange-rate feed |
| `LABS_EXCHANGE_RATE_TIMEOUT_SECONDS` | `10` | Exchange-rate request timeout |
| `KEY_DEVICE_WEBHOOK_SECRETS` | `{}` | JSON object of key-locker webhook secrets, keyed `"<vendor>:<external_id>"` |

## Error tracking (GlitchTip)

Off unless `SENTRY_DSN` is set (`config/settings/error_tracking.py`). Deploy steps: the GlitchTip deployment guide.

| Variable | Default | Meaning |
| --- | --- | --- |
| `SENTRY_DSN` | empty | GlitchTip project DSN. Empty turns error tracking off |
| `SENTRY_ENVIRONMENT` | `production` | Environment name shown on each event |
| `SENTRY_RELEASE` | empty | Release tag on each event, for example the deployed commit |
| `SENTRY_TRACES_SAMPLE_RATE` | `0.0` | Share of requests traced. Keep `0.0`: metrics come from Grafana |

## File storage (MinIO)

| Variable | Default | Meaning |
| --- | --- | --- |
| `USE_MINIO` | `False` | Store media in MinIO instead of the local disk |
| `MINIO_ENDPOINT` | required with MinIO | MinIO host and port |
| `MINIO_ACCESS_KEY` | required with MinIO | Access key |
| `MINIO_SECRET_KEY` | required with MinIO | Secret key |
| `MINIO_BUCKET` | required with MinIO | Bucket |
| `MINIO_USE_SSL` | `False` | HTTPS to MinIO |
| `MINIO_REGION` | `us-east-1` | Region |
| `MINIO_SIGNATURE_VERSION` | `s3v4` | Signature version |
| `MINIO_QUERYSTRING_AUTH` | `False` | Signed URLs |
| `MINIO_FILE_OVERWRITE` | `False` | Overwrite files with the same name |

## Lab rules and retention

| Variable | Default | Meaning |
| --- | --- | --- |
| `PROCUREMENT_APPROVAL_REQUIRED` | `False` | Requisitions need an independent approval before they are committed |
| `LEADERBOARD_HOME_HOST_PREFIXES` | `10.` | Leaderboard: client computer names starting with one of these count as sessions from home |
| `LEADERBOARD_OFFICE_NETWORKS` | empty | Leaderboard: office networks (comma-separated CIDR), for sessions without a computer name |
| `LEADERBOARD_VPN_NETWORKS` | empty | Leaderboard: VPN networks (comma-separated CIDR), counted as home, for sessions without a computer name |
| `LEADERBOARD_MEMBER_SESSION_HOURS_TARGET` | `0` | Leaderboard: member Session Hours target per 30 days; `0` uses the lab median |
| `LEADERBOARD_BENCH_SESSION_HOURS_TARGET` | `0` | Leaderboard: bench Session Hours target per 30 days; `0` uses the lab median |
| `REFERENCE_DATA_AUTO_PROVISION` | `True` | Provision baseline reference data at the end of every `migrate` |
| `BENCH_SURFACE_DEFAULT_MM` | `1600,800` | Work surface (width,depth mm) for benches without dimensions |
| `DEVICE_OBSERVATION_RECEIPT_RETENTION_DAYS` | `14` | Retention of device observation receipts |
| `DEVICE_CONNECTION_DETACHED_RETENTION_DAYS` | `90` | Retention of detached device connections |
| `LICENSE_CHECK_RUN_RETENTION_DAYS` | `30` | Retention of license-check runs |
| `FIVE_S_PHOTO_MAX_BYTES` | `15728640` (15 MB) | Largest 5S audit photo accepted before re-encoding; bigger files get `413` |
| `FIVE_S_SHEET_PHOTO_NOTICE` | empty | The lab's photo rule (which camera, how photos reach the company computer), printed on the 5S audit sheet |
| `FIVE_S_SCHEDULED_EXPIRY_DAYS` | `14` | A scheduled 5S audit this many days past due is cancelled as expired and the schedule counts a miss |
| `FIVE_S_ENTRY_REMINDER_DAYS` | `2` | A printed 5S paper audit not entered after this many days reminds its auditor once a day |
| `FIVE_S_ACCEPT_HEIF` | `True` | Accept iPhone HEIC/HEIF photos (decoded with `pillow-heif`); `False` answers `415` with a hint to shoot JPEG |

## Deployment (compose and start scripts)

Read by `docker-compose*.yml` and `compose/*/django/start`, not by Django settings.

| Variable | Default | Meaning |
| --- | --- | --- |
| `BACKEND_NAME` | required | Workspace folder name; names the containers |
| `COMPOSE_PROFILES` | empty | `nginx`, `postgres` and/or `agent-commands` (command signer) to run those containers |
| `UVICORN_HOST` | `0.0.0.0` | Uvicorn bind address |
| `UVICORN_PORT` | `9001` (local: `8000`) | Uvicorn port |
| `WEB_CONCURRENCY` | `2` | Uvicorn worker processes |
| `FORWARDED_ALLOW_IPS` | `*` | Proxies whose `X-Forwarded-*` headers Uvicorn trusts |
| `REDIS_PORT` | required | Host port of the workspace's Redis |
| `NGINX_HTTP_PORT` | `8081` | Host HTTP port of the workspace's nginx |
| `NGINX_HTTPS_PORT` | `8443` | Host HTTPS port of the workspace's nginx |
| `POSTGRES_PORT` | `5432` | Host port of the optional PostgreSQL container |
| `POSTGRES_IMAGE` | `postgres:18.7-alpine` | Image of the optional PostgreSQL container. Do not switch an existing volume between Alpine and Debian images |
| `POSTGRES_MAX_CONNECTIONS` | `300` | PostgreSQL container: `max_connections`; budget in [database-connections.md](database-connections.md#connection-budget) |
| `POSTGRES_SHARED_BUFFERS` | `512MB` | PostgreSQL container: `shared_buffers` |
| `POSTGRES_EFFECTIVE_CACHE_SIZE` | `2GB` | PostgreSQL container: `effective_cache_size` |
| `POSTGRES_WORK_MEM` | `8MB` | PostgreSQL container: `work_mem`, per sort or hash step |
| `POSTGRES_MAINTENANCE_WORK_MEM` | `128MB` | PostgreSQL container: `maintenance_work_mem` |
| `POSTGRES_MEMORY_LIMIT` | `4g` | Memory limit of the PostgreSQL container |
| `POSTGRES_SHM_SIZE` | `256m` | `/dev/shm` of the PostgreSQL container (parallel queries) |
| `POSTGRES_DB` | — | Database created by the PostgreSQL container on first start |
| `POSTGRES_USER` | — | The app's user, created by the PostgreSQL container on first start. Owns the database; no superuser |
| `POSTGRES_PASSWORD` | — | Password of that user |
| `EXTERNAL_DATABASE` | empty | `backend.sh`: `True` = the database is external on purpose although this server still has a PostgreSQL container or volume of the workspace. Otherwise `deploy` and `backup` stop |
| `BACKUP_KEEP` | `14` | `backend.sh`: backups made by `backup` kept on the server |
| `BACKUP_KEEP_AUTOMATIC` | `10` | `backend.sh`: backups kept of those made before a deploy, and before a restore. Deploying the same release again counts separately (two stay) |
| `BACKUP_COPY_TO` | empty | `backend.sh backup`: copy to `user@host:/folder`, or to a folder that holds a file `.labmango-backups`. No spaces or `$`. Empty = no copy |
| `BACKUP_S3_ENDPOINT`, `BACKUP_S3_BUCKET` | required with the profile `backup` | Backup container: address of the S3 API (MinIO or other) and the bucket |
| `BACKUP_S3_ACCESS_KEY`, `BACKUP_S3_SECRET_KEY` | required with the profile `backup` | Backup container: its key. No other container gets it |
| `BACKUP_S3_REGION` | `us-east-1` | Backup container: region of the bucket |
| `BACKUP_S3_KEEP_DAYS` | `14` | Backup container: older backups in the bucket are deleted, except the newest 3 and the newest one with a database. `0` = delete nothing |
| `BACKUP_S3_MAX_HOURS` | `6` | Backup container: a backup that takes longer is stopped and counts as failed. 1 to 999 |
| `BACKUP_SCHEDULE` | `30 3 * * *` | Backup container: when to save, as a cron expression |
| `BACKUP_TIMEZONE` | `UTC` | Backup container: time zone of the schedule |
| `BACKUP_BASE_IMAGE` | `postgres:18.7-alpine` | Backup container: image it is built from. Alpine, same major version as the database |
| `LABMANGO_DATA_DIR` | `/srv/labmango` | `backend.sh`: parent of the workspace state folders |
| `LABMANGO_STATE_DIR` | set by `scripts/deploy/backend.sh` | Workspace state folder (env files, static files, uploads, backups, TLS) |
| `LABMANGO_LOCK_WAIT` | `600` | `backend.sh`: seconds to wait for another deploy, backup or restore of the workspace |
| `LABMANGO_READY_TIMEOUT` | `900` | `backend.sh restore` and `wait-ready`: seconds to wait until the app is ready |

## Tools and tests

| Variable | Default | Meaning |
| --- | --- | --- |
| `LABMANGO_PROXY` | `HTTPS_PROXY` | `setup_venv.py`: proxy for installing packages |
| `LABMANGO_BASE_URL` | `http://localhost:8000` | `tools/load_test`: target server |
| `LABMANGO_BEARER_TOKEN` | unset | `tools/load_test`: JWT for authenticated scenarios |
| `LABMANGO_API_KEY` | unset | `tools/load_test`: API key for authenticated scenarios |
| `LABMANGO_STUB_HOME` | `~/.labmango-stub` | `tools/stubs`: state folder |
| `LABMANGO_AUTH_TEST_PORT` | required | `config.settings.auth_test`: PostgreSQL port of the auth test cluster |
| `LABMANGO_FEATURE_TEST_PORT` | required | `config.settings.feature_test`: PostgreSQL port of the feature test cluster |
| `LABMANGO_NOTIFICATION_DISPOSABLE_PG` | unset | Notification PostgreSQL tests run only when set to `yes-disposable-local-cluster` |
