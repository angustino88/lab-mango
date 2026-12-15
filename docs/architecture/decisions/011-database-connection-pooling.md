# ADR 011 — Per-process PostgreSQL connection pool in production

- Status: **Proposed** (needs owner approval: changes the production database connection default)
- Date: 2026-12-15
- Risk: T2 (infrastructure, settings, every request and Celery task)
- Scope: `config/settings/database.py`, `config/settings/base.py`, `config/settings/production.py`,
  `core/common/db/connections.py`, WebSocket handlers, routing long-poll, `.envs/.production/.postgres.example`

## Context

Production ran with `CONN_MAX_AGE = 0` and `DB_POOL_ENABLED = False`, so every HTTP request and every
Celery task opened a new connection (TCP, SCRAM authentication, session setup) and closed it at the end.
`CONN_MAX_AGE > 0` is not a fix under Uvicorn: each threadpool thread pins its own connection, which
exhausted `max_connections` in the load test of `docs/proposals/backend-api-performance-architecture.md`.

Measured (PostgreSQL 16 + PgBouncer 1.22 with the pg-nexus `pgbouncer.ini`, same host, 4 CPUs):

| Path | Django DB lifecycle, 4 queries, p50 | 16 threads | Real ASGI app, 1 client, p50 | 4 clients |
| --- | --- | --- | --- | --- |
| Direct PostgreSQL, no pool | 9.4 ms | 200 req/s | 15.7 ms | 152 req/s |
| PgBouncer, no pool | 5.7 ms | 248 req/s | 11.3 ms | 196 req/s |
| PgBouncer + pool | 1.1 ms | 866 req/s | 8.4 ms | 234 req/s |
| Direct PostgreSQL + pool | 1.4 ms | 808 req/s | 7.5 ms | — |

"Real ASGI app" is `config.asgi` with production settings and 2 Uvicorn workers, with a load generator on the
same 4 CPUs, so its throughput figures are CPU-bound and understate the gain.

## Decision

1. Production enables Django's psycopg pool (`OPTIONS["pool"]`) by default: `DB_POOL_ENABLED=True`,
   `min_size 2`, `max_size 20`, `timeout 10 s`, `max_idle 300 s`, `max_lifetime 1800 s`. The pool health-checks
   connections (`CONN_HEALTH_CHECKS`) before lending them. Local development keeps the pool off unless enabled.
2. All environments set `connect_timeout` (5 s), TCP keepalives and `application_name`
   (`labmango-<BACKEND_ID>`).
3. Against pg-nexus the backend connects to PgBouncer (6432) and sets `DB_PGBOUNCER_TRANSACTION_POOLING=True`,
   which sets `DISABLE_SERVER_SIDE_CURSORS` (Django's requirement for transaction pooling).
4. ORM calls outside Django's request cycle (WebSocket handlers, the routing long-poll between reads) use
   `core.common.db.connections.db_sync_to_async`, which returns the connection after each call. Without it a
   pooled connection stays checked out for the life of the thread or the long-poll wait (up to 30 s), and a
   connection broken by a database restart is never replaced.

## Consequences

- Connection budget: `(WEB_CONCURRENCY + Celery worker processes + beat) x DB_POOL_MAX_SIZE` must stay within
  PgBouncer `max_client_conn` (1000), or PostgreSQL `max_connections` when connecting directly. Celery 5.6
  closes the pool in each forked prefork child, so children never share the parent's sockets.
- A request that cannot get a connection within `DB_POOL_TIMEOUT` fails with `PoolTimeout` (500) instead of
  queueing indefinitely.
- With `DB_PGBOUNCER_TRANSACTION_POOLING=True`, `QuerySet.iterator()` reads the whole result client-side. The
  current callers (telemetry history, licence expiry alerts, requisition audit) already hold or bound their
  results in memory.
- Existing deployments keep their behaviour until their `.postgres` sets `DB_POOL_ENABLED=True` (the template
  set it to `False` explicitly). Roll back by setting `DB_POOL_ENABLED=False`.
