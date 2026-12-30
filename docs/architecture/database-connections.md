# Database connections: standard setup and parameters

Status: **Proposed** with [ADR 011](decisions/011-database-connection-pooling.md). Applies to every backend process
(Uvicorn workers, Celery workers, Celery beat). Code: `config/settings/database.py` (settings),
`core/common/db/connections.py` (ORM calls outside the request cycle). The database is the PostgreSQL 18 container of
the workspace's own stack (default, [ADR 012](decisions/012-bundled-postgresql-and-backups.md)) or an external one behind
PgBouncer (pg-nexus; its reference is `docs/standard-setup.md` in that repository).

## Layout

Default, one server:

```text
Uvicorn worker / Celery process
  └─ psycopg pool (2..20 connections per process)
       │  TCP 127.0.0.1:POSTGRES_PORT
       ▼
  PostgreSQL 18 container (docker-compose.prod.yml, profile "postgres", max_connections 300)
```

External:

```text
Uvicorn worker / Celery process
  └─ psycopg pool (2..20 connections per process)
       │  TCP 6432
       ▼
  PgBouncer (pg-nexus, transaction pooling, 25 server connections per database/user)
       ▼
  PostgreSQL 18 (Patroni)
```

A request borrows one connection from its process's pool for its duration and gives it back at
`request_finished`. A Celery task does the same per task. Without PgBouncer every pooled connection is a PostgreSQL
connection, idle or not; behind it only a running transaction holds one.

## Production `.postgres`

```ini
DATABASE_URL=postgresql://USER:PASS@127.0.0.1:5432/labmango   # an IP, not "localhost"
DB_PGBOUNCER_TRANSACTION_POOLING=False
# External, through PgBouncer:
# DATABASE_URL=postgresql://USER:PASS@<pgbouncer-ip>:6432/labmango
# DB_PGBOUNCER_TRANSACTION_POOLING=True
DB_POOL_ENABLED=True
DB_POOL_MIN_SIZE=2
DB_POOL_MAX_SIZE=20
DB_POOL_TIMEOUT=10
DB_POOL_MAX_IDLE=300
DB_POOL_MAX_LIFETIME=1800
DB_CONNECT_TIMEOUT=5
CONN_MAX_AGE=0
```

| Variable | Default (production) | Meaning |
| --- | --- | --- |
| `DB_POOL_ENABLED` | `True` (local: `False`) | Django's psycopg pool (`OPTIONS["pool"]`) |
| `DB_POOL_MIN_SIZE` | 2 | Connections kept open per process |
| `DB_POOL_MAX_SIZE` | 20 | Upper bound per process; at least `API_MAX_CONCURRENT_SYNC_HANDLERS` (16) + 1 |
| `DB_POOL_TIMEOUT` | 10 s | Wait for a free connection, then `PoolTimeout` (HTTP 500) |
| `DB_POOL_MAX_IDLE` | 300 s | Idle connections above `min_size` are closed after this |
| `DB_POOL_MAX_LIFETIME` | 1800 s | Every connection is replaced after this (with jitter) |
| `DB_POOL_RECONNECT_TIMEOUT` | 300 s | How long the pool keeps trying to refill after the server goes away |
| `DB_PGBOUNCER_TRANSACTION_POOLING` | `False` | `True` behind PgBouncer `pool_mode=transaction`: sets `DISABLE_SERVER_SIDE_CURSORS` |
| `DB_CONNECT_TIMEOUT` | 5 s | libpq `connect_timeout` |
| `DB_KEEPALIVES_IDLE` / `_INTERVAL` / `_COUNT` | 30 s / 10 s / 3 | TCP keepalives on every connection |
| `DB_APPLICATION_NAME` | `labmango-<BACKEND_ID>` | Shown in `pg_stat_activity` and PgBouncer `SHOW CLIENTS` |
| `CONN_MAX_AGE` | 0 | Used only when the pool is off (see below) |

Always set by the code: `ATOMIC_REQUESTS = False`, `CONN_HEALTH_CHECKS = True`. Options given in the
`DATABASE_URL` query string (for example `?sslmode=require`) take precedence over these defaults.

## Connection budget

```text
(WEB_CONCURRENCY + Celery worker processes + 1 beat) x DB_POOL_MAX_SIZE  <=  limit
```

