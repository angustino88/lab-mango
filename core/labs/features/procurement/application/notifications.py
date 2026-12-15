"""In-app notifications for requisition events that someone else has to act on or should know about.

Rows are written in the caller's transaction (so a rolled-back change notifies nobody); the websocket pushes run
after commit, as for telemetry alerts. The acting person is never notified of their own action.
"""

from collections.abc import Iterable
from datetime import timedelta
from functools import partial

from django.db import transaction
from django.utils import timezone

from core.labs.models import Requisition, RequisitionCollaborator
from core.websocket.models import Notification
from core.websocket.publish_service import publish_user_notification

NOTIFICATION_LIFETIME = timedelta(days=14)
MAX_RECIPIENTS = 200


def requisition_path(requisition_id: int) -> str:
    """In-app link that opens the requisition (the register reads ``open``)."""
    return f"/requisitions?open={requisition_id}"


def _push(notification: Notification) -> None:
    assert notification.target_user_id is not None
    publish_user_notification(
        notification.target_user_id,
        notification.message,
        message_type=notification.message_type,
        details=notification.details or "",
        notification_id=notification.pk,
        action_path=notification.action_path,
    )


def notify_users(
    user_ids: Iterable[int | None],
    *,
    actor,
    message: str,
    details: str = "",
    action_path: str = "",
    message_type: str = Notification.INFO,
) -> int:
    """One notification per distinct recipient, skipping the actor; returns how many were written."""
    actor_id = getattr(actor, "pk", None)
    recipients = sorted({pk for pk in user_ids if pk is not None and pk != actor_id})[:MAX_RECIPIENTS]
    expiry = timezone.now() + NOTIFICATION_LIFETIME
    for user_id in recipients:
        notification = Notification.objects.create(
            message=message[:255],
            details=details[:255],
            message_type=message_type,
            expiry_date=expiry,
            target_user_id=user_id,
            action_path=action_path,
        )
        transaction.on_commit(partial(_push, notification))
    return len(recipients)


def requisition_followers(requisition: Requisition) -> set[int]:
    """The owner (creator) and every invited collaborator."""
    followers = set(
        RequisitionCollaborator.objects.filter(requisition_id=requisition.pk).values_list("user_id", flat=True)
    )
    if requisition.creator_id is not None:
        followers.add(requisition.creator_id)
    return followers


def notify_followers(
    requisition: Requisition, *, actor, message: str, details: str = "", message_type: str = Notification.INFO
) -> int:
    return notify_users(
        requisition_followers(requisition),
        actor=actor,
        message=f"{requisition.requisition_number}: {message}",
        details=details,
        action_path=requisition_path(requisition.pk),
        message_type=message_type,
    )


def actor_name(actor) -> str:
    if actor is None or not getattr(actor, "pk", None):
        return "An integration"
    return getattr(actor, "display_name", "") or actor.get_full_name() or actor.get_username()


__all__ = [
    "actor_name",
    "notify_followers",
    "notify_users",
    "requisition_followers",
    "requisition_path",
]
