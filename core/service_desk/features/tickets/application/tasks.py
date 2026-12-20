"""Celery tasks for Service Desk outbox processing, auto-closing, and security scans."""

import logging
import re
from datetime import timedelta

from django.conf import settings
from django.core.mail import EmailMultiAlternatives
from django.db import transaction
from django.template.loader import render_to_string
from django.utils import timezone

from config.celery_app import app as celery_app
from core.infrastructure.teams.service import post_teams_json
from core.service_desk.contracts import (
    NON_SLA_TICKET_TYPES,
    ActivityEventType,
    AttachmentScanStatus,
    OutboxChannel,
    OutboxStatus,
    SystemState,
)
from core.service_desk.features.tickets.application.attachment_scanner import get_scanner
from core.service_desk.features.tickets.application.notifications import queue_ticket_notifications
from core.service_desk.models.activity import TicketActivity
from core.service_desk.models.attachment import TicketAttachment
from core.service_desk.models.outbox import NotificationOutbox
from core.service_desk.models.settings import ServiceDeskSettings
from core.service_desk.models.status import TicketStatus
from core.service_desk.models.ticket import Ticket
from core.websocket.models import Notification
from core.websocket.publish_service import publish_user_notification

IN_APP_LIFETIME = timedelta(days=14)

logger = logging.getLogger(__name__)


OUTBOX_LEASE_SECONDS = 300


def _absolute_link(deep_link: str) -> str:
    base = (getattr(settings, "SERVICE_DESK_BASE_URL", "") or "").rstrip("/")
    if deep_link.startswith("/") and base:
        return f"{base}{deep_link}"
    return deep_link


_HEX_COLOUR = re.compile(r"^#[0-9A-Fa-f]{6}$")
_NEUTRAL_PRIORITY_COLOUR = "#4b5563"
# Fields the unassigned-ticket template shows in its details card (priority and assignee have their own rows).
_UNASSIGNED_DETAIL_FIELDS = ("Type", "Category", "Team", "Requester", "Opened")


def _unassigned_ticket_context(payload: dict, *, link: str) -> dict:
    """Allowlisted context for ``emails/service_desk_unassigned_ticket.html``."""
    facts = {str(f.get("title")): str(f.get("value") or "") for f in payload.get("facts") or [] if isinstance(f, dict)}
    colour = str(payload.get("priority_color") or "")
    return {
        "ticket_key": str(payload.get("ticket_key", "")),
        "ticket_subject": str(payload.get("ticket_subject", "")),
        "requester": str(payload.get("requester_name") or facts.get("Requester") or ""),
        "opened_at": str(payload.get("opened_at") or ""),
        "priority": facts.get("Priority", ""),
        "priority_color": colour if _HEX_COLOUR.match(colour) else _NEUTRAL_PRIORITY_COLOUR,
        "details": [(label, facts[label]) for label in _UNASSIGNED_DETAIL_FIELDS if facts.get(label)],
        "link": link,
    }


def _email_bodies(payload: dict, *, subject: str, message: str, link: str) -> tuple[str, str]:
    """Plain-text and HTML bodies. Only the changes the notification filter kept are listed (``payload['changes']``)."""
    key = str(payload.get("ticket_key", ""))
    heading = subject.removeprefix(f"[{key}] ") if key else subject
    changes = [row for row in payload.get("changes") or [] if isinstance(row, dict)]
    lines = [message]
    if changes:
        lines.append("")
        for row in changes:
            old = row.get("old")
            lines.append(
                f"{row.get('label')}: {old} -> {row.get('new')}" if old else f"{row.get('label')}: {row.get('new')}"
            )
    if link:
        lines += ["", f"View ticket: {link}"]
    if payload.get("email_template") == "unassigned_ticket":
        html = render_to_string(
            "emails/service_desk_unassigned_ticket.html", _unassigned_ticket_context(payload, link=link)
        )
        return "\n".join(lines), html
    html_body = render_to_string(
        "emails/service_desk_notification.html",
        {
            "heading": heading,
            "ticket_key": key,
            "message": message,
            "changes": changes,
            "link": link,
            "footer_reason": payload.get("footer_reason") or "",
        },
    )
    return "\n".join(lines), html_body


class _DispatchError(Exception):
    """A delivery that did not go through. ``permanent`` failures are not retried. The text is a safe code only."""

    def __init__(self, code: str, *, permanent: bool) -> None:
        super().__init__(code)
        self.permanent = permanent


