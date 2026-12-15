"""Types shared by the key feature's layers and other features (no ORM, no frameworks)."""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Protocol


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


@dataclass(frozen=True, slots=True)
class DeviceEvent:
    """One locker report after vendor translation. Kinds match ``KeyObservationKind`` values.

    ``external_event_id`` must be the vendor's stable identity for the report (unique per device, kept across
    reboots), so a redelivery is recognized. ``raw`` keeps the vendor fields Lab Mango may need for review;
    adapters must leave out card numbers, biometric data and secrets.
    """

    external_event_id: str
    kind: str
    occurred_at: datetime
    sequence: int | None = None
    external_slot: str = ""
    tag: str = ""
    external_person: str = ""
    raw: Mapping[str, Any] = field(default_factory=dict)


@dataclass(frozen=True, slots=True)
class PolledEvents:
    events: Sequence[DeviceEvent]
    next_cursor: str


class LockerAdapter(Protocol):
    """What Lab Mango needs from a locker vendor. Implement one per vendor; nothing else is vendor-specific."""

    vendor: str
    supports_webhook: bool
    supports_polling: bool

    def verify_webhook(self, *, headers: Mapping[str, str], body: bytes, secret: str, now: datetime) -> None:
        """Raise ``ValueError`` unless the request is authentic and fresh."""

    def parse_webhook(self, *, body: bytes) -> Sequence[DeviceEvent]:
        """Translate a verified webhook body; raise ``ValueError`` when it is malformed."""

    def poll(self, *, external_id: str, cursor: str) -> PolledEvents:
        """Fetch reports after ``cursor`` (``""`` = from the start the vendor keeps)."""


__all__ = ["DeviceEvent", "KeyBookingPolicy", "LockerAdapter", "PolledEvents"]
