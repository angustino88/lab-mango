"""Turn unique-constraint violations on catalog writes into ``409 already_exists`` (audit F07).

The database constraint is the guard (AGENTS.md rule 4); this decorator only names the field that clashed,
so a duplicate name answers with a field-level conflict instead of a server error.
"""

from collections.abc import Callable, Mapping
from functools import wraps
from typing import ParamSpec, TypeVar

from django.db import IntegrityError, transaction

from core.common.db.transactions import constraint_name
from core.common.domain.errors import DetailMessage
from core.service_desk.exceptions import DuplicateConfigurationError

P = ParamSpec("P")
R = TypeVar("R")

CATEGORY_UNIQUE = {"unique_active_ticket_category_name": "name"}
PRIORITY_UNIQUE = {"unique_active_ticket_priority_name": "name"}
# ``TicketStatus.name`` is ``unique=True``; PostgreSQL names that inline constraint ``<table>_<column>_key``.
STATUS_UNIQUE = {"service_desk_ticketstatus_name_key": "name"}
TRANSITION_UNIQUE = {"unique_ticket_status_transition": "to_status_id"}
TEAM_UNIQUE = {"unique_active_sd_team_name": "name", "unique_active_sd_team_code": "code"}
LABEL_UNIQUE = {"unique_ticket_label_name_ci": "name"}
CANNED_RESPONSE_UNIQUE = {"unique_active_canned_response_title_team": "title"}

_MESSAGES = {
    "name": "A record with this name already exists.",
    "code": "A record with this code already exists.",
    "title": "A canned response with this title already exists for this team.",
    "to_status_id": "This transition already exists.",
}


def unique_conflicts(fields_by_constraint: Mapping[str, str]) -> Callable[[Callable[P, R]], Callable[P, R]]:
    """Run the command in a transaction and map the listed constraints to a field-level conflict."""

    def decorator(function: Callable[P, R]) -> Callable[P, R]:
        @wraps(function)
        def wrapped(*args: P.args, **kwargs: P.kwargs) -> R:
            try:
                with transaction.atomic():
                    return function(*args, **kwargs)
            except IntegrityError as exc:
                field = fields_by_constraint.get(constraint_name(exc) or "")
                if field is None:
                    raise
                message = _MESSAGES.get(field, "A record with this value already exists.")
                raise DuplicateConfigurationError(
                    message, details={field: DetailMessage(message, "already_exists")}
                ) from exc

        return wrapped

    return decorator
