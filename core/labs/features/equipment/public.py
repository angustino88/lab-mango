"""Supported external commands, queries, and stable business errors."""

from .application.assign_equipment import AssignEquipmentInput, assign_equipment
from .application.change_state import (
    CancelEquipmentBookingsForDowntimeInput,
    ChangeConditionInput,
    ChangeLifecycleInput,
    cancel_equipment_bookings_for_downtime,
    change_condition,
    change_lifecycle,
)
from .application.computing_profile import SyncComputingProfileInput, sync_computing_profile
from .application.create_equipment import CreateEquipmentInput, create_equipment
from .application.delete_equipment import (
    DeleteEquipmentInput,
    ForceDeleteEquipmentInput,
    ForceDeleteEquipmentResult,
    ForceDeleteReleasedSummary,
    delete_equipment,
    force_delete_equipment,
)
from .application.hardware_ids import (
    RegisterHardwareIdInput,
    delete_hardware_id,
    is_port_bound,
    normalize_hardware_id,
    register_hardware_id,
)
from .application.loans import (
    ExtendLoanInput,
    ExtendLoansInput,
    HandOverEquipmentInput,
    LendEquipmentBatchInput,
    ReturnEquipmentBatchInput,
    ReturnEquipmentInput,
    extend_loan,
    extend_loans,
    hand_over_equipment,
    lend_equipment_batch,
    return_equipment,
    return_equipment_batch,
)
from .application.monitoring_locks import lock_monitoring_computing
from .application.place_equipment import (
    PlaceEquipmentInput,
    RemovePlacementInput,
    close_placements_for_location,
    place_equipment,
    remove_placement,
)
from .application.reservations import (
    CancelReservationInput,
    HandOverReservationInput,
    ReserveEquipmentBatchInput,
    UpdateReservationInput,
    cancel_reservation,
    expire_uncollected_reservations,
    hand_over_reservation,
    reserve_equipment_batch,
    update_reservation,
)
from .application.save_bench_layout import save_bench_layout
from .application.save_station_storage_layout import save_station_storage_layout
from .application.unassign_equipment import UnassignEquipmentInput, unassign_equipment
from .application.update_equipment import UpdateEquipmentInput, update_equipment
from .categories.computing.application import SyncComputingActivityInput, sync_computing_activity
from .categories.computing.queries import (
    annotate_effective_activity_status,
    computing_activity_projection,
    computing_equipment,
    effective_activity_status,
)
from .contracts import ActiveEquipmentBenchAssignment, SaveStationStorageLayoutInput
from .exceptions import (
    EquipmentAlreadyAssigned,
    EquipmentAlreadyPlaced,
    EquipmentDowntimeBookingConflict,
    EquipmentInUse,
    EquipmentNotAvailable,
    EquipmentNotOnLoan,
    EquipmentOnLoan,
    InvalidEquipmentStatus,
    ReservationConflict,
    ReservationNotOpen,
)
from .queries.bench_candidates import PROXIMITY_VALUES as BENCH_CANDIDATE_PROXIMITY
from .queries.bench_candidates import SOFT_PROBLEM_STATUSES as BENCH_CANDIDATE_SOFT_PROBLEMS
from .queries.bench_candidates import list_bench_equipment_candidates
from .queries.bench_layout import bench_equipment_categories, get_bench_layout, rack_compartment_surfaces_by_station
from .queries.device_matching import (
    active_bench_assignments,
    equipment_ids_on_bench,
    monitoring_interfaces,
)
from .queries.equipment import (
    active_bench_assignment_mapping_rows,
    active_bench_ids,
    active_equipment_bench_assignment,
    bench_assignment_subquery,
    bench_computers,
    count_calibration_overdue_at,
    equipment_mapping_rows,
    get_equipment_for_mapping,
    list_equipment,
    lock_active_equipment_bench_assignment,
    with_equipment_info,
)
from .queries.hardware_ids import hardware_ids_by_equipment, list_hardware_ids, match_hardware_ids
from .queries.inactivity_notifications import inactive_equipment_candidates
from .queries.loans import get_active_loan, get_loan_batch, list_loans
from .queries.lookup import lookup_equipment
from .queries.matching import MatchEquipmentInput, SpecRequirement, match_equipment
from .queries.placements import (
    bench_id_at,
    get_active_placement,
    has_active_placements,
    highest_rack_unit,
    rack_mounted_rows,
    rack_unit_spans,
    station_installed_totals,
    summarize_active_placements,
)
from .queries.reservations import list_reservations
from .queries.setup_check import check_required_connections, check_setup_requirements
from .queries.state_history import equipment_state_timelines
from .queries.station_storage_layout import get_station_storage_layout
from .queries.summaries import (
    get_computing_activity_summary,
    get_equipment_category_status_summary,
    get_equipment_status_summary,
)
from .surface_geometry import (
    DIMENSIONS_SOURCE_CHOICES,
    equipment_footprint,
    equipment_height_mm,
    known_size_mm,
    model_dimensions_from_row,
    resolve_surfaces,
    shown_compartments,
)

