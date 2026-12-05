"""Pure bench booking rules; commands gather facts under locks and call these checks."""

from datetime import datetime, timedelta

from django.core.exceptions import ValidationError

from core.labs.features.bench_bookings.contracts import AgentBookingRefusal, scheduled_start_is_due
from core.labs.features.bench_bookings.exceptions import AgentExtensionNotAllowed, BenchBookingConflict
from core.labs.models import BookingApprovalStatus, BookingStatus

START_GRACE = timedelta(minutes=10)
ACTIVATION_WINDOW = START_GRACE
MIN_BOOKING_DURATION = timedelta(minutes=10)
LONG_BOOKING_APPROVAL_THRESHOLD = timedelta(hours=4)
# Owner decision O28: each agent extension adds at least this much; there is no maximum per step.
AGENT_EXTENSION_MIN_STEP = MIN_BOOKING_DURATION


def format_duration(duration: timedelta) -> str:
    """Return the smallest whole-unit representation used in validation messages."""
    total_seconds = int(duration.total_seconds())
    if total_seconds % 3600 == 0:
        quantity = total_seconds // 3600
        unit = "hour"
    else:
        quantity = total_seconds // 60
        unit = "minute"
    return f"{quantity} {unit}{'' if quantity == 1 else 's'}"


def ensure_valid_period(starts_at: datetime, ends_at: datetime) -> None:
    if ends_at <= starts_at:
        raise ValidationError({"ends_at": "A booking must end after it starts."})


def ensure_startable(starts_at: datetime, *, now: datetime) -> None:
    if starts_at < now - START_GRACE:
        raise ValidationError(
            {"starts_at": f"A booking cannot start more than {format_duration(START_GRACE)} in the past."}
        )


def ensure_minimum_duration(starts_at: datetime, ends_at: datetime) -> None:
    if ends_at < starts_at + MIN_BOOKING_DURATION:
        raise ValidationError({"ends_at": f"Minimum booking duration is {format_duration(MIN_BOOKING_DURATION)}."})


def default_approval_status(duration: timedelta) -> str:
    return (
        BookingApprovalStatus.PENDING if duration > LONG_BOOKING_APPROVAL_THRESHOLD else BookingApprovalStatus.APPROVED
    )


def approval_status_for_schedule_change(*, duration: timedelta, current_status: str) -> str:
    """Require fresh approval when an update raises a booking above the approval threshold."""
    if duration > LONG_BOOKING_APPROVAL_THRESHOLD:
        return BookingApprovalStatus.PENDING
    return current_status


def ensure_bench_accepts_bookings(bench, *, parent_blocker: str | None = None) -> None:
    """The bench, and its station and room (``parent_blocker``), must be in service (design rule 3)."""
    if bench.deleted_at is not None:
        raise ValidationError({"bench": "Select an active bench."})
    if bench.lifecycle_status != "in_service":
        raise ValidationError({"bench": "This bench is not in service."})
    if parent_blocker is not None:
        raise ValidationError({"bench": parent_blocker})


def ensure_bench_has_computing(*, has_computing: bool) -> None:
    """A booking is made for the computer people remote into, so the bench needs one mapped."""
    if not has_computing:
        raise ValidationError({"bench": "This bench has no computing resource mapped, so it cannot be booked."})


def ensure_no_downtime(blocker: str | None) -> None:
    """No downtime window of the bench, its station or its room may overlap the booking (design rule 3)."""
    if blocker is not None:
        raise BenchBookingConflict(f"The bench is unavailable for the requested period: {blocker}")


def ensure_project_exists(*, exists: bool) -> None:
    if not exists:
        raise ValidationError({"project": "Select an existing project."})


def ensure_start_mutable(status: str, *, starts_at_changed: bool, bench_changed: bool) -> None:
    if status == BookingStatus.IN_PROGRESS and (starts_at_changed or bench_changed):
        raise BenchBookingConflict("The start time and bench of an in-progress booking cannot be changed.")


def ensure_no_conflicting_bookings(*, has_conflicts: bool) -> None:
    if has_conflicts:
        raise BenchBookingConflict("The bench is not free for the requested period.")


