"""Atomic command boundary for location writes, with unique-constraint failures named by field (409 ``already_exists``)."""

from collections.abc import Callable, Mapping
from functools import wraps
from typing import ParamSpec, TypeVar

from django.db import IntegrityError

from core.common.db.transactions import atomic_command, constraint_name
from core.labs.features.locations.exceptions import LocationAlreadyExists, LocationConflict

P = ParamSpec("P")
R = TypeVar("R")


def location_atomic_command(
    conflict: type[LocationConflict], *, constraint_fields: Mapping[str, str]
) -> Callable[[Callable[P, R]], Callable[P, R]]:
    """``atomic_command`` whose listed unique constraints become ``already_exists`` on the field they guard.

    ``constraint_fields`` maps a PostgreSQL constraint name to the request field it guards. A race that
    passes the application check still fails on the constraint and gets the same 409 the check gives.
    """
    base = atomic_command(conflict, constraints=tuple(constraint_fields))

    def decorator(function: Callable[P, R]) -> Callable[P, R]:
        guarded = base(function)

        @wraps(function)
        def wrapped(*args: P.args, **kwargs: P.kwargs) -> R:
            try:
                return guarded(*args, **kwargs)
            except conflict as exc:
                cause = exc.__cause__
                field = (
                    constraint_fields.get(constraint_name(cause) or "") if isinstance(cause, IntegrityError) else None
                )
                if field is None:
                    raise
                raise LocationAlreadyExists(field=field) from cause

        return wrapped

    return decorator


__all__ = ["location_atomic_command"]
