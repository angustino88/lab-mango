"""Supported downtime commands and queries for other features (used by the service desk repair workflow)."""

from .application import (
    ChangeDowntimeBookingAccessInput,
    DowntimeActionInput,
    ScheduleDowntimeInput,
    cancel_downtime,
    change_downtime_booking_access,
    end_downtime,
    schedule_downtime,
)
from .exceptions import DowntimeBookingConflict, DowntimeNotAllowed, DowntimeOverlap
from .queries import get_downtime, list_downtimes

__all__ = (
    "ChangeDowntimeBookingAccessInput",
    "DowntimeActionInput",
    "DowntimeBookingConflict",
    "DowntimeNotAllowed",
    "DowntimeOverlap",
    "ScheduleDowntimeInput",
    "cancel_downtime",
    "change_downtime_booking_access",
    "end_downtime",
    "get_downtime",
    "list_downtimes",
    "schedule_downtime",
)
