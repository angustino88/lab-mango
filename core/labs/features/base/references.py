"""Existence checks for ``<relation>_id`` write inputs (REL-10).

Resource saves exclude relation fields from ``full_clean`` and leave integrity to PostgreSQL. A foreign key
that points to nothing then fails only at commit, as an ``IntegrityError`` that no command maps, so the client
got a 500. Commands call :func:`require_existing_references` first, so the client gets ``422 does_not_exist``
on the field it sent instead.
"""

from collections.abc import Iterable, Mapping
from typing import Any

from rest_framework.exceptions import ErrorDetail
from rest_framework.exceptions import ValidationError as DRFValidationError

DOES_NOT_EXIST = "does_not_exist"
DOES_NOT_EXIST_MESSAGE = "Select an existing reference."


def does_not_exist(field: str, message: str = DOES_NOT_EXIST_MESSAGE) -> DRFValidationError:
    """Return the REL-10 error for one relation input."""
    return DRFValidationError({field: [ErrorDetail(message, code=DOES_NOT_EXIST)]})


def require_existing_references(model: Any, data: Mapping[str, Any], fields: Iterable[str]) -> None:
    """Raise ``422 does_not_exist`` for each ``<relation>_id`` in ``data`` whose target row is missing.

    ``fields`` names the ``*_id`` inputs to check; absent or null inputs are skipped. Targets are read with
    the related model's base manager, the one Django uses to load the relation, so a row the database
    foreign key accepts (a soft-deleted one included) still passes and only a missing row is rejected.
    The check is a clearer error, not the guard: the foreign key constraint stays the integrity guard.
    """
    errors: dict[str, list[ErrorDetail]] = {}
    for field in fields:
        value = data.get(field)
        if value is None:
            continue
        related_model = model._meta.get_field(field.removesuffix("_id")).related_model
        if not related_model._base_manager.filter(pk=value).exists():
            errors[field] = [ErrorDetail(DOES_NOT_EXIST_MESSAGE, code=DOES_NOT_EXIST)]
    if errors:
        raise DRFValidationError(errors)


__all__ = ["DOES_NOT_EXIST", "does_not_exist", "require_existing_references"]
