"""Sanitized transport outcomes. Never log exception text, URLs, recipients or bodies."""

import logging
from datetime import datetime
from uuid import UUID

from django.conf import settings
from django.template.loader import render_to_string
from django.utils import timezone

from core.common.notifications import DeliveryOutcome, NotificationChannel
from core.infrastructure.email.service import send_email
from core.infrastructure.teams.cards import adaptive_card
from core.infrastructure.teams.service import TeamsPostCode, TeamsProxyPolicy, post_teams_json
from core.users.public import VerifiedTeamsRecipient

from ..contracts import BookingNotificationSnapshot
from .calendar import booking_invite
from .teams_flow import BOOKING_EVENT_TYPES, BookingLabels, app_link, envelope, utc_iso

__all__ = [
    "DeliveryOutcome",
    "deliver",
    "email_subject",
    "notification_email_context",
    "notification_message",
    "notification_text",
    "booking_flow_body",
]


class WorkflowLogFilter(logging.Filter):
    """Permanent, stateless suppression: never format or inspect a potentially secret URL."""

    def filter(self, record: logging.LogRecord) -> bool:
        # Connectionpool DEBUG includes request targets; suppress all its messages.
        return False


_WORKFLOW_LOG_FILTER = WorkflowLogFilter()


def protect_workflow_logs() -> None:
    for name in ("urllib3.connectionpool", "requests.packages.urllib3.connectionpool"):
        logger = logging.getLogger(name)
        if _WORKFLOW_LOG_FILTER not in logger.filters:
            logger.addFilter(_WORKFLOW_LOG_FILTER)


EMAIL_TEMPLATE = "emails/booking_notification.html"

STATUS_LABELS = {
    "reserved": "Reserved",
    "in_progress": "In progress",
    "completed": "Completed",
    "cancelled": "Cancelled",
    "expired": "Expired",
}
APPROVAL_LABELS = {"pending": "Pending approval", "approved": "Approved", "rejected": "Not approved"}
REMINDER_NOTE = "This is a reminder only. It does not change your booking or the equipment status."

# Email accent per tone: (accent colour, badge background, badge border).
EMAIL_THEMES = {
    "success": ("#15803d", "#f0fdf4", "#bbf7d0"),
    "warning": ("#b45309", "#fffbeb", "#fde68a"),
    "danger": ("#b91c1c", "#fef2f2", "#fecaca"),
    "neutral": ("#475569", "#f8fafc", "#e2e8f0"),
    "info": ("#6d3fd6", "#f5f1ff", "#ddd3fb"),  # Lab Mango brand purple
}


def _label(value: str, labels: dict[str, str]) -> str:
    return labels.get(value) or value.replace("_", " ").capitalize()


def _local(value: str) -> datetime:
    return timezone.localtime(datetime.fromisoformat(value))


def _when(starts: datetime, ends: datetime) -> str:
    """'Tue 20 Oct 2026, 17:30 – 20:00', with the end date only when the booking crosses midnight."""
    start = f"{starts:%a %d %b %Y}, {starts:%H:%M}"
    if ends.date() == starts.date():
        return f"{start} – {ends:%H:%M}"
    return f"{start} – {ends:%a %d %b %Y}, {ends:%H:%M}"


def _headline(*, kind: str, snapshot: BookingNotificationSnapshot) -> tuple[str, str, str]:
    """(title, summary, tone) written for the booking owner. Tone picks the email accent colour."""
    bench = snapshot.bench_name
    for_bench = f" for {bench}" if bench else ""
    if kind == "start":
        title = f"Your booking on {bench} starts now" if bench else "Your booking starts now"
        summary = "Your scheduled booking time has arrived. Sign in on the bench computer with your booking code."
        return title, summary, "info"
    if kind == "inactive":
        device = snapshot.equipment_name or bench or "your equipment"
        summary = (
            f"No activity has been reported on {device} for more than 60 minutes. If you have finished, "
            "please end your booking so the bench is available to others."
        )
        return f"No activity on {device} for over an hour", summary, "warning"
    if snapshot.approval_status == "rejected":
        summary = f"Your booking request{for_bench} was not approved. Please contact lab management if you have any questions."
        return "Booking request not approved", summary, "danger"
    if snapshot.status == "cancelled":
        return "Booking cancelled", f"Your booking{for_bench} has been cancelled.", "danger"
    if snapshot.status == "expired":
        return "Booking expired", f"Your booking{for_bench} has expired.", "neutral"
    if snapshot.status == "completed":
        return "Booking completed", f"Your booking{for_bench} has been completed.", "neutral"
    if snapshot.approval_status == "pending":
        verb = "has been received" if kind == "created" else "has been updated"
        summary = (
            f"Your booking request{for_bench} {verb} and is awaiting approval from lab management. "
            "You will be notified when its status changes."
        )
        return "Booking request awaiting approval", summary, "warning"
    if kind == "created":
        return "Booking confirmed", f"Your booking{for_bench} is confirmed.", "success"
    return "Booking updated", f"Your booking{for_bench} has changed. Please review the latest details below.", "info"


