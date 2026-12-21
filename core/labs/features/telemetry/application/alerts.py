"""In-app alerts for telemetry (proposal §12): a target turning critical, a device going offline.

Only a transition alerts (levels and connectivity are stored, so a sweep that finds the same state again
notifies nobody). Recipients are the active users who manage lab operations, the same people who can open the
telemetry screens. Notification rows are written in the evaluating transaction; the websocket pushes run after
commit, so a rolled-back evaluation never notifies.
"""

from datetime import timedelta
from functools import partial

from django.db import transaction
from django.utils import timezone

from core.users.public import LabsPermission, users_with_permission
from core.websocket.contracts import TeamsChannel
from core.websocket.models import Notification
from core.websocket.public import queue_teams_message
from core.websocket.publish_service import publish_user_notification

ALERT_LIFETIME = timedelta(days=2)
MAX_RECIPIENTS = 200


def _push(notification: Notification) -> None:
    assert notification.target_user_id is not None  # notify_operators always names a recipient
    publish_user_notification(
        notification.target_user_id,
        notification.message,
        message_type=notification.message_type,
        details=notification.details or "",
        notification_id=notification.pk,
        action_path=notification.action_path,
    )


def notify_operators(
    *,
    message: str,
    details: str,
    action_path: str,
    message_type: str = Notification.WARNING,
    teams: dict | None = None,
):
    """One notification per lab operator; returns how many were written.

    ``teams`` (``queue_teams_message`` arguments without ``channel``) also posts one card to the lab operations
    channel, so a transition reaches Teams once rather than once per operator.
    """
    if teams is not None:
        queue_teams_message(channel=TeamsChannel.LAB_OPERATIONS, **teams)
    recipients = list(users_with_permission(LabsPermission.LAB_OPERATIONS_MANAGE).values_list("pk", flat=True))
    expiry = timezone.now() + ALERT_LIFETIME
    written = 0
    for user_id in recipients[:MAX_RECIPIENTS]:
        notification = Notification.objects.create(
            message=message[:255],
            details=details[:255],
            message_type=message_type,
            expiry_date=expiry,
            target_user_id=user_id,
            action_path=action_path,
        )
        transaction.on_commit(partial(_push, notification))
        written += 1
    return written


__all__ = ["notify_operators"]
