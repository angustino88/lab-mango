"""``If-Match`` preconditions for ticket writes (request standard WRT-9, response standard RW-5).

The ticket ``ETag`` is ``"ticket-{id}-v{version}"``. During the staged move from the body ``version`` field
(audit F05) a write may carry either: ``If-Match`` wins when both are sent, a stale ``If-Match`` is ``412``, and a
write that needs a version and carries neither is ``428``.
"""

from typing import Any

from django.utils.http import parse_etags

from core.service_desk.exceptions import (
    TicketNotFoundError,
    TicketPreconditionFailedError,
    TicketPreconditionRequiredError,
)
from core.service_desk.features.tickets.application.policies import visible_tickets
from core.service_desk.models.ticket import Ticket


def ticket_etag(ticket_id: int, version: int) -> str:
    return f'"ticket-{ticket_id}-v{version}"'


def expected_version(
    *, actor: Any, ticket_key: str, if_match: str | None, body_version: int | None, required: bool
) -> tuple[int | None, bool]:
    """Return the version the write must find, and whether it came from ``If-Match``."""
    if if_match is None:
        if body_version is None and required:
            raise TicketPreconditionRequiredError("If-Match is required to change a ticket.")
        return body_version, False
    row = visible_tickets(Ticket.objects.all(), actor).filter(key=ticket_key).values("pk", "version").first()
    if row is None:
        raise TicketNotFoundError(f"Ticket {ticket_key} not found.")
    tags = parse_etags(if_match)
    if tags != ["*"] and ticket_etag(row["pk"], row["version"]) not in tags:
        raise TicketPreconditionFailedError("This ticket has changed. Reload it and try again.")
    return row["version"], True