def notification_message(*, kind: str, snapshot: BookingNotificationSnapshot) -> dict:
    """Channel-neutral wording shared by the Teams text and the email.

    Built only from the allowlisted snapshot: friendly names, local times, readable statuses.
    Internal numeric IDs and free text never appear.
    """
    title, summary, tone = _headline(kind=kind, snapshot=snapshot)
    starts, ends = _local(snapshot.starts_at), _local(snapshot.ends_at)
    details = [("Booking code", snapshot.booking_code)]
    if snapshot.bench_name:
        details.append(("Bench", snapshot.bench_name))
    if snapshot.equipment_name:
        details.append(("Equipment", snapshot.equipment_name))
    details.append(("When", _when(starts, ends)))
    details.append(("Time zone", settings.TIME_ZONE))
    details.append(
        ("Status", f"{_label(snapshot.status, STATUS_LABELS)} · {_label(snapshot.approval_status, APPROVAL_LABELS)}")
    )
    if kind == "inactive" and snapshot.inactive_at:
        inactive = _local(snapshot.inactive_at)
        same_day = inactive.date() == starts.date()
        details.append(
            ("Last activity", f"{inactive:%H:%M}" if same_day else f"{inactive:%a %d %b %Y}, {inactive:%H:%M}")
        )
    return {
        "title": title,
        "summary": summary,
        "tone": tone,
        "details": details,
        "note": REMINDER_NOTE if kind in {"start", "inactive"} else "",
        "booking_code": snapshot.booking_code,
    }


def notification_text(*, kind: str, snapshot: BookingNotificationSnapshot) -> str:
    return render_to_string(
        "labs/bench_bookings/notification.txt", notification_message(kind=kind, snapshot=snapshot)
    ).strip()


def email_subject(*, kind: str, snapshot: BookingNotificationSnapshot) -> str:
    title, _, _ = _headline(kind=kind, snapshot=snapshot)
    # Names come from reference data; a stray newline would make Django reject the header.
    return " ".join(f"{title} · {snapshot.booking_code} · Lab Mango".split())


def booking_flow_body(
    *,
    kind: str,
    snapshot: BookingNotificationSnapshot,
    event_id: UUID,
    teams_recipient: VerifiedTeamsRecipient,
    labels: BookingLabels | None = None,
) -> dict:
    """Structured body for the Power Automate flow (``teams_flow`` module docstring has the contract)."""
    message = notification_message(kind=kind, snapshot=snapshot)
    labels = labels or BookingLabels()
    body = envelope(
        event_id=event_id,
        event_type=BOOKING_EVENT_TYPES[kind],
        teams_recipient=teams_recipient,
        title=message["title"],
        summary=message["summary"],
        tone=message["tone"],
        text=notification_text(kind=kind, snapshot=snapshot),
    )
    body["note"] = message["note"]
    body["booking"] = {
        "code": snapshot.booking_code,
        "url": app_link("/my-bookings"),
        "status": {"value": snapshot.status, "label": _label(snapshot.status, STATUS_LABELS)},
        "approval_status": {
            "value": snapshot.approval_status,
            "label": _label(snapshot.approval_status, APPROVAL_LABELS),
        },
        "starts_at": utc_iso(snapshot.starts_at),
        "ends_at": utc_iso(snapshot.ends_at),
        "bench": snapshot.bench_name or None,
        "equipment": snapshot.equipment_name or None,
        "lab": labels.lab or None,
        "project": labels.project or None,
    }
    body["details"] = {"last_activity_at": utc_iso(snapshot.inactive_at)} if kind == "inactive" else {}
    facts = list(message["details"])
    place = max((i + 1 for i, (name, _) in enumerate(facts) if name in {"Bench", "Equipment"}), default=1)
    facts[place:place] = [("Lab", labels.lab), ("Project", labels.project)]
    body["card"] = adaptive_card(
        title=message["title"],
        summary=message["summary"],
        tone=message["tone"],
        facts=facts,
        note=message["note"],
        actions=[("View booking", body["booking"]["url"])],
    )
    return body


