"""Neutral DTOs and data shapes for the laboratory dashboard domain."""

from dataclasses import dataclass, field
from datetime import datetime


@dataclass(frozen=True)
class DashboardBenchGroupDTO:
    id: int
    name: str
    description: str


@dataclass(frozen=True)
class DashboardBenchTypeDTO:
    id: int
    name: str


@dataclass(frozen=True)
class DashboardLocationDTO:
    station_id: int | None
    station_name: str | None
    room_id: int | None
    room_name: str | None
    building_name: str | None
    slot_label: str | None


@dataclass(frozen=True)
class DashboardUserDTO:
    id: int
    username: str
    display_name: str


@dataclass(frozen=True)
class DashboardBookingDTO:
    id: int
    booking_code: str
    starts_at: datetime
    ends_at: datetime
    status: str
    user: DashboardUserDTO | None


@dataclass(frozen=True)
class DashboardEquipmentReferenceDTO:
    id: int
    sku: str
    name: str


@dataclass(frozen=True)
class DashboardComputingDTO:
    id: int
    ip_address: str | None
    os_name: str
    rdp_file_url: str | None
    activity_status: str
    remote_user: str
    remote_user_display_name: str
    remote_ip: str | None
    sku: str = ""
    name: str = ""
    remote_computer: str = ""


@dataclass(frozen=True)
class DashboardEquipmentItemDTO:
    id: int
    sku: str
    name: str
    category: dict[str, int | str] | None
    role: str
    position: int
    assigned_at: datetime
    computing_activity: dict[str, object] | None
    licenses: list[DashboardEquipmentReferenceDTO] = field(default_factory=list)


@dataclass(frozen=True)
class DashboardEquipmentCategoryDTO:
    id: int | None
    name: str
    equipment: list[DashboardEquipmentItemDTO]


@dataclass(frozen=True)
class DashboardBenchItemDTO:
    id: int
    sku: str
    name: str
    lifecycle_status: str
    condition: str
    bench_group: DashboardBenchGroupDTO | None
    bench_type: DashboardBenchTypeDTO | None
    location: DashboardLocationDTO | None
    is_favorite: bool
    current_booking: DashboardBookingDTO | None
    computing: DashboardComputingDTO | None
    assigned_equipment_count: int
    image_url: str | None
    updated_at: datetime
    samples: list[DashboardEquipmentReferenceDTO] = field(default_factory=list)
    licenses: list[DashboardEquipmentReferenceDTO] = field(default_factory=list)
    computers: list[DashboardComputingDTO] = field(default_factory=list)


@dataclass(frozen=True)
class DashboardSummaryDTO:
    total_benches: int
    active_bookings_count: int
    favorited_benches_count: int
    lifecycle_distribution: dict[str, int]
    condition_distribution: dict[str, int]
    activity_distribution: dict[str, int]
    utilization_rate: float
    bench_activity_distribution: dict[str, int] = field(default_factory=dict)


@dataclass(frozen=True)
class DashboardBenchDetailDTO:
    id: int
    sku: str
    name: str
    lifecycle_status: str
    condition: str
    bench_group: DashboardBenchGroupDTO | None
    bench_type: DashboardBenchTypeDTO | None
    location: DashboardLocationDTO | None
    is_favorite: bool
    current_booking: DashboardBookingDTO | None
    computing: DashboardComputingDTO | None
    assigned_equipment_count: int
    image_url: str | None
    updated_at: datetime
    description: str
    documentation_url: str
    criticality: str
    equipment_by_category: list[DashboardEquipmentCategoryDTO]
    upcoming_bookings: list[DashboardBookingDTO]
    samples: list[DashboardEquipmentReferenceDTO] = field(default_factory=list)
    licenses: list[DashboardEquipmentReferenceDTO] = field(default_factory=list)
    computers: list[DashboardComputingDTO] = field(default_factory=list)


@dataclass(frozen=True)
class FootprintDTO:
    """Condition and capacity of a room, or of a building's rooms together."""

    level: str
    station_count: int
    rack_count: int
    rack_units_total: int
    rack_units_used: int
    power_w: float | None
    power_capacity_w: float | None
    power_usage_percent: float | None
    observed_at: datetime | None


@dataclass(frozen=True)
class BuildingRoomDTO:
    id: int
    sku: str
    name: str
    floor: str
    length_m: float | None
    width_m: float | None
    temperature_c: float | None
    humidity_percent: float | None
    footprint: FootprintDTO


@dataclass(frozen=True)
class BuildingFloorDTO:
    number: int | None
    name: str
    level: str
    rooms: list[BuildingRoomDTO]


@dataclass(frozen=True)
class BuildingOverviewDTO:
    id: int
    name: str
    address: str
    timezone: str
    coordinates: dict[str, float] | None
    city: dict[str, int | str] | None
    country: dict[str, int | str] | None
    room_count: int
    critical_room_count: int
    warning_room_count: int
    unknown_room_count: int
    footprint: FootprintDTO
    floors: list[BuildingFloorDTO]


__all__ = (
    "BuildingFloorDTO",
    "BuildingOverviewDTO",
    "BuildingRoomDTO",
    "FootprintDTO",
    "DashboardBenchDetailDTO",
    "DashboardBenchGroupDTO",
    "DashboardBenchItemDTO",
    "DashboardBenchTypeDTO",
    "DashboardBookingDTO",
    "DashboardComputingDTO",
    "DashboardEquipmentItemDTO",
    "DashboardEquipmentCategoryDTO",
    "DashboardEquipmentReferenceDTO",
    "DashboardLocationDTO",
    "DashboardSummaryDTO",
    "DashboardUserDTO",
)
