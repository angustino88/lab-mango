"""Notification utilities for storage quota alerts and calendar reminders."""

from __future__ import annotations

import logging
import smtplib
import uuid
from collections import defaultdict
from datetime import timedelta
from typing import Any

from django.conf import settings
from django.core.mail import EmailMessage
from django.template.loader import render_to_string
from django.utils import timezone

from core.infrastructure.email.service import send_email
from core.users.public import resolve_user_id_for_login_name
from core.websocket.contracts import TeamsChannel
from core.websocket.public import queue_teams_message, teams_enabled

logger = logging.getLogger(__name__)

_ALERT_DESCRIPTION = (
    "Your storage usage has exceeded the assigned quota. Please clean up your "
    "storage allocation to prevent service disruption."
)
_MAX_LINE_OCTETS = 75


def _fold_ical_line(line: str) -> str:
    encoded = line.encode("utf-8")
    if len(encoded) <= _MAX_LINE_OCTETS:
        return line
    chunks, start = [], 0
    while start < len(encoded):
        limit = _MAX_LINE_OCTETS if start == 0 else _MAX_LINE_OCTETS - 1
        chunks.append(encoded[start : start + limit].decode("utf-8", errors="ignore"))
        start += limit
    return "\r\n ".join(chunks)


def generate_storage_quota_ical(username: str, email_domain: str) -> bytes:
    """Generate an iCalendar reminder event for storage quota remediation."""
    now = timezone.now()
    now_str = now.strftime("%Y%m%dT%H%M%SZ")
    deadline_str = (now + timedelta(days=7)).strftime("%Y%m%dT%H%M%SZ")

    lines = [
        "BEGIN:VCALENDAR",
        "VERSION:2.0",
        "PRODID:-//Lab Mango//Storage Quota Remediation//EN",
        "METHOD:REQUEST",
        "BEGIN:VEVENT",
        f"DTSTART:{now_str}",
        f"DTEND:{deadline_str}",
        f"DTSTAMP:{now_str}",
        f"CREATED:{now_str}",
        f"UID:{uuid.uuid4()}@labmango",
        "SUMMARY:Storage Cleanup Required",
        f"DESCRIPTION:{_ALERT_DESCRIPTION}",
        f"ORGANIZER:mailto:{settings.DEFAULT_FROM_EMAIL}",
        f"ATTENDEE:mailto:{username}@{email_domain}",
        "STATUS:CONFIRMED",
        "SEQUENCE:0",
        "END:VEVENT",
        "END:VCALENDAR",
    ]
    return "\r\n".join(_fold_ical_line(ln) for ln in lines).encode("utf-8")


def _quota_email_row(measurement) -> dict[str, object]:
    used = getattr(measurement, "used_gibibytes", 0)
    quota = getattr(measurement, "quota_gibibytes", 0)
    return {
        "computer_identifier": getattr(measurement, "computer_identifier", "") or "N/A",
        "account_identifier": getattr(measurement, "account_identifier", ""),
        "account_display_name": getattr(measurement, "account_display_name", ""),
        "used_gibibytes": used,
        "quota_gibibytes": quota,
        "exceeded_gibibytes": max(used - quota, 0),
    }


def send_storage_quota_user_email(username: str, quotas: list, email_domain: str) -> bool:
    """Dispatch storage quota warning email with attached iCalendar reminder."""
    try:
        html_content = render_to_string(
            "emails/user_exceed_quota.html",
            {"user": username, "quotas": [_quota_email_row(item) for item in quotas]},
        )
        email = EmailMessage(
            subject="Action needed: storage quota exceeded · Lab Mango",
            body=html_content,
            from_email=settings.DEFAULT_FROM_EMAIL,
            to=[f"{username}@{email_domain}"],
        )
        email.content_subtype = "html"
        email.attach("reminder.ics", generate_storage_quota_ical(username, email_domain), "text/calendar")
        return bool(email.send(fail_silently=False))
    except (smtplib.SMTPException, ConnectionError, OSError) as exc:
        logger.error("Failed to send quota email to %s: %s", username, exc)
        return False


def send_storage_quota_management_email(exceeded_quotas: list, receivers: list[str]) -> bool:
    """Dispatch summary report of all quota violations to administrators."""
    if not receivers:
        return True

    grouped: dict[str, list[dict[str, object]]] = defaultdict(list)
    for measurement in exceeded_quotas:
        row = _quota_email_row(measurement)
        grouped[str(row["computer_identifier"])].append(row)

    return send_email(
        subject="Storage quota report · Lab Mango",
        context={"quotas": grouped.items()},
        template="emails/manage_exceed_quota.html",
        receivers=receivers,
    )


def _number(value: Any) -> float:
    return float(value or 0)


def _gib(value: Any) -> str:
    return f"{_number(value):,.1f} GiB"


def queue_storage_quota_teams(user_map: dict[str, list], exceeded: list) -> int:
    """Teams cards for today's quota report: one per user with a Lab Mango account, one for lab management.

    Idempotent per local day, so a rerun of the daily task queues nothing new. Returns cards queued.
    """
    if not teams_enabled() or not exceeded:
        return 0
    day = timezone.localdate().isoformat()
    queued = 0
    by_user: dict[int, tuple[str, list]] = {}
    for username, quotas in user_map.items():
        user_id = resolve_user_id_for_login_name(login_name=username)
        if user_id is None:
            continue
        name, merged = by_user.setdefault(user_id, (username, []))
        merged.extend(quotas)
    for user_id, (username, quotas) in by_user.items():
        rows = [_quota_email_row(item) for item in quotas]
        queued += queue_teams_message(
            event_type="storage_quota.exceeded",
            title="Storage quota exceeded",
            summary="Please clean up your storage to prevent service disruption.",
            tone="warning",
            facts=[
                (
                    str(row["computer_identifier"]),
                    f"{_gib(row['used_gibibytes'])} of {_gib(row['quota_gibibytes'])} "
                    f"(over by {_gib(row['exceeded_gibibytes'])})",
                )
                for row in rows[:10]
            ],
            data={"account": username, "quotas": [_quota_data(row) for row in rows]},
            recipient_ids=[user_id],
            event_key=f"{user_id}:{day}",
        )
    rows = [_quota_email_row(item) for item in exceeded]
    computers = sorted({str(row["computer_identifier"]) for row in rows})
    queued += queue_teams_message(
        event_type="storage_quota.report",
        title=f"Storage quota report: {len(rows)} account(s) over quota",
        summary=f"On {len(computers)} computer(s). Each user was also notified.",
        tone="warning",
        facts=[
            (
                f"{row['account_display_name'] or row['account_identifier']} @ {row['computer_identifier']}",
                f"{_gib(row['used_gibibytes'])} of {_gib(row['quota_gibibytes'])}",
            )
            for row in rows[:15]
        ],
        note=f"{len(rows) - 15} more in the email report." if len(rows) > 15 else "",
        data={"quotas": [_quota_data(row) for row in rows]},
        channel=TeamsChannel.LAB_MANAGEMENT,
        event_key=day,
    )
    return queued


def _quota_data(row: dict[str, object]) -> dict[str, object]:
    return {
        "computer": row["computer_identifier"],
        "account": row["account_identifier"],
        "account_name": row["account_display_name"],
        "used_gib": _number(row["used_gibibytes"]),
        "quota_gib": _number(row["quota_gibibytes"]),
        "exceeded_gib": _number(row["exceeded_gibibytes"]),
    }


__all__ = [
    "generate_storage_quota_ical",
    "queue_storage_quota_teams",
    "send_storage_quota_management_email",
    "send_storage_quota_user_email",
]
