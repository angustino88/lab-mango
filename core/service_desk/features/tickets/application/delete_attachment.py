"""Delete attachment command use case."""

from dataclasses import dataclass
from typing import Any

from django.db import transaction
from django.utils import timezone

from core.service_desk.contracts import ActivityEventType
from core.service_desk.exceptions import (
    PermissionDeniedError,
)
from core.service_desk.features.tickets.application.policies import is_service_desk_agent
from core.service_desk.features.tickets.application.shared import get_attachment_for_actor
from core.service_desk.models.activity import TicketActivity
from core.service_desk.models.attachment import TicketAttachment


@dataclass(frozen=True, slots=True)
class DeleteAttachmentInput:
    attachment_id: int
    ticket_key: str | None = None


def delete_attachment(command: DeleteAttachmentInput, *, actor: Any) -> TicketAttachment:
    """Soft-delete an attachment from a service desk ticket."""
    attachment = get_attachment_for_actor(command.attachment_id, actor, ticket_key=command.ticket_key)

    is_uploader = attachment.uploaded_by_id == actor.pk
    if not (is_uploader or is_service_desk_agent(actor)):
        raise PermissionDeniedError("You do not have permission to delete this attachment.")

    with transaction.atomic():
        attachment.deleted_at = timezone.now()
        attachment.save(update_fields=["deleted_at"])

        actor_name = getattr(actor, "get_full_name", lambda: "")() or getattr(actor, "username", "Unknown")
        TicketActivity.objects.create(
            ticket=attachment.ticket,
            event_type=ActivityEventType.ATTACHMENT_REMOVED.value,
            actor=actor,
            actor_name=actor_name,
            payload={
                "attachment_id": attachment.pk,
                "filename": attachment.filename,
                "is_restricted": attachment.is_restricted,
            },
        )

    return attachment