def _teams_card(payload: dict, *, link: str) -> dict:
    """Adaptive Card message for a Teams "post to a channel when a webhook request is received" workflow."""
    body: list[dict] = [
        {
            "type": "TextBlock",
            "text": str(payload.get("subject", "")),
            "weight": "Bolder",
            "size": "Medium",
            "wrap": True,
        },
        {"type": "TextBlock", "text": str(payload.get("intro") or payload.get("message", "")), "wrap": True},
    ]
    facts = [
        {"title": str(f.get("title", "")), "value": str(f.get("value", ""))}
        for f in payload.get("facts") or []
        if isinstance(f, dict)
    ]
    if facts:
        body.append({"type": "FactSet", "facts": facts})
    card: dict = {
        "$schema": "http://adaptivecards.io/schemas/adaptive-card.json",
        "type": "AdaptiveCard",
        "version": "1.4",
        "body": body,
    }
    if link.startswith("https://"):
        card["actions"] = [{"type": "Action.OpenUrl", "title": "View ticket", "url": link}]
    return {
        "type": "message",
        "attachments": [
            {"contentType": "application/vnd.microsoft.card.adaptive", "contentUrl": None, "content": card}
        ],
    }


def _post_to_teams(payload: dict) -> None:
    url = getattr(settings, "SERVICE_DESK_TEAMS_WORKFLOW_URL", "") or ""
    if not url:
        raise _DispatchError("teams_not_configured", permanent=True)
    result = post_teams_json(url, _teams_card(payload, link=_absolute_link(payload.get("deep_link", ""))))
    if not result.sent:
        raise _DispatchError(f"teams_{result.code.value}", permanent=not result.retryable)


def _claim_outbox_batch(batch_size: int) -> list[int]:
    """Lease a batch of due rows so concurrent workers never dispatch the same notification twice.

    Rows are locked with ``SKIP LOCKED`` and pushed ``OUTBOX_LEASE_SECONDS`` into the future; if the worker dies
    mid-batch they simply become due again afterwards.
    """
    now = timezone.now()
    with transaction.atomic():
        ids = list(
            NotificationOutbox.objects.select_for_update(skip_locked=True)
            .filter(status=OutboxStatus.PENDING.value, next_attempt_at__lte=now)
            .order_by("created_at")
            .values_list("pk", flat=True)[:batch_size]
        )
        if ids:
            NotificationOutbox.objects.filter(pk__in=ids).update(
                next_attempt_at=now + timedelta(seconds=OUTBOX_LEASE_SECONDS)
            )
    return ids


@celery_app.task(name="service_desk.process_notification_outbox")
def process_notification_outbox(batch_size: int = 50) -> int:
    """Dequeue pending notification outbox rows and dispatch via email and in-app websocket."""
    claimed_ids = _claim_outbox_batch(batch_size)
    records = NotificationOutbox.objects.select_related("recipient").filter(pk__in=claimed_ids).order_by("created_at")

    processed_count = 0
    for record in records:
        recipient = record.recipient
        payload = record.payload or {}
        channel = record.channel

        try:
            if channel == OutboxChannel.EMAIL.value:
                # A user row mails the user (while active); an address row mails a lab management list.
                if recipient is not None:
                    recipient_email = recipient.email if recipient.is_active else ""
                else:
                    recipient_email = record.recipient_email
                if recipient_email:
                    subject = payload.get("subject", "Service desk notification")
                    message = payload.get("message", "")
                    deep_link = _absolute_link(payload.get("deep_link", ""))

                    text_body, html_body = _email_bodies(payload, subject=subject, message=message, link=deep_link)

                    email = EmailMultiAlternatives(
                        subject=subject,
                        body=text_body,
                        from_email=settings.DEFAULT_FROM_EMAIL,
                        to=[recipient_email],
                    )
                    email.attach_alternative(html_body, "text/html")
                    email.send(fail_silently=False)

            elif channel == OutboxChannel.TEAMS.value:
                _post_to_teams(payload)

            elif channel == OutboxChannel.IN_APP.value and recipient is not None:
                # Saved for the bell and pushed to this recipient only (never the broadcast channel).
                deep_link = payload.get("deep_link", "")
                notification = Notification.objects.create(
                    target_user_id=recipient.pk,
                    message=str(payload.get("subject") or "Service desk ticket update")[:255],
                    details=str(payload.get("message", ""))[:255],
                    message_type=Notification.INFO,
                    expiry_date=timezone.now() + IN_APP_LIFETIME,
                    action_path=deep_link if deep_link.startswith("/") and not deep_link.startswith("//") else "",
                )
                publish_user_notification(
                    recipient.pk,
                    notification.message,
                    message_type=notification.message_type,
                    details=notification.details,
                    notification_id=notification.pk,
                    action_path=notification.action_path,
                )

            record.status = OutboxStatus.SENT.value
            record.sent_at = timezone.now()
            record.error_message = ""
            record.save(update_fields=["status", "sent_at", "error_message"])
            processed_count += 1

        except Exception as exc:
            logger.exception("Failed to dispatch notification outbox record %s: %s", record.pk, exc)
            record.attempts += 1
            if record.attempts >= 5 or (isinstance(exc, _DispatchError) and exc.permanent):
                record.status = OutboxStatus.FAILED.value
            else:
                backoff_seconds = (2**record.attempts) * 30
                record.next_attempt_at = timezone.now() + timedelta(seconds=backoff_seconds)
            record.error_message = str(exc)
            record.save(update_fields=["attempts", "status", "next_attempt_at", "error_message"])

    return processed_count


