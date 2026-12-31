"""Row locks Django has no query for."""

from __future__ import annotations

from collections.abc import Collection
from typing import Any

from django.db import connection, models


def lock_for_key_share(model: type[models.Model], pks: Collection[Any]) -> None:
    """Take the lock a foreign key to these rows takes, in the order of their keys. Call inside a transaction.

    Django's foreign keys take it only at commit, after every other lock, and in no fixed order. A write that also
    locks other rows takes it first, so that it cannot wait for such a row while it holds the others.
    """
    if not pks:
        return
    table, key = connection.ops.quote_name(model._meta.db_table), connection.ops.quote_name(model._meta.pk.column)
    with connection.cursor() as cursor:
        cursor.execute(f"SELECT {key} FROM {table} WHERE {key} = ANY(%s) ORDER BY {key} FOR KEY SHARE", [list(pks)])


__all__ = ["lock_for_key_share"]
