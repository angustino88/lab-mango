"""Update comment command use case."""

from dataclasses import dataclass
from typing import Any

from django.db import transaction
from django.utils import timezone

from core.service_desk.contracts import ActivityEventType
from core.service_desk.exceptions import (
    CommentAuthorMismatchError,
    CommentEditWindowExpiredError,
)
from core.service_desk.features.tickets.application.policies import can_edit_or_delete_comment
from core.service_desk.features.tickets.application.shared import get_comment_for_actor
from core.service_desk.models.activity import TicketActivity
from core.service_desk.models.comment import TicketComment


@dataclass(frozen=True, slots=True)
class UpdateCommentInput:
    comment_id: int
    body: str
    ticket_key: str | None = None


def update_comment(command: UpdateCommentInput, *, actor: Any) -> TicketComment:
    """Edit an existing ticket comment within the allowed window."""
    comment = get_comment_for_actor(command.comment_id, actor, ticket_key=command.ticket_key)

    if comment.author_id != actor.pk:
        raise CommentAuthorMismatchError("You can only edit comments you authored.")

    if not can_edit_or_delete_comment(actor, comment):
        raise CommentEditWindowExpiredError("The window to edit this comment has expired or the comment was deleted.")

    old_body = comment.body
    with transaction.atomic():
        comment.body = command.body
        comment.edited_at = timezone.now()
        comment.save(update_fields=["body", "edited_at"])

        actor_name = getattr(actor, "get_full_name", lambda: "")() or getattr(actor, "username", "Unknown")
        TicketActivity.objects.create(
            ticket=comment.ticket,
            event_type=ActivityEventType.COMMENT_EDITED.value,
            actor=actor,
            actor_name=actor_name,
            payload={
                "comment_id": comment.pk,
                "visibility": comment.visibility,
                "old_body": old_body,
                "new_body": comment.body,
            },
        )

    return comment
