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
from core.websocket.public import queue_teams_message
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


_TEAMS_TONES = {
    Notification.SUCCESS: "success",
    Notification.WARNING: "warning",
    Notification.ERROR: "danger",
    Notification.INFO: "info",
}


def _queue_teams(
    requisition: Requisition, recipients: list[int], *, actor, event_type: str, message: str, message_type: str
) -> None:
    """The same event as a Teams card: requisition facts only, never the reason or note a user typed.

    Names a user entered (the supplier, a replaced line's description) can appear.
    """
    amount = f"{requisition.currency} {requisition.total_amount:,.2f}"
    status_label = str(requisition.get_status_display())
    queue_teams_message(
        event_type=event_type,
        title=message,
        summary=f"By {actor_name(actor)}.",
        tone=_TEAMS_TONES.get(message_type, "info"),
        facts=[
            ("Requisition", requisition.requisition_number),
            ("Status", status_label),
            ("Supplier", requisition.supplier),
            ("Total", amount),
            ("Needed by", f"{requisition.needed_by_date:%a %d %b %Y}" if requisition.needed_by_date else ""),
            ("By", actor_name(actor)),
        ],
        action=("Open requisition", requisition_path(requisition.pk)),
        data={
            "requisition": requisition.requisition_number,
            "status": {"value": requisition.status, "label": status_label},
            "supplier": requisition.supplier or None,
            "currency": requisition.currency,
            "total_amount": format(requisition.total_amount, ".2f"),
            "needed_by": requisition.needed_by_date.isoformat() if requisition.needed_by_date else None,
            "actor": actor_name(actor),
        },
        recipient_ids=recipients,
    )


def notify_users(
    user_ids: Iterable[int | None],
    *,
    actor,
    message: str,
    details: str = "",
    action_path: str = "",
    message_type: str = Notification.INFO,
    requisition: Requisition | None = None,
    event_type: str = "procurement.updated",
) -> int:
    """One notification per distinct recipient, skipping the actor; returns how many were written.

    With ``requisition``, the recipients also get a Teams card (``event_type``, e.g. ``procurement.approved``).
    """
    actor_id = getattr(actor, "pk", None)
    recipients = sorted({pk for pk in user_ids if pk is not None and pk != actor_id})[:MAX_RECIPIENTS]
    if requisition is not None and recipients:
        _queue_teams(
            requisition, recipients, actor=actor, event_type=event_type, message=message, message_type=message_type
        )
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
    requisition: Requisition,
    *,
    actor,
    message: str,
    details: str = "",
    message_type: str = Notification.INFO,
    event_type: str = "procurement.updated",
) -> int:
    return notify_users(
        requisition_followers(requisition),
        actor=actor,
        message=f"{requisition.requisition_number}: {message}",
        details=details,
        action_path=requisition_path(requisition.pk),
        message_type=message_type,
        requisition=requisition,
        event_type=event_type,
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
