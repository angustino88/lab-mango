"""config/settings/database.py: pool, timeouts and PgBouncer handling come from the environment."""

import environ
import pytest

from config.settings.database import postgres_database

URL = "postgresql://user:secret@127.0.0.1:6432/labmango"


def _build(monkeypatch, *, pool_default: bool, **variables: str) -> dict:
    monkeypatch.setenv("DATABASE_URL", URL)
    for name in (
        "DB_POOL_ENABLED",
        "DB_POOL_MIN_SIZE",
        "DB_POOL_MAX_SIZE",
        "DB_PGBOUNCER_TRANSACTION_POOLING",
        "DB_APPLICATION_NAME",
        "BACKEND_ID",
        "CONN_MAX_AGE",
    ):
        monkeypatch.delenv(name, raising=False)
    for name, value in variables.items():
        monkeypatch.setenv(name, value)
    return postgres_database(environ.Env(), pool_default=pool_default)


def test_production_default_enables_pool_and_disables_persistent_connections(monkeypatch):
    database = _build(monkeypatch, pool_default=True, CONN_MAX_AGE="60", BACKEND_ID="it")

    pool = database["OPTIONS"]["pool"]
    assert database["CONN_MAX_AGE"] == 0  # Django rejects a pool with persistent connections
    assert database["CONN_HEALTH_CHECKS"] is True
    assert (pool["min_size"], pool["max_size"], pool["timeout"]) == (2, 20, 10.0)
    assert pool["max_lifetime"] == 1800.0
    assert pool["name"] == "labmango-it"
    assert database["OPTIONS"]["application_name"] == "labmango-it"
    assert database["OPTIONS"]["connect_timeout"] == 5
    assert database["OPTIONS"]["keepalives"] == 1


def test_pool_can_be_disabled_and_falls_back_to_conn_max_age(monkeypatch):
    database = _build(monkeypatch, pool_default=True, DB_POOL_ENABLED="False", CONN_MAX_AGE="60")

    assert "pool" not in database["OPTIONS"]
    assert database["CONN_MAX_AGE"] == 60


def test_local_default_has_no_pool(monkeypatch):
    database = _build(monkeypatch, pool_default=False)

    assert "pool" not in database["OPTIONS"]
    assert database["CONN_MAX_AGE"] == 0


def test_pgbouncer_transaction_pooling_disables_server_side_cursors(monkeypatch):
    assert _build(monkeypatch, pool_default=True)["DISABLE_SERVER_SIDE_CURSORS"] is False
    database = _build(monkeypatch, pool_default=True, DB_PGBOUNCER_TRANSACTION_POOLING="True")

    assert database["DISABLE_SERVER_SIDE_CURSORS"] is True


def test_url_options_win_over_defaults(monkeypatch):
    monkeypatch.setenv("DATABASE_URL", f"{URL}?connect_timeout=2&application_name=custom")
    database = postgres_database(environ.Env(), pool_default=False)

    assert database["OPTIONS"]["connect_timeout"] == 2
    assert database["OPTIONS"]["application_name"] == "custom"


@pytest.mark.parametrize(("min_size", "max_size"), [("5", "2"), ("0", "0"), ("-1", "4")])
def test_invalid_pool_sizes_are_rejected(monkeypatch, min_size, max_size):
    with pytest.raises(ValueError, match="DB_POOL_MIN_SIZE"):
        _build(monkeypatch, pool_default=True, DB_POOL_MIN_SIZE=min_size, DB_POOL_MAX_SIZE=max_size)