__all__ = (
    "BENCH_CANDIDATE_PROXIMITY",
    "BENCH_CANDIDATE_SOFT_PROBLEMS",
    "list_bench_equipment_candidates",
    "check_required_connections",
    "check_setup_requirements",
    "get_bench_layout",
    "save_bench_layout",
    "get_station_storage_layout",
    "save_station_storage_layout",
    "SaveStationStorageLayoutInput",
    "equipment_footprint",
    "equipment_height_mm",
    "known_size_mm",
    "model_dimensions_from_row",
    "DIMENSIONS_SOURCE_CHOICES",
    "resolve_surfaces",
    "rack_compartment_surfaces_by_station",
    "bench_equipment_categories",
    "shown_compartments",
    "MatchEquipmentInput",
    "SpecRequirement",
    "match_equipment",
    "lookup_equipment",
    "active_bench_ids",
    "lock_monitoring_computing",
    "RegisterHardwareIdInput",
    "register_hardware_id",
    "delete_hardware_id",
    "normalize_hardware_id",
    "is_port_bound",
    "list_hardware_ids",
    "match_hardware_ids",
    "hardware_ids_by_equipment",
    "active_bench_assignments",
    "equipment_ids_on_bench",
    "monitoring_interfaces",
    "CancelEquipmentBookingsForDowntimeInput",
    "cancel_equipment_bookings_for_downtime",
    "CancelReservationInput",
    "HandOverReservationInput",
    "ReserveEquipmentBatchInput",
    "UpdateReservationInput",
    "cancel_reservation",
    "expire_uncollected_reservations",
    "hand_over_reservation",
    "reserve_equipment_batch",
    "update_reservation",
    "ActiveEquipmentBenchAssignment",
    "get_computing_activity_summary",
    "get_equipment_status_summary",
    "get_equipment_category_status_summary",
    "AssignEquipmentInput",
    "ChangeConditionInput",
    "ChangeLifecycleInput",
    "CreateEquipmentInput",
    "DeleteEquipmentInput",
    "EquipmentAlreadyAssigned",
    "EquipmentAlreadyPlaced",
    "EquipmentNotAvailable",
    "EquipmentDowntimeBookingConflict",
    "EquipmentNotOnLoan",
    "EquipmentOnLoan",
    "ExtendLoanInput",
    "ExtendLoansInput",
    "LendEquipmentBatchInput",
    "ReturnEquipmentBatchInput",
    "extend_loans",
    "lend_equipment_batch",
    "return_equipment_batch",
    "HandOverEquipmentInput",
    "ReservationConflict",
    "ReservationNotOpen",
    "ReturnEquipmentInput",
    "extend_loan",
    "hand_over_equipment",
    "return_equipment",
    "EquipmentInUse",
    "InvalidEquipmentStatus",
    "PlaceEquipmentInput",
    "RemovePlacementInput",
    "equipment_state_timelines",
    "get_active_loan",
    "get_loan_batch",
    "list_loans",
    "list_reservations",
    "bench_id_at",
    "get_active_placement",
    "has_active_placements",
    "highest_rack_unit",
    "rack_mounted_rows",
    "rack_unit_spans",
    "station_installed_totals",
    "summarize_active_placements",
    "count_calibration_overdue_at",
    "close_placements_for_location",
    "place_equipment",
    "remove_placement",
    "inactive_equipment_candidates",
    "UnassignEquipmentInput",
    "UpdateEquipmentInput",
    "assign_equipment",
    "active_bench_assignment_mapping_rows",
    "active_equipment_bench_assignment",
    "lock_active_equipment_bench_assignment",
    "change_condition",
    "change_lifecycle",
    "annotate_effective_activity_status",
    "computing_activity_projection",
    "computing_equipment",
    "effective_activity_status",
    "SyncComputingActivityInput",
    "SyncComputingProfileInput",
    "sync_computing_activity",
    "sync_computing_profile",
    "create_equipment",
    "delete_equipment",
    "ForceDeleteEquipmentInput",
    "ForceDeleteEquipmentResult",
    "ForceDeleteReleasedSummary",
    "force_delete_equipment",
    "bench_assignment_subquery",
    "bench_computers",
    "equipment_mapping_rows",
    "get_equipment_for_mapping",
    "list_equipment",
    "unassign_equipment",
    "update_equipment",
    "with_equipment_info",
)