@celery_app.task(name="service_desk.auto_close_resolved_tickets")
def auto_close_resolved_tickets() -> int:
    """Auto-close tickets in Resolved system state exceeding the configured auto_close_days."""
    app_settings = ServiceDeskSettings.get_solo()
    if not app_settings.auto_close_days or app_settings.auto_close_days <= 0:
        return 0

    cutoff = timezone.now() - timedelta(days=app_settings.auto_close_days)
    closed_status = TicketStatus.objects.filter(is_final=True, is_active=True).order_by("sort_order", "id").first()
    if not closed_status:
        logger.warning("Auto-close skipped: no active status is flagged as final (is_final).")
        return 0

    eligible_tickets = (
        Ticket.objects.select_related("status", "category", "priority", "requester", "assignee")
        .filter(
            status__system_state=SystemState.DONE.value,
            resolved_at__lte=cutoff,
            closed_at__isnull=True,
        )
        .exclude(status=closed_status)
    )

    closed_count = 0
    for ticket in eligible_tickets:
        with transaction.atomic():
            old_status_name = ticket.status.name
            ticket.status = closed_status
            ticket.closed_at = timezone.now()
            ticket.sla_paused_at = None
            ticket.version += 1
            ticket.save(update_fields=["status", "closed_at", "sla_paused_at", "version"])

            TicketActivity.objects.create(
                ticket=ticket,
                event_type=ActivityEventType.STATUS_CHANGED.value,
                actor=None,
                actor_name="System",
                payload={
                    "from_status": old_status_name,
                    "to_status": closed_status.name,
                    "reason": f"Automatically closed after {app_settings.auto_close_days} days in resolved state.",
                },
            )

            queue_ticket_notifications(ticket, "status_changed", actor=None)
            closed_count += 1

    return closed_count


@celery_app.task(name="service_desk.scan_pending_attachments")
def scan_pending_attachments() -> int:
    """Scan quarantined attachments with the configured scanner and release the clean ones."""
    scanner = get_scanner()
    pending_attachments = TicketAttachment.objects.filter(
        scan_status=AttachmentScanStatus.PENDING.value,
        deleted_at__isnull=True,
    )
    scanned_count = 0
    for attachment in pending_attachments:
        try:
            result = scanner(attachment)
            attachment.scan_status = AttachmentScanStatus(result).value
            attachment.save(update_fields=["scan_status"])
            scanned_count += 1
        except Exception as exc:
            # Leave it quarantined (pending) so the next run retries; never fail open.
            logger.error("Scan failure on attachment %s: %s", attachment.pk, exc)

    return scanned_count


SLA_SCAN_BATCH = 500


@celery_app.task(name="service_desk.flag_sla_breaches")
def flag_sla_breaches() -> int:
    """Stamp and announce response / resolution SLA breaches on unfinished, un-paused tickets."""
    if not ServiceDeskSettings.get_solo().sla_enabled:
        return 0

    now = timezone.now()
    base = (
        Ticket.objects.select_related("status", "team", "team__lead", "assignee", "requester", "priority")
        .exclude(status__system_state=SystemState.DONE.value)
        # Feedback-style types never carry SLA clocks; skipping them also ignores any stale deadline columns.
        .exclude(ticket_type__in=NON_SLA_TICKET_TYPES)
        .filter(sla_paused_at__isnull=True)
    )
    breached = 0
    windows = (
        ("response", "response_due_at", "response_breached_at", {"first_response_at__isnull": True}),
        ("resolution", "resolution_due_at", "resolution_breached_at", {}),
    )
    for kind, due_field, flag_field, extra_filter in windows:
        due_tickets = base.filter(
            **{f"{due_field}__lte": now, f"{flag_field}__isnull": True},
            **extra_filter,
        ).order_by(due_field)[:SLA_SCAN_BATCH]
        for ticket in due_tickets:
            with transaction.atomic():
                # Guard against two scanners racing: only the one that flips the flag announces it.
                flipped = Ticket.objects.filter(pk=ticket.pk, **{f"{flag_field}__isnull": True}).update(
                    **{flag_field: now}
                )
                if not flipped:
                    continue
                TicketActivity.objects.create(
                    ticket=ticket,
                    event_type=ActivityEventType.SLA_BREACHED.value,
                    actor=None,
                    actor_name="System",
                    payload={
                        "sla": kind,
                        "due_at": getattr(ticket, due_field).isoformat(),
                        "priority": ticket.priority.name,
                    },
                )
                queue_ticket_notifications(ticket, "sla_breached", actor=None, extra={"sla_kind": kind})
                breached += 1
    return breached