| Database | Limit |
| --- | --- |
| PostgreSQL container | `POSTGRES_MAX_CONNECTIONS` (300) minus 10 for backups, health checks and administration. Each workspace has its own container |
| pg-nexus through PgBouncer | `max_client_conn` (1000), shared by all workspaces that use it |
| pg-nexus directly | `max_connections` (150) minus admin, replication and exporter connections |

Example: (2 + 8 + 1) x 20 = 220. Celery starts one process per CPU, so the default of 300 covers a server with up to 11
CPUs. `backend.sh deploy` calculates the sum and warns with the value to set when it does not fit.

## `CONN_MAX_AGE = 0`

`CONN_MAX_AGE` decides what Django does with a connection at the end of a request. Its effect depends on the
pool:

| Pool | `CONN_MAX_AGE` | At the end of a request | Result |
| --- | --- | --- | --- |
| On | 0 (required) | Connection goes back to the pool, stays open | Reused by the next request. Correct setting |
| On | > 0 | — | Django refuses to start: "Pooling doesn't support persistent connections" |
| Off | 0 | Connection closed | A new connection per request and per Celery task (5-10 ms each). The original slowness |
| Off | > 0 | Kept open in the thread that used it | Under Uvicorn each threadpool thread pins one connection; idle ones accumulate until `too many clients already`. Not used |

So with the pool on, `CONN_MAX_AGE = 0` has no cost: "close" means "return to the pool". The settings force it
to 0 whenever the pool is enabled, whatever the environment says. The issues below apply to both settings and
are handled:

- **ORM calls outside a request** (WebSocket handlers, the routing long-poll between reads) never reach
  `request_finished`, so nothing would return their connection. They use
  `core.common.db.connections.db_sync_to_async`, which releases it after each call (and leaves it alone
  inside `atomic()`). New code that reaches the ORM from async code outside a view must use it too.
- **Broken connections** after a PostgreSQL or PgBouncer restart: the pool checks each connection before
  lending it (`CONN_HEALTH_CHECKS`, one extra round trip, ~60 µs on the same host) and refills itself.
- **Long transactions** hold their connection (and a PgBouncer server connection) until they end; the pool
  cannot help. PostgreSQL ends them after `idle_in_transaction_session_timeout` (5 min) or
  `statement_timeout` (10 min). Both databases set the same values; a migration step longer than 10 minutes
  must raise `statement_timeout` for itself.
- **Celery prefork**: Celery 5.6 closes the pool in each forked child, so children never share the parent's
  sockets.

## Transaction pooling rules

Behind PgBouncer `pool_mode=transaction`, consecutive transactions of one Django connection may run on
different PostgreSQL connections. Code must not rely on session state:

| Allowed | Not allowed |
| --- | --- |
| `pg_advisory_xact_lock` (transaction-scoped) | `pg_advisory_lock` (session-scoped) |
| `SET LOCAL` inside `atomic()` | Session `SET` outside a transaction |
| `select_for_update()` inside `atomic()` | `LISTEN` / `NOTIFY` listeners |
| `QuerySet.iterator()` (reads the whole result client-side) | Server-side cursors across transactions, temporary tables |

## Measured effect

PostgreSQL 18.7 with the pg-nexus parameters, PgBouncer 1.22, same host, four queries per request:

| Path | DB time per request (p50) | Throughput, 16 threads |
| --- | --- | --- |
| New connection per request, direct | 9.5 ms | 191 req/s |
| New connection per request, PgBouncer | 5.7 ms | 247 req/s |
| Pool, PgBouncer (this setup) | 1.3 ms | 809 req/s |

## Checks

| Check | Expected |
| --- | --- |
| `select application_name, count(*) from pg_stat_activity group by 1` (direct) or `SHOW CLIENTS` (PgBouncer) | about `processes x DB_POOL_MIN_SIZE` to `x DB_POOL_MAX_SIZE` for `labmango-<BACKEND_ID>`, stable over time |
| PgBouncer `pgbouncer_pools_client_waiting_connections` (external only) | 0 |
| Backend logs | no `PoolTimeout`, no `too many clients` |
| `SHOW TimeZone` | `UTC` exactly |

Rollback: `DB_POOL_ENABLED=False` and redeploy (back to one connection per request).
