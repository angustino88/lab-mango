"""Key booking and custody limits and the pure decisions built on them.

Limits come from settings (``KEY_BOOKING_*``) with the defaults below, so a lab can tune them without code.
Policies run no query: commands gather the facts and pass them in.
"""

from datetime import datetime, timedelta
from typing import Any

from django.conf import settings

from core.labs.features.keys.contracts import KeyBookingPolicy
from core.users.public import LabsPermission, has_permission

DEFAULTS = {
    "KEY_BOOKING_MIN_DURATION_MINUTES": 15,
    "KEY_BOOKING_MAX_DURATION_MINUTES": 3 * 24 * 60,
    "KEY_BOOKING_MAX_HORIZON_DAYS": 30,
    "KEY_BOOKING_MAX_ACTIVE": 5,
    "KEY_WALK_IN_MAX_MINUTES": 24 * 60,
    "KEY_EARLY_PICKUP_MINUTES": 15,
    "KEY_OVERDUE_HOLD_MINUTES": 60,
}
START_GRACE = timedelta(minutes=1)
"""A reservation may start this far in the past, so "now" from a slow client is still accepted."""


def _limit(name: str) -> int:
    return int(getattr(settings, name, DEFAULTS[name]))


def can_manage_keys(actor: Any) -> bool:
    """Lab operators manage lockers, keys, custody and everyone's reservations."""
    return has_permission(actor, LabsPermission.LAB_OPERATIONS_MANAGE)


def booking_policy(actor: Any) -> KeyBookingPolicy:
    return KeyBookingPolicy(
        min_duration_minutes=_limit("KEY_BOOKING_MIN_DURATION_MINUTES"),
        max_duration_minutes=_limit("KEY_BOOKING_MAX_DURATION_MINUTES"),
        max_horizon_days=_limit("KEY_BOOKING_MAX_HORIZON_DAYS"),
        max_active_bookings=_limit("KEY_BOOKING_MAX_ACTIVE"),
        max_walk_in_minutes=_limit("KEY_WALK_IN_MAX_MINUTES"),
        early_pickup_minutes=_limit("KEY_EARLY_PICKUP_MINUTES"),
        overdue_hold_minutes=_limit("KEY_OVERDUE_HOLD_MINUTES"),
        can_manage=can_manage_keys(actor),
    )


def booking_violation(
    policy: KeyBookingPolicy,
    *,
    now: datetime,
    starts_at: datetime,
    ends_at: datetime,
    key_enabled: bool,
    active_count: int,
    loan_blocks_until: datetime | None,
) -> tuple[str, str] | None:
    """The first rule ``[starts_at, ends_at)`` breaks, as ``(reason, message)``; ``None`` when it may be booked.

    ``loan_blocks_until`` is when an open loan stops blocking the key: its due time, or now when overdue.
    """
    duration = ends_at - starts_at
    if not key_enabled:
        return "key_disabled", "This key is disabled and cannot be reserved."
    if starts_at < now - START_GRACE:
        return "starts_in_past", "Choose a start time that is not in the past."
    if duration < timedelta(minutes=policy.min_duration_minutes):
        return "too_short", f"Reservations last at least {policy.min_duration_minutes} minutes."
    if duration > timedelta(minutes=policy.max_duration_minutes):
        return "too_long", f"Reservations last at most {_hours(policy.max_duration_minutes)}."
    if ends_at > now + timedelta(days=policy.max_horizon_days):
        return "beyond_horizon", f"Reservations can end at most {policy.max_horizon_days} days ahead."
    if active_count >= policy.max_active_bookings:
        return "too_many_active", f"You already have {policy.max_active_bookings} upcoming key reservations."
    if loan_blocks_until is not None and starts_at < loan_blocks_until:
        return "key_checked_out", "The key is checked out until after this start time."
    return None


def loan_blocks_until(policy: KeyBookingPolicy, *, now: datetime, due_at: datetime) -> datetime:
    """Until when an open loan blocks new reservations: its due time, or, once overdue, a hold from now so
    nobody is promised a key that has not come back."""
    return due_at if due_at > now else now + timedelta(minutes=policy.overdue_hold_minutes)


def walk_in_violation(
    policy: KeyBookingPolicy, *, now: datetime, due_at: datetime, key_enabled: bool, overlaps_booking: bool
) -> tuple[str, str] | None:
    if not key_enabled:
        return "key_disabled", "This key is disabled."
    if due_at <= now:
        return "due_in_past", "Choose a return time in the future."
    if due_at - now > timedelta(minutes=policy.max_walk_in_minutes):
        return "too_long", f"A walk-in checkout lasts at most {_hours(policy.max_walk_in_minutes)}."
    if overlaps_booking:
        return "overlaps_booking", "The key is reserved before this return time. Choose an earlier return."
    return None


def _hours(minutes: int) -> str:
    return f"{minutes // 60} hours" if minutes % 60 == 0 else f"{minutes} minutes"