def notification_email_context(*, kind: str, snapshot: BookingNotificationSnapshot, event_id: UUID) -> dict:
    """Build an allowlisted, factual context for the booking notification email."""
    message = notification_message(kind=kind, snapshot=snapshot)
    accent, badge_bg, badge_border = EMAIL_THEMES[message["tone"]]
    return message | {
        "badge": "Reminder" if kind in {"start", "inactive"} else "Booking update",
        "accent": accent,
        "badge_bg": badge_bg,
        "badge_border": badge_border,
        "event_id": str(event_id),
    }


def _teams_delivery_outcome(result) -> DeliveryOutcome:
    if result.sent:
        return DeliveryOutcome("sent", "accepted")
    if result.retryable:
        code = "network_transient" if result.code is TeamsPostCode.RETRYABLE_TRANSPORT else "http_transient"
        return DeliveryOutcome("retry", code)
    code = "transport_configuration" if result.code is TeamsPostCode.REQUEST_FAILED else "http_permanent"
    return DeliveryOutcome("failed", code)


def deliver(
    *,
    channel: str,
    recipient: str,
    event_id: UUID,
    kind: str,
    snapshot: BookingNotificationSnapshot,
    teams_recipient: VerifiedTeamsRecipient | None = None,
    labels: BookingLabels | None = None,
) -> DeliveryOutcome:
    if channel == NotificationChannel.TEAMS.value:
        if teams_recipient is None:
            return DeliveryOutcome("skipped", "teams_identity_unavailable")
        protect_workflow_logs()
        # URL validation, recipient verification, and retries remain booking-owned.
        result = post_teams_json(
            settings.BOOKING_NOTIFICATIONS_TEAMS_WORKFLOW_URL,
            booking_flow_body(
                kind=kind,
                snapshot=snapshot,
                event_id=event_id,
                teams_recipient=teams_recipient,
                labels=labels,
            ),
            timeout=(3.0, 5.0),
            proxy_policy=TeamsProxyPolicy.DISABLED,
        )
        return _teams_delivery_outcome(result)
    invite = booking_invite(kind=kind, snapshot=snapshot, recipient=recipient)
    sent = send_email(
        subject=email_subject(kind=kind, snapshot=snapshot),
        context=notification_email_context(kind=kind, snapshot=snapshot, event_id=event_id),
        template=EMAIL_TEMPLATE,
        receivers=[recipient],
        log_failure_details=False,
        # P2.2: created and changed bookings carry a calendar invite with a stable UID per booking.
        attachments=[("booking.ics", invite, "text/calendar")] if invite else (),
    )
    return DeliveryOutcome("sent", "accepted") if sent else DeliveryOutcome("retry", "email_not_sent")


def booking_web_message(*, kind: str, snapshot: BookingNotificationSnapshot) -> tuple[str, str, str]:
    """(title, details, action_path) for the bell, toast and desktop notification of a reminder."""
    from .slot_watch_transport import describe_window

    now = timezone.now()
    bench = snapshot.bench_name or "your bench"
    starts = timezone.localtime(datetime.fromisoformat(snapshot.starts_at))
    ends = timezone.localtime(datetime.fromisoformat(snapshot.ends_at))
    if kind == "start":
        title = f"Your booking on {bench} starts now"
        details = (
            f"{describe_window(starts, ends, now)} · Booking {snapshot.booking_code}. "
            "Sign in on the bench computer with your booking code."
        )
    else:
        device = snapshot.equipment_name or bench
        title = f"No activity on {device} for over an hour"
        details = (
            f"{bench} is booked for you until {ends:%H:%M}. "
            "If you've finished, end the booking to free the bench for others."
        )
    return title[:255], details[:255], "/my-bookings"
