"""Celery tasks for Service Desk outbox processing, auto-closing, and security scans."""

import logging
import re
from datetime import datetime, timedelta

from django.conf import settings
from django.core.mail import EmailMultiAlternatives
from django.db import transaction
from django.db.models import Q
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
    SlaAlertStage,
    SlaClock,
    SystemState,
)
from core.service_desk.features.tickets.application.attachment_scanner import get_scanner
from core.service_desk.features.tickets.application.business_time import configured_calendar
from core.service_desk.features.tickets.application.notifications import queue_ticket_notifications
from core.service_desk.features.tickets.application.power_automate import absolute_link
from core.service_desk.features.tickets.application.sla import ticket_calendar, used_percent
from core.service_desk.models.activity import TicketActivity
from core.service_desk.models.attachment import TicketAttachment
from core.service_desk.models.outbox import NotificationOutbox
from core.service_desk.models.presence import TicketPresence
from core.service_desk.models.settings import ServiceDeskSettings
from core.service_desk.models.sla_alert import TicketSlaAlert
from core.service_desk.models.status import TicketStatus
from core.service_desk.models.ticket import Ticket
from core.websocket.models import Notification
from core.websocket.publish_service import publish_user_notification

IN_APP_LIFETIME = timedelta(days=14)

logger = logging.getLogger(__name__)


OUTBOX_LEASE_SECONDS = 300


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


def _post_to_teams(payload: dict) -> None:
    url = getattr(settings, "SERVICE_DESK_TEAMS_WORKFLOW_URL", "") or ""
    if not url:
        raise _DispatchError("teams_not_configured", permanent=True)
    body = payload.get("body")
    if not isinstance(body, dict):
        raise _DispatchError("teams_payload_missing", permanent=True)
    result = post_teams_json(url, body)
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
                    deep_link = absolute_link(payload.get("deep_link", ""))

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


#: Closed per run; the hourly schedule works off a larger backlog.
AUTO_CLOSE_BATCH = 200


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
        Ticket.objects.select_related("status", "category", "priority", "requester", "assignee", "team")
        .filter(
            status__system_state=SystemState.DONE.value,
            resolved_at__lte=cutoff,
            closed_at__isnull=True,
        )
        .exclude(status=closed_status)
        .order_by("resolved_at", "pk")[:AUTO_CLOSE_BATCH]
    )

    closed_count = 0
    for ticket in eligible_tickets:
        with transaction.atomic():
            old_status_name = ticket.status.name
            now = timezone.now()
            # Race guard: a ticket somebody reopened or changed since the read keeps its new state.
            closed = Ticket.objects.filter(pk=ticket.pk, version=ticket.version).update(
                status=closed_status, closed_at=now, sla_paused_at=None, version=ticket.version + 1, updated_at=now
            )
            if not closed:
                continue
            ticket.refresh_from_db()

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
        ).order_by(due_field, "pk")[:SLA_SCAN_BATCH]
        for ticket in due_tickets:
            with transaction.atomic():
                # Guard against two scanners racing: only the one that flips the flag announces it.
                # The other conditions skip a ticket answered, paused or resolved since the scan.
                flipped = Ticket.objects.filter(
                    pk=ticket.pk,
                    version=ticket.version,
                    sla_paused_at__isnull=True,
                    **{f"{flag_field}__isnull": True},
                    **extra_filter,
                ).update(**{flag_field: now})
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


def _send_warning(ticket: Ticket, clock: str, stage: SlaAlertStage, *, cycle: datetime, due: datetime) -> bool:
    """Send one early warning. Race guard: ``sla_alert_once_per_cycle``; only the inserter announces it."""
    with transaction.atomic():
        # The ticket may have been answered, paused or resolved since the scan; the next run looks at it again.
        if not (
            Ticket.objects.select_for_update()
            .filter(
                pk=ticket.pk,
                version=ticket.version,
                sla_paused_at__isnull=True,
                first_response_at=ticket.first_response_at,
            )
            .exists()
        ):
            return False
        _, created = TicketSlaAlert.objects.get_or_create(
            ticket=ticket, clock=clock, stage=stage.value, cycle_started_at=cycle
        )
        if not created:
            return False
        TicketActivity.objects.create(
            ticket=ticket,
            event_type=ActivityEventType.SLA_WARNING.value,
            actor=None,
            actor_name="System",
            payload={"sla": clock, "stage": stage.value, "due_at": due.isoformat()},
        )
        queue_ticket_notifications(
            ticket,
            "sla_warning",
            actor=None,
            extra={
                "sla_kind": clock,
                "due_at": due.isoformat(),
                "is_escalation": stage is SlaAlertStage.ESCALATION,
            },
        )
    return True


@celery_app.task(name="service_desk.send_sla_warnings")
def send_sla_warnings() -> int:
    """Warn the assignee, then the team lead, before a running clock breaches."""
    app_settings = ServiceDeskSettings.get_solo()
    if not app_settings.sla_enabled:
        return 0
    working_hours = configured_calendar(app_settings)
    stages = (
        (SlaAlertStage.WARNING, app_settings.sla_at_risk_percent),
        (SlaAlertStage.ESCALATION, app_settings.sla_escalation_percent),
    )
    now = timezone.now()
    running = (
        Ticket.objects.select_related("status", "team", "team__lead", "assignee", "requester", "priority", "category")
        .prefetch_related("sla_alerts")
        .exclude(status__system_state=SystemState.DONE.value)
        .exclude(ticket_type__in=NON_SLA_TICKET_TYPES)
        .filter(sla_paused_at__isnull=True)
        .filter(Q(resolution_due_at__gt=now) | Q(response_due_at__gt=now, first_response_at__isnull=True))
        .order_by("pk")
    )
    sent = 0
    for ticket in running.iterator(chunk_size=SLA_SCAN_BATCH):
        known = {(alert.clock, alert.stage, alert.cycle_started_at) for alert in ticket.sla_alerts.all()}
        clocks = [(SlaClock.RESOLUTION.value, ticket.resolution_due_at, ticket.resolution_clock_base_at)]
        if ticket.first_response_at is None:
            clocks.append((SlaClock.RESPONSE.value, ticket.response_due_at, ticket.response_clock_base_at))
        for clock, due, base in clocks:
            if due is None or due <= now:
                continue  # no target, or breached: flag_sla_breaches announces that
            cycle = base or ticket.created_at
            used = used_percent(
                base=cycle,
                due=due,
                paused_seconds=ticket.sla_paused_seconds,
                now=now,
                calendar=ticket_calendar(ticket, working_hours),
            )
            for stage, percent in stages:
                if stage is SlaAlertStage.ESCALATION and not (
                    ticket.team and ticket.team.lead and ticket.team.lead.is_active
                ):
                    continue  # nobody to tell yet; a lead named later is still alerted
                if used >= percent and (clock, stage.value, cycle) not in known:
                    sent += _send_warning(ticket, clock, stage, cycle=cycle, due=due)
    return sent


@celery_app.task(name="service_desk.purge_ticket_presence")
def purge_ticket_presence() -> int:
    """Remove heartbeats of agents who left long ago; they are ignored after a minute anyway."""
    deleted, _ = TicketPresence.objects.filter(seen_at__lt=timezone.now() - timedelta(days=1)).delete()
    return deleted
