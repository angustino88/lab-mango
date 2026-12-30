"""Supported location commands and read queries for other features."""

from .application.buildings import create_building, update_building
from .exceptions import LocationConflict, RoomConflict
from .queries import building_room_rows, get_building, list_buildings, room_station_totals
from .rooms.application import (
    change_room_lifecycle,
    create_room,
    delete_room,
    force_delete_room,
    generate_room_slots,
    record_room_observation,
    update_room,
)
from .rooms.floors import floor_name, floor_number
from .rooms.queries import (
    get_room,
    get_room_for_mapping,
    list_room_slots,
    list_rooms,
    live_room_ids,
    room_mapping_rows,
    room_observations,
    room_slot_mapping_rows,
    room_status_history,
)
from .rooms.queries.lookup import lookup_rooms
from .rooms.queries.placement import Footprint, overlaps, station_footprint
from .rooms.queries.summaries import get_room_status_summary
from .stations.application import (
    change_station_lifecycle,
    create_station,
    create_station_slot,
    create_station_type,
    delete_station,
    delete_station_slot,
    delete_station_type,
    force_delete_station,
    place_station,
    update_station,
    update_station_slot,
    update_station_type,
)
from .stations.application.rack_audit import RackAuditRow, audit_rack_stations
from .stations.application.type_kind_audit import STATION_TYPE_KINDS_KEY, provision_station_type_kinds
from .stations.queries import (
    get_station,
    get_station_for_mapping,
    get_station_type,
    list_station_slots,
    list_station_types,
    list_stations,
    station_history,
    station_mapping_rows,
    station_reference_data,
    station_room_ids,
    station_slot_mapping_rows,
)
from .stations.queries.lookup import lookup_stations
from .stations.queries.summaries import get_station_status_summary

__all__ = (
    "building_room_rows",
    "create_building",
    "update_building",
    "floor_name",
    "floor_number",
    "get_building",
    "list_buildings",
    "room_station_totals",
    "RackAuditRow",
    "audit_rack_stations",
    "STATION_TYPE_KINDS_KEY",
    "provision_station_type_kinds",
    "lookup_rooms",
    "lookup_stations",
    "get_room_status_summary",
    "get_station_status_summary",
    "LocationConflict",
    "RoomConflict",
    "change_room_lifecycle",
    "change_station_lifecycle",
    "create_room",
    "delete_room",
    "force_delete_room",
    "generate_room_slots",
    "get_room",
    "get_room_for_mapping",
    "list_room_slots",
    "list_rooms",
    "live_room_ids",
    "room_mapping_rows",
    "room_slot_mapping_rows",
    "record_room_observation",
    "room_observations",
    "room_status_history",
    "update_room",
    "create_station",
    "create_station_slot",
    "create_station_type",
    "delete_station",
    "delete_station_slot",
    "delete_station_type",
    "force_delete_station",
    "get_station",
    "get_station_for_mapping",
    "get_station_type",
    "list_station_slots",
    "list_station_types",
    "list_stations",
    "station_mapping_rows",
    "station_slot_mapping_rows",
    "place_station",
    "station_history",
    "station_reference_data",
    "station_room_ids",
    "update_station",
    "update_station_slot",
    "update_station_type",
    "Footprint",
    "overlaps",
    "station_footprint",
)
