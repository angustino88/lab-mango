"""Small helpers shared by the Service Desk command use cases."""

from typing import Any

from core.service_desk.contracts import CommentVisibility
from core.service_desk.exceptions import RecordNotFoundError, TicketNotFoundError
from core.service_desk.features.tickets.application.policies import (
    can_view_internal_notes,
    can_view_restricted_attachments,
    can_view_ticket,
)
from core.service_desk.models.attachment import TicketAttachment
from core.service_desk.models.comment import TicketComment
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


def get_comment_for_actor(comment_id: int, actor: Any, *, ticket_key: str | None = None) -> TicketComment:
    """Load a comment the actor can read, on ``ticket_key`` when given, or raise a 404 error.

    A comment on a ticket the actor cannot see, an internal note they may not read, or a comment
    on another ticket than the URL names all look like a missing comment (ERR-5).
    """
    if ticket_key is not None:
        ticket = get_ticket_for_actor(ticket_key, actor)
        comment = TicketComment.objects.select_related("ticket").filter(pk=comment_id, ticket=ticket).first()
    else:
        comment = TicketComment.objects.select_related("ticket").filter(pk=comment_id).first()
    if (
        comment is None
        or not can_view_ticket(actor, comment.ticket)
        or (comment.visibility != CommentVisibility.PUBLIC.value and not can_view_internal_notes(actor))
    ):
        raise RecordNotFoundError(f"Comment {comment_id} not found.")
    return comment


def get_attachment_for_actor(attachment_id: int, actor: Any, *, ticket_key: str | None = None) -> TicketAttachment:
    """Load a live attachment the actor can read, on ``ticket_key`` when given, or raise a 404 error."""
    attachments = TicketAttachment.objects.select_related("ticket").filter(pk=attachment_id, deleted_at__isnull=True)
    if ticket_key is not None:
        attachments = attachments.filter(ticket=get_ticket_for_actor(ticket_key, actor))
    attachment = attachments.first()
    if (
        attachment is None
        or not can_view_ticket(actor, attachment.ticket)
        or (attachment.is_restricted and not can_view_restricted_attachments(actor))
    ):
        raise RecordNotFoundError(f"Attachment {attachment_id} not found.")
    return attachment
