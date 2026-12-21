"""Read selectors for one ticket child or one configuration record (item GETs, audit F11 / HTTP-4).

Each one answers 404 for a record the viewer may not read, exactly as for a missing one (ERR-5).
"""

from typing import Any

from django.db.models import Model, QuerySet

from core.service_desk.contracts import CommentVisibility
from core.service_desk.exceptions import RecordNotFoundError, TicketNotFoundError
from core.service_desk.features.tickets.application.policies import (
    can_view_internal_notes,
    can_view_restricted_attachments,
    can_view_ticket,
)
from core.service_desk.features.tickets.application.viewer_scope import visible_ticket_ids
from core.service_desk.models.attachment import TicketAttachment
from core.service_desk.models.comment import TicketComment
from core.service_desk.models.ticket import Ticket
from core.service_desk.models.ticket_link import TicketLink


def _visible_ticket(ticket_key: str, viewer: Any) -> Ticket:
    ticket = Ticket.objects.filter(key=ticket_key).first()
    if ticket is None or not can_view_ticket(viewer, ticket):
        raise TicketNotFoundError(f"Ticket {ticket_key} not found.")
    return ticket


def list_ticket_comments(ticket_key: str, *, viewer: Any) -> QuerySet[TicketComment]:
    """Live comments on a ticket the viewer may read, as a queryset so the page is cut in SQL (bounded read)."""
    ticket = _visible_ticket(ticket_key, viewer)
    comments = TicketComment.objects.select_related("author").filter(ticket=ticket, deleted_at__isnull=True)
    if not can_view_internal_notes(viewer):
        comments = comments.filter(visibility=CommentVisibility.PUBLIC.value)
    return comments.order_by("created_at", "pk")


def get_ticket_comment(ticket_key: str, comment_id: int, *, viewer: Any) -> TicketComment:
    """A live comment on the ticket that the viewer may read; internal notes only for staff."""
    ticket = _visible_ticket(ticket_key, viewer)
    comment = (
        TicketComment.objects.select_related("author")
        .filter(pk=comment_id, ticket=ticket, deleted_at__isnull=True)
        .first()
    )
    if comment is None or (
        comment.visibility != CommentVisibility.PUBLIC.value and not can_view_internal_notes(viewer)
    ):
        raise RecordNotFoundError(f"Comment {comment_id} not found.")
    return comment


def get_ticket_attachment(ticket_key: str, attachment_id: int, *, viewer: Any) -> TicketAttachment:
    """A live attachment on the ticket; restricted files only for those allowed to see them."""
    ticket = _visible_ticket(ticket_key, viewer)
    attachment = (
        TicketAttachment.objects.select_related("uploaded_by")
        .filter(pk=attachment_id, ticket=ticket, deleted_at__isnull=True)
        .first()
    )
    if attachment is None or (attachment.is_restricted and not can_view_restricted_attachments(viewer)):
        raise RecordNotFoundError(f"Attachment {attachment_id} not found.")
    return attachment


def get_ticket_link(ticket_key: str, link_id: int, *, viewer: Any) -> TicketLink:
    """A link that has the ticket at one end, when the viewer may see both tickets."""
    ticket = _visible_ticket(ticket_key, viewer)
    # Either end can be "the other ticket", whose status the link shows (ticket_status, ticket_system_state).
    link = TicketLink.objects.select_related("source__status", "target__status").filter(pk=link_id).first()
    if link is None or ticket.pk not in (link.source_id, link.target_id):
        raise RecordNotFoundError(f"Ticket link {link_id} not found.")
    ends = {link.source_id, link.target_id}
    if not ends <= visible_ticket_ids(viewer, ends):
        raise RecordNotFoundError(f"Ticket link {link_id} not found.")
    return link


def get_config_record[M: Model](model: type[M], record_id: int, *, select_related: tuple[str, ...] = ()) -> M:
    """One service desk configuration record by id (administrators only; the view checks that)."""
    queryset = model._default_manager.all()
    if select_related:
        queryset = queryset.select_related(*select_related)
    record = queryset.filter(pk=record_id).first()
    if record is None:
        raise RecordNotFoundError(f"{str(model._meta.verbose_name).capitalize()} {record_id} not found.")
    return record