# Reasons an agent login with a booking code is refused, with the text the agent may show the user.
# The first three never reveal anything about the booking: the code is unknown, this computer has no
# bench, or the booking is on another bench. The others describe a booking on this computer's bench.
AGENT_LOGIN_REFUSAL_MESSAGES: dict[str, str] = {
    "not_found": "No booking has this code.",
    "computer_not_placed": "This computer is not placed on a bench, so no booking can be used on it.",
    "wrong_computer": "This booking is for another computer.",
    "pending_approval": "This booking is waiting for approval.",
    "rejected": "This booking was rejected.",
    "cancelled": "This booking was cancelled.",
    "completed": "This booking has already ended.",
    "expired": "This booking expired because nobody checked in within 10 minutes of its start.",
    "not_started": "This booking has not started yet.",
    "check_in_window_closed": "Check-in closed 10 minutes after the booking started.",
    "ended": "This booking has already ended.",
}
AGENT_LOGIN_REFUSAL_REASONS = tuple(AGENT_LOGIN_REFUSAL_MESSAGES)
# Refusals that say nothing about the booking itself, so they carry no booking times.
AGENT_LOGIN_OPAQUE_REFUSALS = frozenset({"not_found", "computer_not_placed", "wrong_computer"})


def agent_login_refusal(
    *,
    status: str,
    approval_status: str,
    starts_at: datetime,
    ends_at: datetime,
    booking_bench_id: int,
    computer_bench_id: int | None,
    now: datetime,
) -> str | None:
    """Why an agent may not log a user in with this booking now, or None when it may.

    A reserved booking is usable from its start until the activation window closes, the moment the
    reconciliation job would expire it. An in-progress booking is usable until it ends. The bench is
    checked first, so a booking on another bench is only ever ``wrong_computer``.
    """
    if computer_bench_id is None:
        return "computer_not_placed"
    if computer_bench_id != booking_bench_id:
        return "wrong_computer"
    if approval_status == BookingApprovalStatus.REJECTED:
        return "rejected"
    if approval_status != BookingApprovalStatus.APPROVED:
        return "pending_approval"
    if status == BookingStatus.CANCELLED:
        return "cancelled"
    if status == BookingStatus.COMPLETED:
        return "completed"
    if status == BookingStatus.EXPIRED:
        return "expired"
    if now < starts_at:
        return "not_started"
    if now >= ends_at:
        return "ended"
    if status == BookingStatus.RESERVED:
        return (
            None if scheduled_start_is_due(starts_at=starts_at, ends_at=ends_at, now=now) else "check_in_window_closed"
        )
    if status == BookingStatus.IN_PROGRESS:
        return None
    return "ended"  # an unknown status is never usable


def is_agent_login_eligible(
    *,
    status: str,
    approval_status: str,
    starts_at: datetime,
    ends_at: datetime,
    booking_bench_id: int,
    computer_bench_id: int | None,
    now: datetime,
) -> bool:
    """Whether an agent may log a user in with this booking on a computer at ``computer_bench_id``."""
    return (
        agent_login_refusal(
            status=status,
            approval_status=approval_status,
            starts_at=starts_at,
            ends_at=ends_at,
            booking_bench_id=booking_bench_id,
            computer_bench_id=computer_bench_id,
            now=now,
        )
        is None
    )


def agent_login_refusal_for(
    *, reason: str, starts_at: datetime | None = None, ends_at: datetime | None = None
) -> AgentBookingRefusal:
    """Build the ``AgentBookingRefusal`` for ``reason``; booking times are dropped for opaque reasons."""
    if reason in AGENT_LOGIN_OPAQUE_REFUSALS:
        starts_at = ends_at = None
    return AgentBookingRefusal(
        reason=reason, message=AGENT_LOGIN_REFUSAL_MESSAGES[reason], starts_at=starts_at, ends_at=ends_at
    )


def ensure_agent_extension(
    *, starts_at: datetime, current_ends_at: datetime, new_ends_at: datetime, now: datetime
) -> None:
    """Agent extension rules E2, E3, E5 and E6 (bench_bookings/docs/agent-extend.md, decision O28).

    The total booking stays within ``LONG_BOOKING_APPROVAL_THRESHOLD`` so it remains approved and
    the user can still check in again (O21); longer bookings are requested in the web app.
    """
    if current_ends_at <= now:
        raise AgentExtensionNotAllowed(reason="already_ended", message="The booking has already ended.")
    if new_ends_at <= current_ends_at:
        raise AgentExtensionNotAllowed(reason="not_later", message="The new end must be after the current end.")
    latest = starts_at + LONG_BOOKING_APPROVAL_THRESHOLD
    earliest = current_ends_at + AGENT_EXTENSION_MIN_STEP
    if new_ends_at > latest or earliest > latest:
        raise AgentExtensionNotAllowed(
            reason="needs_approval",
            limit=latest,
            message=f"Bookings longer than {format_duration(LONG_BOOKING_APPROVAL_THRESHOLD)} need approval in the web app.",
        )
    if new_ends_at < earliest:
        raise AgentExtensionNotAllowed(
            reason="too_short",
            limit=earliest,
            message=f"Extend by at least {format_duration(AGENT_EXTENSION_MIN_STEP)}.",
        )
