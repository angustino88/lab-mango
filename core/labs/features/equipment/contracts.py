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


__all__ = (
    "SaveBenchLayoutInput",
    "SaveStationStorageLayoutInput",
    "ActiveEquipmentBenchAssignment",
    "InactiveEquipmentSnapshot",
    "DeviceEquipmentMatch",
)
