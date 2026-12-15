"""Database connection release for ORM work that runs outside Django's request cycle.

Django returns a request's connection (to the pool, or closes it) on ``request_started`` /
``request_finished``. Code that reaches the ORM through ``sync_to_async`` without that cycle — WebSocket
handlers, or a long-poll that sleeps between reads — would otherwise keep its connection checked out:
with a pool it holds a slot forever, and without one it keeps an idle connection open that is never
health-checked, so a database or PgBouncer restart breaks it permanently.
"""

from collections.abc import Awaitable, Callable
from functools import wraps
from typing import ParamSpec, TypeVar

from asgiref.sync import sync_to_async
from django.db import connections

P = ParamSpec("P")
R = TypeVar("R")


def release_connections() -> None:
    """Return or drop this thread's connections, as ``close_old_connections`` does, except inside ``atomic()``.

    A connection in an open transaction is left alone: closing it would roll the transaction back.
    """
    for connection in connections.all(initialized_only=True):
        if not connection.in_atomic_block:
            connection.close_if_unusable_or_obsolete()


def db_sync_to_async(func: Callable[P, R]) -> Callable[P, Awaitable[R]]:
    """``sync_to_async`` that releases the thread's connections before and after each call."""

    @wraps(func)
    def run(*args: P.args, **kwargs: P.kwargs) -> R:
        release_connections()  # drop a connection broken since the last call
        try:
            return func(*args, **kwargs)
        finally:
            release_connections()

    return sync_to_async(run)
