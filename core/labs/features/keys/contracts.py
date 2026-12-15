"""Types shared by the key feature's layers and other features (no ORM, no frameworks)."""

from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class KeyBookingPolicy:
    """Booking and custody limits in force for an actor. Values are minutes unless named otherwise."""

    min_duration_minutes: int
    max_duration_minutes: int
    max_horizon_days: int
    max_active_bookings: int
    max_walk_in_minutes: int
    early_pickup_minutes: int
    overdue_hold_minutes: int
    can_manage: bool


__all__ = ["KeyBookingPolicy"]
