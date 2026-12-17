"""Neutral frozen input contracts for DCIM facility topology commands."""

from dataclasses import dataclass, field
from decimal import Decimal
from typing import Any

UNSET: Any = object()


@dataclass(frozen=True, slots=True)
class CreateDcimNodeInput:
    room_id: int
    code: str
    name: str
    kind: str
    power_feed: str = "none"
    position_x_mm: int = 0
    position_y_mm: int = 0
    elevation_mm: int = 0
    width_mm: int = 800
    depth_mm: int = 800
    height_mm: int = 2000
    orientation_degrees: int = 0
    rated_power_w: int | None = None
    rated_cooling_w: int | None = None
    supply_air_temp_c: Decimal | None = None
    airflow_cfm: int | None = None
    is_redundant: bool = False
    metadata: dict[str, Any] = field(default_factory=dict)
    visual_model_id: int | None = None


@dataclass(frozen=True, slots=True)
class UpdateDcimNodeInput:
    node_id: int
    code: Any = UNSET
    name: Any = UNSET
    kind: Any = UNSET
    power_feed: Any = UNSET
    position_x_mm: Any = UNSET
    position_y_mm: Any = UNSET
    elevation_mm: Any = UNSET
    width_mm: Any = UNSET
    depth_mm: Any = UNSET
    height_mm: Any = UNSET
    orientation_degrees: Any = UNSET
    rated_power_w: Any = UNSET
    rated_cooling_w: Any = UNSET
    supply_air_temp_c: Any = UNSET
    airflow_cfm: Any = UNSET
    is_redundant: Any = UNSET
    metadata: Any = UNSET
    visual_model_id: Any = UNSET


@dataclass(frozen=True, slots=True)
class DeleteDcimNodeInput:
    node_id: int


@dataclass(frozen=True, slots=True)
class CreateDcimLinkInput:
    room_id: int
    link_type: str
    power_feed: str = "none"
    pathway: str = "overhead"
    label: str = ""
    source_node_id: int | None = None
    source_station_id: int | None = None
    target_node_id: int | None = None
    target_station_id: int | None = None
    rated_capacity_w: int | None = None
    bandwidth_gbps: Decimal | None = None
    source_port: str = ""
    target_port: str = ""
    waypoints_mm: tuple[tuple[int, int, int], ...] = ()


@dataclass(frozen=True, slots=True)
class UpdateDcimLinkInput:
    link_id: int
    label: Any = UNSET
    link_type: Any = UNSET
    power_feed: Any = UNSET
    pathway: Any = UNSET
    source_node_id: Any = UNSET
    source_station_id: Any = UNSET
    target_node_id: Any = UNSET
    target_station_id: Any = UNSET
    rated_capacity_w: Any = UNSET
    bandwidth_gbps: Any = UNSET
    source_port: Any = UNSET
    target_port: Any = UNSET
    waypoints_mm: Any = UNSET


@dataclass(frozen=True, slots=True)
class DeleteDcimLinkInput:
    link_id: int


@dataclass(frozen=True, slots=True)
class CreateDcimContainmentZoneInput:
    room_id: int
    code: str
    name: str
    zone_type: str
    ashrae_class: str = "recommended"
    x_mm: int = 0
    y_mm: int = 0
    width_mm: int = 2400
    depth_mm: int = 1200
    height_mm: int = 2400
    target_temp_min_c: Decimal = Decimal("18.00")
    target_temp_max_c: Decimal = Decimal("27.00")
    is_enclosed: bool = True


@dataclass(frozen=True, slots=True)
class UpdateDcimContainmentZoneInput:
    zone_id: int
    code: Any = UNSET
    name: Any = UNSET
    zone_type: Any = UNSET
    ashrae_class: Any = UNSET
    x_mm: Any = UNSET
    y_mm: Any = UNSET
    width_mm: Any = UNSET
    depth_mm: Any = UNSET
    height_mm: Any = UNSET
    target_temp_min_c: Any = UNSET
    target_temp_max_c: Any = UNSET
    is_enclosed: Any = UNSET


@dataclass(frozen=True, slots=True)
class DeleteDcimContainmentZoneInput:
    zone_id: int


@dataclass(frozen=True, slots=True)
class BootstrapRoomTopologyInput:
    room_id: int
    is_replace: bool = False


__all__ = (
    "UNSET",
    "BootstrapRoomTopologyInput",
    "CreateDcimContainmentZoneInput",
    "CreateDcimLinkInput",
    "CreateDcimNodeInput",
    "DeleteDcimContainmentZoneInput",
    "DeleteDcimLinkInput",
    "DeleteDcimNodeInput",
    "UpdateDcimContainmentZoneInput",
    "UpdateDcimLinkInput",
    "UpdateDcimNodeInput",
)
