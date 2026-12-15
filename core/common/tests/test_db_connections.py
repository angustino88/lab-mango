"""core.common.db.connections: ORM calls outside the request cycle give their connection back."""

import asyncio

import pytest
from django.db import connection, transaction

from core.common.db.connections import db_sync_to_async, release_connections


@pytest.mark.django_db(transaction=True)
def test_release_connections_returns_an_idle_connection():
    connection.ensure_connection()
    assert connection.connection is not None

    release_connections()

    assert connection.connection is None  # CONN_MAX_AGE=0: closed (or returned to the pool)


@pytest.mark.django_db(transaction=True)
def test_release_connections_keeps_a_connection_inside_atomic():
    with transaction.atomic():
        connection.ensure_connection()
        release_connections()
        assert connection.connection is not None
        assert not connection.needs_rollback


@pytest.mark.django_db(transaction=True)
def test_db_sync_to_async_releases_the_connection_after_the_call():
    seen = {}

    def query():
        with connection.cursor() as cursor:
            cursor.execute("SELECT 1")
            seen["value"] = cursor.fetchone()[0]
        return connection

    used = asyncio.run(db_sync_to_async(query)())

    assert seen["value"] == 1
    assert used.connection is None
