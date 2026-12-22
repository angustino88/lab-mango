"""In-app notifications (and Teams cards) for 5S events someone else has to act on (spec "Async and integration").

Rows are written in the caller's transaction, so a rolled-back change notifies nobody; websocket pushes run after
commit. The acting person is never notified of their own action. Cards and rows carry the target name, score,
band, fix title and dates only, never remarks, comments or photo links.
"""

from __future__ import annotations

from collections.abc import Iterable
from datetime import timedelta
from functools import partial
from typing import Any

from django.contrib.auth import get_user_model
from django.db import transaction
from django.utils import timezone

from core.users.public import LabsPermission, users_with_permission
from core.websocket.models import Notification
from core.websocket.public import queue_teams_message
from core.websocket.publish_service import publish_user_notification

NOTIFICATION_LIFETIME = timedelta(days=14)
MAX_RECIPIENTS = 50


def audit_path(audit_id: int, view: str = "report") -> str:
    """In-app link to an audit: its report, its paper entry screen (``enter``) or the live runner (``""``)."""
    return f"/five-s/audits/{audit_id}/{view}" if view else f"/five-s/audits/{audit_id}"


def fixes_path(fix_id: int) -> str:
    return f"/five-s/fixes?open={fix_id}"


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


def notify(
    user_ids: Iterable[int | None],
    *,
    actor_id: int | None,
    message: str,
    details: str = "",
    action_path: str = "",
    message_type: str = Notification.INFO,
) -> list[int]:
    """One row per distinct recipient other than the actor; returns the recipients."""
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
    return recipients


def target_name(audit: Any) -> str:
    target = audit.target
    if target is None:
        return "Unknown target"
    return getattr(target, "name", "") or getattr(target, "sku", "") or f"#{target.pk}"


def user_name(user: Any) -> str:
    if user is None:
        return "Someone"
    return getattr(user, "display_name", "") or user.get_full_name() or user.get_username()


def _reviewer_ids(audit: Any, *, owner_id: int | None) -> list[int]:
    """Who is asked to review: the target's owner, or the lab operators when there is no active one or they audited it."""
    if owner_id is not None and owner_id != audit.auditor_id:
        if get_user_model().objects.filter(pk=owner_id, is_active=True).exists():
            return [owner_id]
    operators = users_with_permission(LabsPermission.FIVE_S_AUDIT_CONDUCT).exclude(pk=audit.auditor_id)
    return list(operators.order_by("pk").values_list("pk", flat=True)[:MAX_RECIPIENTS])


def notify_audit_submitted(audit: Any, *, actor: Any, owner_id: int | None) -> None:
    """The target owner learns the score (D2, D5: scores are not shown lab-wide), and a reviewer hears of it."""
    band = audit.get_band_display() if audit.band else ""
    notify(
        {owner_id, *_reviewer_ids(audit, owner_id=owner_id)},
        actor_id=getattr(actor, "pk", None),
        message=f"5S audit of {target_name(audit)}: {audit.total_pct}% ({band})",
        details=f"Submitted by {user_name(actor)}. It waits for review.",
        action_path=audit_path(audit.pk),
        message_type=Notification.WARNING if audit.band == "poor" else Notification.INFO,
    )


def notify_audit_returned(audit: Any, *, actor: Any) -> None:
    notify(
        [audit.auditor_id],
        actor_id=getattr(actor, "pk", None),
        message=f"5S audit of {target_name(audit)} was sent back to you",
        details=f"By {user_name(actor)}. Open it to see what needs correcting.",
        action_path=audit_path(audit.pk, "enter" if audit.entry_mode == "paper" else ""),
        message_type=Notification.WARNING,
    )


def _fix_card(fix: Any, audit: Any, *, title: str, recipients: list[int], event_type: str, event_key: str) -> None:
    queue_teams_message(
        event_type=event_type,
        title=title,
        summary=f"5S {fix.get_kind_display().lower()} at {target_name(audit)}.",
        tone="warning",
        facts=[("Fix", fix.title), ("Where", target_name(audit)), ("Due", f"{fix.due_date:%a %d %b %Y}")],
        action=("Open fix", fixes_path(fix.pk)),
        data={
            "fix_id": fix.pk,
            "title": fix.title,
            "target": target_name(audit),
            "due_date": fix.due_date.isoformat(),
        },
        recipient_ids=recipients,
        event_key=event_key,
    )


def notify_fix_assigned(fix: Any, audit: Any, *, actor: Any) -> None:
    """Fix raised or reassigned: the owner gets an in-app row and a Teams card."""
    recipients = notify(
        [fix.owner_id],
        actor_id=getattr(actor, "pk", None),
        message=f"5S fix for you: {fix.title}",
        details=f"{target_name(audit)}, due {fix.due_date:%d %b %Y}. From {user_name(actor)}.",
        action_path=fixes_path(fix.pk),
        message_type=Notification.WARNING,
    )
    if recipients:
        _fix_card(
            fix,
            audit,
            title=f"5S fix for you: {fix.title}",
            recipients=recipients,
            event_type="five_s.fix_assigned",
            event_key=f"{fix.pk}:{fix.owner_id}",
        )


def notify_fix_done(fix: Any, audit: Any, *, actor: Any, owner_id: int | None) -> None:
    notify(
        [audit.auditor_id, owner_id],
        actor_id=getattr(actor, "pk", None),
        message=f"5S fix done: {fix.title}",
        details=f"{target_name(audit)}, by {user_name(actor)}. Check it and verify.",
        action_path=fixes_path(fix.pk),
        message_type=Notification.SUCCESS,
    )


def notify_fix_reopened(fix: Any, audit: Any, *, actor: Any) -> None:
    notify(
        [fix.owner_id],
        actor_id=getattr(actor, "pk", None),
        message=f"5S fix reopened: {fix.title}",
        details=f"{target_name(audit)}, by {user_name(actor)}. Open it to see why.",
        action_path=fixes_path(fix.pk),
        message_type=Notification.WARNING,
    )


__all__ = [
    "audit_path",
    "fixes_path",
    "notify",
    "notify_audit_returned",
    "notify_audit_submitted",
    "notify_fix_assigned",
    "notify_fix_done",
    "notify_fix_reopened",
    "target_name",
    "user_name",
]
