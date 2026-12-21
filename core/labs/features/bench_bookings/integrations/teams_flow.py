"""Structured JSON sent to the booking Power Automate flow (``BOOKING_NOTIFICATIONS_TEAMS_WORKFLOW_URL``).

The backend sends data and the flow designs the Teams message. One envelope for booking notifications
and slot watch alerts; contract in ``docs/power-automate.md`` and ``docs/power-automate-payload.schema.json``
next to this feature. ``recipient_tenant_id``, ``recipient_object_id`` and ``text`` are kept at the top level
so a flow built for the earlier text-only body keeps working.

Never sent: internal numeric IDs, the booking reason or any other free text a user typed.
"""

from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any
from uuid import UUID

from django.conf import settings

from core.users.public import VerifiedTeamsRecipient

SCHEMA_VERSION = "1.0"

BOOKING_EVENT_TYPES = {
    "created": "booking.created",
    "updated": "booking.updated",
    "start": "booking.started",
    "inactive": "booking.inactive",
}
SLOT_WATCH_EVENT_TYPES = {
    "slot_ending_soon": "slot_watch.slot_ending_soon",
    "slot_freed": "slot_watch.slot_freed",
    "booking_ending_soon": "slot_watch.booking_ending_soon",
    "booking_released": "slot_watch.booking_released",
}


@dataclass(frozen=True, slots=True)
class BookingLabels:
    """Reference-data names read at send time; ``None`` when the booking has none."""

    lab: str | None = None
    project: str | None = None


def utc_iso(value: str | datetime | None) -> str | None:
    """ISO 8601 in UTC with a ``Z`` suffix, e.g. ``2026-10-20T10:30:00Z``."""
    if value is None or value == "":
        return None
    moment = datetime.fromisoformat(value) if isinstance(value, str) else value
    return moment.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")


def app_link(path: str) -> str | None:
    """Absolute Lab Mango web link, or ``None`` when ``BOOKING_SLOT_WATCH_APP_URL`` is not set."""
    base = getattr(settings, "BOOKING_SLOT_WATCH_APP_URL", "") or ""
    return f"{base}{path}" if base else None


def envelope(
    *,
    event_id: UUID,
    event_type: str,
    teams_recipient: VerifiedTeamsRecipient,
    title: str,
    summary: str,
    tone: str,
    text: str,
) -> dict[str, Any]:
    tenant_id, object_id = str(teams_recipient.tenant_id), str(teams_recipient.object_id)
    return {
        "schema_version": SCHEMA_VERSION,
        "event_id": str(event_id),
        "event_type": event_type,
        "occurred_at": utc_iso(datetime.now(timezone.utc)),
        "recipient": {"tenant_id": tenant_id, "object_id": object_id},
        "title": title,
        "summary": summary,
        "tone": tone,
        "time_zone": settings.TIME_ZONE,
        # Earlier text-only contract, kept for flows that still read it.
        "recipient_tenant_id": tenant_id,
        "recipient_object_id": object_id,
        "text": text,
    }
