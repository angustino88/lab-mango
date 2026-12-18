"""Bench bookings as iCalendar events (P2.2): the personal feed and the invite attached to booking e-mails.

Both use the same UID per booking, so a calendar that has the feed and the invite keeps one entry. The UID is
derived from the booking code by a one-way hash: the code is an agent login credential and never appears in
the feed. Times are UTC; clients show them in the user's own time zone.
"""

import hashlib
import time
from collections.abc import Iterable
from datetime import datetime

from django.conf import settings

from core.infrastructure.calendar.ics import IcsEvent, render_calendar
from core.labs.models import BookingApprovalStatus, BookingStatus

from ..contracts import BookingNotificationSnapshot

PRODUCT = "Bench Bookings"
INVITE_KINDS = frozenset({"created", "updated"})
_GONE_STATUSES = frozenset({BookingStatus.CANCELLED, BookingStatus.EXPIRED})


def booking_uid(booking_code: str) -> str:
    digest = hashlib.sha256(f"labmango-bench-booking:{booking_code}".encode()).hexdigest()[:32]
    return f"bench-booking-{digest}@labmango"


def _summary(bench_name: str, approval_status: str) -> str:
    summary = f"Lab booking: {bench_name}"
    if approval_status == BookingApprovalStatus.PENDING:
        summary += " (awaiting approval)"
    return summary


def _status(status: str, approval_status: str) -> str:
    if status in _GONE_STATUSES or approval_status == BookingApprovalStatus.REJECTED:
        return "CANCELLED"
    return "TENTATIVE" if approval_status == BookingApprovalStatus.PENDING else "CONFIRMED"


def _description(status: str, approval_status: str) -> str:
    return (
        f"Status: {BookingStatus(status).label}. Approval: {BookingApprovalStatus(approval_status).label}. "
        "Manage it in Lab Mango under My Bookings."
    )


def booking_invite(*, kind: str, snapshot: BookingNotificationSnapshot, recipient: str) -> bytes | None:
    """The ``.ics`` invite for a created or changed booking (``METHOD:CANCEL`` once it is gone); else None."""
    if kind not in INVITE_KINDS:
        return None
    status = _status(snapshot.status, snapshot.approval_status)
    bench = snapshot.bench_name or "your bench"
    event = IcsEvent(
        uid=booking_uid(snapshot.booking_code),
        starts_at=datetime.fromisoformat(snapshot.starts_at),
        ends_at=datetime.fromisoformat(snapshot.ends_at),
        summary=_summary(bench, snapshot.approval_status),
        description=_description(snapshot.status, snapshot.approval_status),
        location=bench,
        status=status,
        # Calendars apply an update only when SEQUENCE grows; send time is monotonic enough for one booking.
        sequence=int(time.time()),
        organizer_email=settings.DEFAULT_FROM_EMAIL,
        attendee_email=recipient,
    )
    return render_calendar([event], product=PRODUCT, method="CANCEL" if status == "CANCELLED" else "REQUEST")


def booking_feed(bookings: Iterable, *, name: str = "Lab Mango bookings") -> bytes:
    """A subscription feed. ``bookings`` need ``bench`` loaded; gone ones are left out by the selector."""
    events = [
        IcsEvent(
            uid=booking_uid(booking.booking_code),
            starts_at=booking.starts_at,
            ends_at=booking.ends_at,
            summary=_summary(booking.bench.name or booking.bench.sku, booking.approval_status),
            description=_description(booking.status, booking.approval_status),
            location=booking.bench.name or booking.bench.sku,
            status=_status(booking.status, booking.approval_status),
            sequence=int(booking.modified.timestamp()),
        )
        for booking in bookings
    ]
    return render_calendar(events, product=PRODUCT, name=name)
