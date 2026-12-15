"""PostgreSQL connection settings shared by every environment.

Why a pool: with ``CONN_MAX_AGE = 0`` and no pool, every request (and every Celery task) opens a new
connection: TCP + SCRAM authentication + session setup, about 5-9 ms before the first query on a local
network, and a fresh backend with cold caches when PostgreSQL is reached directly. Under ASGI a
persistent connection (``CONN_MAX_AGE > 0``) is not an option either: each threadpool thread pins its own
connection and idle ones pile up until ``too many clients already``. Django's psycopg pool
(``OPTIONS["pool"]``) keeps a bounded set of open connections per process and lends one to a request
only while it runs, so connections are reused without being pinned.

Behind PgBouncer in transaction pooling mode (pg-nexus), set ``DB_PGBOUNCER_TRANSACTION_POOLING=True``:
consecutive transactions of one client may run on different server connections, so server-side cursors
(``QuerySet.iterator()`` outside a transaction) must be disabled
(https://docs.djangoproject.com/en/5.2/ref/databases/#transaction-pooling-server-side-cursors).
"""

from typing import Any

import environ


def postgres_database(env: environ.Env, *, url_var: str = "DATABASE_URL", pool_default: bool) -> dict[str, Any]:
    """Return a Django ``DATABASES`` entry for PostgreSQL, configured from the environment."""
    database: dict[str, Any] = env.db(url_var)
    database["ATOMIC_REQUESTS"] = False
    # Validates a reused connection once per request before use: a connection broken by a PostgreSQL or
    # PgBouncer restart is replaced instead of failing the request. With a pool, the pool runs the check.
    database["CONN_HEALTH_CHECKS"] = True
    database["DISABLE_SERVER_SIDE_CURSORS"] = env.bool("DB_PGBOUNCER_TRANSACTION_POOLING", default=False)

    options: dict[str, Any] = database.setdefault("OPTIONS", {})
    # Fail fast when the server is unreachable instead of hanging on the OS TCP timeout (minutes).
    options.setdefault("connect_timeout", env.int("DB_CONNECT_TIMEOUT", default=5))
    # Shows which backend owns a connection in pg_stat_activity and PgBouncer's SHOW CLIENTS.
    application_name = env.str("DB_APPLICATION_NAME", default="") or (
        f"labmango-{env.str('BACKEND_ID', default='') or 'backend'}"
    )
    options.setdefault("application_name", application_name[:63])
    # Detect a peer that disappeared (host crash, NAT/firewall drop) on idle pooled connections.
    options.setdefault("keepalives", 1)
    options.setdefault("keepalives_idle", env.int("DB_KEEPALIVES_IDLE", default=30))
    options.setdefault("keepalives_interval", env.int("DB_KEEPALIVES_INTERVAL", default=10))
    options.setdefault("keepalives_count", env.int("DB_KEEPALIVES_COUNT", default=3))

    if env.bool("DB_POOL_ENABLED", default=pool_default):
        # Django refuses a pool together with persistent connections; the pool owns reuse.
        database["CONN_MAX_AGE"] = 0
        min_size = env.int("DB_POOL_MIN_SIZE", default=2)
        max_size = env.int("DB_POOL_MAX_SIZE", default=20)
        if not 0 <= min_size <= max_size or max_size < 1:
            raise ValueError("DB_POOL_MIN_SIZE and DB_POOL_MAX_SIZE must satisfy 0 <= min <= max and max >= 1.")
        options["pool"] = {
            "min_size": min_size,
            # Per process. Keep it at least API_MAX_CONCURRENT_SYNC_HANDLERS (plus the WebSocket thread), and
            # keep processes x max_size within PgBouncer's max_client_conn (or PostgreSQL's max_connections
            # when connecting directly).
            "max_size": max_size,
            # Seconds a request waits for a free connection before failing (PoolTimeout -> 500).
            "timeout": env.float("DB_POOL_TIMEOUT", default=10.0),
            # Close connections idle longer than this, down to min_size.
            "max_idle": env.float("DB_POOL_MAX_IDLE", default=300.0),
            # Recycle every connection after this many seconds (with jitter) so server-side memory and
            # PgBouncer/PostgreSQL restarts never leave a connection alive forever.
            "max_lifetime": env.float("DB_POOL_MAX_LIFETIME", default=1800.0),
            # Keep retrying to refill the pool for this long after the server goes away.
            "reconnect_timeout": env.float("DB_POOL_RECONNECT_TIMEOUT", default=300.0),
            "name": application_name[:63],
        }
    else:
        options.pop("pool", None)
        database["CONN_MAX_AGE"] = env.int("CONN_MAX_AGE", default=0)
    return database
