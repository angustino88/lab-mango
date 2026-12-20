"""Small helpers shared by the Service Desk command use cases."""

from typing import Any

from core.service_desk.exceptions import TicketNotFoundError
from core.service_desk.features.tickets.application.policies import can_view_ticket
from core.service_desk.models.ticket import Ticket

#: Default of an optional field in an update command: the request left the key out, so the value is kept.
#: ``None`` means "clear it" (JSON Merge Patch, request standard WRT-3).
UNSET: Any = object()


def actor_display_name(actor: Any, default: str = "Unknown") -> str:
    """Best human-readable name for an actor (``System`` when there is none)."""
    if actor is None:
        return "System"
    display_name = (getattr(actor, "display_name", "") or "").strip()
    if display_name:
        return display_name
    name = (getattr(actor, "name", "") or "").strip()
    if name:
        return name
    full_name = (getattr(actor, "get_full_name", lambda: "")() or "").strip()
    return full_name or getattr(actor, "username", "") or default


def actor_or_none(actor: Any) -> Any:
    """Return the actor if it is a persisted user, else ``None`` (for nullable FKs)."""
    return actor if getattr(actor, "pk", None) else None


def get_ticket_for_actor(
    ticket_key: str, actor: Any, *, select_related: tuple[str, ...] = (), lock: bool = False
) -> Ticket:
    """Load a ticket the actor is allowed to see, or raise :class:`TicketNotFoundError`.

    Invisible tickets deliberately look identical to non-existent ones so keys cannot be enumerated.
    """
    qs = Ticket.objects.all()
    if lock:
        qs = qs.select_for_update(of=("self",))
    if select_related:
        qs = qs.select_related(*select_related)
    ticket = qs.filter(key=ticket_key).first()
    if ticket is None or not can_view_ticket(actor, ticket):
        raise TicketNotFoundError(f"Ticket {ticket_key} not found.")
    return ticket
