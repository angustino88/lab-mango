from datetime import UTC, datetime, timedelta

import pytest

from core.labs.features.keys.application.policies import booking_violation, loan_blocks_until, walk_in_violation
from core.labs.features.keys.contracts import KeyBookingPolicy

NOW = datetime(2026, 1, 1, 12, tzinfo=UTC)
POLICY = KeyBookingPolicy(
    min_duration_minutes=15,
    max_duration_minutes=180,
    max_horizon_days=30,
    max_active_bookings=2,
    max_walk_in_minutes=120,
    early_pickup_minutes=15,
    overdue_hold_minutes=60,
    can_manage=False,
)


def violation(start, end, **kw):
    args = dict(
        now=NOW, starts_at=NOW + start, ends_at=NOW + end, key_enabled=True, active_count=0, loan_blocks_until=None
    )
    args.update(kw)
    result = booking_violation(POLICY, **args)
    return result[0] if result else None


H = timedelta(hours=1)


@pytest.mark.parametrize(
    ("start", "end", "extra", "expected"),
    [
        (H, 2 * H, {}, None),
        (timedelta(seconds=-30), H, {}, None),
        (-H, H, {}, "starts_in_past"),
        (H, H + timedelta(minutes=10), {}, "too_short"),
        (H, 5 * H, {}, "too_long"),
        (timedelta(days=30), timedelta(days=30, hours=1), {}, "beyond_horizon"),
        (H, 2 * H, {"active_count": 2}, "too_many_active"),
        (H, 2 * H, {"key_enabled": False}, "key_disabled"),
        (H, 2 * H, {"loan_blocks_until": NOW + 90 * timedelta(minutes=1)}, "key_checked_out"),
        (2 * H, 3 * H, {"loan_blocks_until": NOW + 2 * H}, None),
    ],
)
def test_booking_violation(start, end, extra, expected):
    assert violation(start, end, **extra) == expected


@pytest.mark.parametrize(
    ("due", "enabled", "overlaps", "expected"),
    [
        (H, True, False, None),
        (-H, True, False, "due_in_past"),
        (3 * H, True, False, "too_long"),
        (H, False, False, "key_disabled"),
        (H, True, True, "overlaps_booking"),
    ],
)
def test_walk_in_violation(due, enabled, overlaps, expected):
    result = walk_in_violation(POLICY, now=NOW, due_at=NOW + due, key_enabled=enabled, overlaps_booking=overlaps)
    assert (result[0] if result else None) == expected


def test_overdue_loan_holds_the_key_for_a_while():
    assert loan_blocks_until(POLICY, now=NOW, due_at=NOW + H) == NOW + H
    assert loan_blocks_until(POLICY, now=NOW, due_at=NOW - H) == NOW + H
