"""Neutral DTOs, protocols, and event types shared across equipment boundaries."""

from dataclasses import dataclass
from datetime import datetime
from typing import Any


@dataclass(frozen=True, slots=True)
class InactiveEquipmentSnapshot:
    equipment_id: int
    bench_id: int
    booking_code: str
    inactive_at: datetime
    assigned_at: datetime
    bench_name: str | None = None
    equipment_name: str | None = None


@dataclass(frozen=True, slots=True)
class ActiveEquipmentBenchAssignment:
    equipment_id: int
    bench_id: int


@dataclass(frozen=True, slots=True)
class DeviceEquipmentMatch:
    equipment_id: int | None
    interface_id: int | None
    status: str


@dataclass(frozen=True, slots=True)
class SaveBenchLayoutInput:
    bench_id: int
    version: int
    revision: str
    items: tuple[dict[str, Any], ...]


@dataclass(frozen=True, slots=True)
class SaveStationStorageLayoutInput:
    station_id: int
    version: int
    revision: str
    items: tuple[dict[str, Any], ...]


@dataclass(frozen=True, slots=True)
class SetupRequirement:
    """One requirement line to check: ``quantity`` units matching every criterion that is set."""

    key: int
    quantity: int
    category_id: int | None = None
    kind_id: int | None = None
    type_id: int | None = None
    manufacturer_id: int | None = None
    product_model_id: int | None = None

    @property
    def specificity(self) -> int:
        """Narrower lines take units first, so "any scope" does not use up the one Keysight scope."""
        weights = (
            (self.product_model_id, 16),
            (self.type_id, 8),
            (self.manufacturer_id, 4),
            (self.kind_id, 2),
            (self.category_id, 1),
        )
        return sum(weight for value, weight in weights if value is not None)


@dataclass(frozen=True, slots=True)
class SetupRequirementCheck:
    """What the inventory offers for one line. Units are ``Equipment`` rows; ``ready`` and ``with_problems``
    carry the candidate annotations (proximity, resting place, display status, reservation)."""

    key: int
    quantity: int
    on_bench: tuple[Any, ...]
    ready: tuple[Any, ...]
    with_problems: tuple[Any, ...]
    ready_count: int
    with_problems_count: int
    # Units that stand elsewhere and are connected to a unit on the bench: a shared power supply or PC.
    connected: tuple[Any, ...] = ()

    @property
    def in_use(self) -> tuple[Any, ...]:
        """The units that fill the line now: on the bench, or connected to it from elsewhere."""
        return (*self.on_bench, *self.connected)

    @property
    def missing(self) -> int:
        return max(0, self.quantity - len(self.in_use) - len(self.ready))

    @property
    def status(self) -> str:
        if len(self.in_use) >= self.quantity:
            return "on_bench"
        return "available" if self.missing == 0 else "short"


@dataclass(frozen=True, slots=True)
class RequiredConnection:
    """Each unit filling line ``target_key`` needs a connection from a unit matching line ``source_key``."""

    key: int
    source_key: int
    target_key: int
    connection_type: str


CONNECTION_CHECK_CHOICES = (("present", "Connected"), ("missing", "Not connected"), ("not_checked", "Not checked"))


@dataclass(frozen=True, slots=True)
class RequiredConnectionCheck:
    """``units_without`` are the units that lack the connection. ``not_checked``: no unit fills the target line."""

    key: int
    status: str
    units_without: tuple[Any, ...] = ()


__all__ = (
    "SetupRequirement",
    "SetupRequirementCheck",
    "CONNECTION_CHECK_CHOICES",
    "RequiredConnection",
    "RequiredConnectionCheck",
    "SaveBenchLayoutInput",
    "SaveStationStorageLayoutInput",
    "ActiveEquipmentBenchAssignment",
    "InactiveEquipmentSnapshot",
    "DeviceEquipmentMatch",
)
