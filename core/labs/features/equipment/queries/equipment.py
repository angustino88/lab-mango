"""Read-only selectors for equipment resources."""

from datetime import timedelta
from typing import Any

from django.contrib.auth import get_user_model
from django.db.models import Case, CharField, Exists, OuterRef, Prefetch, Q, QuerySet, Subquery, Value, When
from django.db.models.functions import Cast, JSONObject, Now

from core.common.queries.text_search import text_search_q
from core.labs.features.base.last_audit import with_last_audit
from core.labs.features.equipment.contracts import ActiveEquipmentBenchAssignment
from core.labs.models import (
    CALIBRATION_DUE_SOON_DAYS,
    BookingStatus,
    Equipment,
    EquipmentBooking,
    EquipmentCalibrationStatus,
    EquipmentCategory,
    EquipmentCondition,
    EquipmentDisplayStatus,
    EquipmentKind,
    EquipmentLifecycleState,
    EquipmentLoan,
    EquipmentManufacturer,
    EquipmentProductModel,
    EquipmentType,
    RequisitionItemResource,
    ResourceServiceRecord,
)
from core.labs.models.resource.base.downtime import condition_expression
from core.labs.models.resource.base.generic_links import resource_content_type_filter
from core.labs.models.resource.base.resource import Group
from core.labs.models.resource.equipment.assignment import EquipmentAssignment


def display_status_expression() -> Case:
    """``display_status`` from the stored facts; first matching row wins (redesign, display status).

    Needs ``latest_calibration_due_at`` and ``condition`` (computed from downtime windows) on the queryset.
    """
    on_loan = Exists(EquipmentLoan.objects.filter(equipment_id=OuterRef("pk"), returned_at__isnull=True))
    on_bench = Exists(EquipmentAssignment.objects.filter(equipment_id=OuterRef("pk"), unassigned_at__isnull=True))
    # A passed due date only: no record, or a record without a due date, is a warning (calibration_status).
    calibration_overdue = Q(calibration_required=True, latest_calibration_due_at__lt=Now())
    status = EquipmentDisplayStatus
    # Q() wraps `condition` lookups: When() has its own `condition` parameter.
    return Case(
        When(lifecycle_state=EquipmentLifecycleState.PLANNED, then=Value(status.ON_ORDER)),
        When(lifecycle_state=EquipmentLifecycleState.TRANSFERRED_OUT, then=Value(status.TRANSFERRED)),
        When(lifecycle_state=EquipmentLifecycleState.RETIRED, then=Value(status.RETIRED)),
        When(lifecycle_state=EquipmentLifecycleState.LOST, then=Value(status.LOST)),
        When(Q(condition=EquipmentCondition.OUT_OF_SERVICE), then=Value(status.BROKEN)),
        When(Q(condition=EquipmentCondition.IN_MAINTENANCE), then=Value(status.MAINTENANCE)),
        When(on_loan, then=Value(status.BORROWED)),
        When(on_bench, then=Value(status.IN_USE)),
        When(calibration_overdue, then=Value(status.CALIBRATION_OVERDUE)),
        default=Value(status.AVAILABLE),
        output_field=CharField(),
    )


def calibration_status_expression() -> Case:
    """``calibration_status`` (``EquipmentCalibrationStatus``); mirrors ``Equipment.calibration_status``.

    Needs ``latest_calibration_at``, ``latest_calibration_due_at`` and ``latest_calibration_result``.
    """
    status = EquipmentCalibrationStatus
    due_soon_until = Now() + timedelta(days=CALIBRATION_DUE_SOON_DAYS)
    return Case(
        When(calibration_required=False, then=Value(status.NOT_REQUIRED)),
        When(latest_calibration_at__isnull=True, then=Value(status.NEEDED)),
        When(latest_calibration_due_at__lt=Now(), then=Value(status.OVERDUE)),
        When(latest_calibration_result=ResourceServiceRecord.Result.FAIL, then=Value(status.NEEDED)),
        When(latest_calibration_due_at__lt=due_soon_until, then=Value(status.DUE_SOON)),
        default=Value(status.OK),
        output_field=CharField(),
    )


def _latest_calibration(queryset) -> QuerySet:
    # Latest calibration, matched exactly like ResourceModel.service_records (root and own
    # content types) via the shared public ContentType PK filter helper.
    return ResourceServiceRecord.objects.filter(
        resource_content_type_filter(queryset.model),
        resource_object_id=Cast(OuterRef("pk"), CharField()),
        kind=ResourceServiceRecord.Kind.CALIBRATION,
    ).order_by("-performed_at", "-id")


def count_calibration_overdue_at(
    *, room_id: int | None = None, station_id: int | None = None, bench_id: int | None = None
) -> int:
    """Units placed under this room, station or bench whose calibration is past due (one query).

    A placement names one place only, so a room also counts the units at its stations and on their benches, and a
    station the units on its benches.

    Mirrors ``Equipment.calibration_overdue``: calibration required and the latest calibration's due date passed.
    """
    if sum(value is not None for value in (room_id, station_id, bench_id)) != 1:
        raise ValueError("Pass exactly one of room_id, station_id or bench_id.")
    if room_id is not None:
        under = Q(room_id=room_id) | Q(station__room_id=room_id) | Q(bench__setup_location__room_id=room_id)
    elif station_id is not None:
        under = Q(station_id=station_id) | Q(bench__setup_location_id=station_id)
    else:
        under = Q(bench_id=bench_id)
    placed = EquipmentAssignment.all_placements.filter(
        under, unassigned_at__isnull=True, equipment__deleted_at__isnull=True
    ).values("equipment_id")
    queryset = Equipment.objects.filter(pk__in=placed, calibration_required=True)
    queryset = queryset.annotate(
        latest_calibration_due_at=Subquery(_latest_calibration(queryset).values("next_due_at")[:1])
    )
    return queryset.filter(latest_calibration_due_at__lt=Now()).count()


def with_condition(queryset):
    """Annotate the computed ``condition`` (``ResourceDowntime`` window covering now; RS2)."""
    if "condition" in queryset.query.annotations:
        return queryset
    return queryset.annotate(condition=condition_expression(queryset.model))


def with_display_status(queryset):
    """Annotate ``display_status`` (and the calibration due date and condition it needs) for filters and counts."""
    queryset = with_condition(queryset)
    if "latest_calibration_due_at" not in queryset.query.annotations:
        queryset = queryset.annotate(
            latest_calibration_due_at=Subquery(_latest_calibration(queryset).values("next_due_at")[:1])
        )
    return queryset.annotate(display_status=display_status_expression())


def with_equipment_info(queryset):
    """Project canonical equipment acquisition data onto base or category queries."""
    acquisition = RequisitionItemResource.objects.filter(
        resource_content_type_filter(Equipment, field_name="resource_type"),
        resource_id=OuterRef("pk"),
    )
    # Read by Equipment.last_calibrated_at / next_calibration_due_at / calibration_overdue,
    # which otherwise run a query each per serialized row.
    calibration = _latest_calibration(queryset)
    queryset = queryset.annotate(
        latest_calibration_at=Subquery(calibration.values("performed_at")[:1]),
        latest_calibration_due_at=Subquery(calibration.values("next_due_at")[:1]),
        latest_calibration_result=Subquery(calibration.values("result")[:1]),
        acquisition_price=Subquery(acquisition.values("acquisition_price")[:1]),
        acquisition_currency=Subquery(acquisition.values("requisition_item__requisition__currency")[:1]),
        has_active_assignment=Exists(
            EquipmentAssignment.objects.filter(
                equipment_id=OuterRef("pk"),
                unassigned_at__isnull=True,
            )
        ),
        on_loan=Exists(EquipmentLoan.objects.filter(equipment_id=OuterRef("pk"), returned_at__isnull=True)),
        loan_overdue=Exists(
            EquipmentLoan.objects.filter(equipment_id=OuterRef("pk"), returned_at__isnull=True, due_at__lt=Now())
        ),
    )
    # Read by Equipment.calibration_status and the ``calibration_status`` list filter.
    queryset = queryset.annotate(calibration_status_value=calibration_status_expression())
    return with_display_status(queryset)


ACTIVE_PLACEMENT_ATTR = "active_placements"
ACTIVE_LOAN_ATTR = "active_loans"
UPCOMING_RESERVATIONS_ATTR = "upcoming_reservations"


def with_active_placement(queryset: QuerySet) -> QuerySet:
    """Prefetch each unit's active placement (bench, station, room, or note) in one query per page."""
    return queryset.prefetch_related(
        Prefetch(
            "bench_assignments",
            queryset=EquipmentAssignment.all_placements.filter(unassigned_at__isnull=True).select_related(
                "bench", "station", "room"
            ),
            to_attr=ACTIVE_PLACEMENT_ATTR,
        )
    )


def with_active_loan(queryset: QuerySet) -> QuerySet:
    """Prefetch each unit's open loan with its borrower in one query per page."""
    return queryset.prefetch_related(
        Prefetch(
            "loans",
            queryset=EquipmentLoan.objects.filter(returned_at__isnull=True).select_related(
                "batch", "batch__borrower", "equipment"
            ),
            to_attr=ACTIVE_LOAN_ATTR,
        )
    )


def with_upcoming_reservations(queryset: QuerySet) -> QuerySet:
    """Prefetch each item's reserved, not yet ended reservations in one query per page."""
    return queryset.prefetch_related(
        Prefetch(
            "bookings",
            queryset=EquipmentBooking.objects.filter(status=BookingStatus.RESERVED, ends_at__gt=Now())
            .select_related("batch", "batch__borrower")
            .order_by("starts_at", "pk"),
            to_attr=UPCOMING_RESERVATIONS_ATTR,
        )
    )


EQUIPMENT_SEARCH_FIELDS = (
    "sku",
    "name",
    "serial_number",
    "log_label",
    "kind__name",
    "manufacturer__name",
    "product_model__name",
)


def list_equipment(
    *,
    category: str | None = None,
    kind: str | int | None = None,
    equipment_type: int | None = None,
    manufacturer: int | None = None,
    status: str | None = None,
    assigned: bool | None = None,
    search: str | None = None,
) -> QuerySet[Equipment]:
    queryset = (
        Equipment.objects.filter(deleted_at__isnull=True)
        .select_related(
            "kind",
            "kind__category",
            "type",
            "manufacturer",
            "product_model",
            "owner",
            "department",
            "group",
        )
        .order_by("kind__category__name", "kind__name", "name", "id")
    )
    queryset = with_upcoming_reservations(with_active_loan(with_active_placement(with_equipment_info(queryset))))

    if category:
        queryset = queryset.filter(kind__category_id=category)
    if kind:
        kind_filter = Q(kind_id=kind) if isinstance(kind, int) or str(kind).isdigit() else Q(kind__key=kind)
        queryset = queryset.filter(kind_filter)
    if equipment_type:
        queryset = queryset.filter(type_id=equipment_type)
    if manufacturer:
        queryset = queryset.filter(manufacturer_id=manufacturer)
    if status:
        queryset = queryset.filter(display_status=status)
    if assigned is not None:
        active_assignment = EquipmentAssignment.objects.filter(
            equipment_id=OuterRef("pk"),
            unassigned_at__isnull=True,
        )
        queryset = queryset.annotate(has_active_assignment=Exists(active_assignment))
        queryset = queryset.filter(has_active_assignment=assigned)
    if search:
        queryset = queryset.filter(text_search_q(search, EQUIPMENT_SEARCH_FIELDS))

    # Forward FK joins and scalar Subquery/Exists projections preserve one row per equipment.
    return queryset


def get_equipment(equipment_id: int) -> Equipment:
    """Return one visible equipment record with the collection projection applied."""
    return equipment_queryset().get(id=equipment_id)


def get_equipment_for_mapping(*, equipment_id: int) -> Equipment | None:
    """Return only an active equipment row for the cross-resource mapping read boundary."""
    return (
        Equipment.objects.filter(pk=equipment_id, deleted_at__isnull=True)
        .values("id", "uid", "sku", "name", "kind__category_id", "kind__category__name")
        .first()
    )


def _station_contents(on_bench: Q, at_station: Q):
    """IDs of the units on live benches matching ``on_bench`` or stored, not rack-mounted, matching ``at_station``."""
    return (
        EquipmentAssignment.all_placements.filter(unassigned_at__isnull=True)
        .filter(
            (on_bench & Q(bench__isnull=False, bench__deleted_at__isnull=True))
            | (at_station & Q(rack_unit__isnull=True))
        )
        .values("equipment_id")
    )


def equipment_mapping_rows(*, equipment_ids=(), bench_ids=(), station_ids=(), room_ids=()):
    """Equipment rows for the placement graph: units on benches, and units placed directly at a station.

    A station or room scope leaves out rack-mounted units: the station's rack list (``rack_mounted_rows``) has them.
    """
    # Station placements are not in the default manager, which returns bench placements only.
    station_placements = EquipmentAssignment.all_placements.filter(
        equipment_id=OuterRef("pk"),
        unassigned_at__isnull=True,
        station__isnull=False,
        station__deleted_at__isnull=True,
    ).order_by("pk")
    active_assignments = EquipmentAssignment.objects.filter(
        equipment_id=OuterRef("pk"),
        unassigned_at__isnull=True,
        bench__deleted_at__isnull=True,
        equipment__deleted_at__isnull=True,
    ).order_by("pk")
    queryset = (
        Equipment.objects.filter(deleted_at__isnull=True)
        .select_related("kind__category")
        .annotate(
            mapping_bench_id=Subquery(active_assignments.values("bench_id")[:1]),
            mapping_assignment_id=Subquery(active_assignments.values("id")[:1]),
            mapping_role=Subquery(active_assignments.values("role")[:1]),
            mapping_position=Subquery(active_assignments.values("position")[:1]),
            mapping_monitor=Subquery(active_assignments.values("monitor")[:1]),
            mapping_layout=Subquery(
                active_assignments.filter(layout_x_mm__isnull=False)
                .annotate(
                    layout=JSONObject(
                        x_mm="layout_x_mm",
                        y_mm="layout_y_mm",
                        level="layout_level",
                        rotation_deg="layout_rotation_deg",
                    )
                )
                .values("layout")[:1]
            ),
            mapping_assigned_at=Subquery(active_assignments.values("assigned_at")[:1]),
            mapping_station_placement=Subquery(
                station_placements.annotate(
                    placement=JSONObject(
                        station_id="station_id",
                        compartment_id="storage_compartment",
                        x_mm="layout_x_mm",
                        y_mm="layout_y_mm",
                        rotation_deg="layout_rotation_deg",
                    )
                ).values("placement")[:1]
            ),
        )
    )
    if equipment_ids:
        queryset = queryset.filter(pk__in=equipment_ids)
    elif bench_ids:
        queryset = queryset.filter(
            bench_assignments__bench_id__in=bench_ids,
            bench_assignments__unassigned_at__isnull=True,
            bench_assignments__bench__deleted_at__isnull=True,
        )
    elif station_ids:
        queryset = queryset.filter(
            pk__in=_station_contents(Q(bench__setup_location_id__in=station_ids), Q(station_id__in=station_ids))
        )
    elif room_ids:
        queryset = queryset.filter(
            pk__in=_station_contents(
                Q(bench__setup_location__room_id__in=room_ids, bench__setup_location__deleted_at__isnull=True),
                Q(station__room_id__in=room_ids, station__deleted_at__isnull=True),
            )
        )
    else:
        return queryset.none().values("id", "uid", "sku", "name", "kind__category_id", "kind__category__name")
    return (
        queryset.order_by("pk")
        .distinct()
        .values(
            "id",
            "uid",
            "sku",
            "name",
            "kind__category_id",
            "kind__category__name",
            "product_model_id",
            "product_model__name",
            "product_model__manufacturer__name",
            "product_model__width_mm",
            "product_model__depth_mm",
            "product_model__height_mm",
            "mapping_bench_id",
            "mapping_assignment_id",
            "mapping_role",
            "mapping_position",
            "mapping_monitor",
            "mapping_assigned_at",
            "dimensions",
            "mapping_layout",
            "mapping_station_placement",
        )
    )


def active_bench_assignment_mapping_rows(*, bench_ids=(), equipment_ids=(), station_ids=(), room_ids=()):
    queryset = EquipmentAssignment.objects.filter(
        unassigned_at__isnull=True,
        bench__deleted_at__isnull=True,
        equipment__deleted_at__isnull=True,
    )
    if bench_ids:
        queryset = queryset.filter(bench_id__in=bench_ids)
    elif equipment_ids:
        queryset = queryset.filter(equipment_id__in=equipment_ids)
    elif station_ids:
        queryset = queryset.filter(
            bench__setup_location_id__in=station_ids,
            bench__setup_location__deleted_at__isnull=True,
        )
    elif room_ids:
        queryset = queryset.filter(
            bench__setup_location__room_id__in=room_ids,
            bench__setup_location__deleted_at__isnull=True,
        )
    else:
        return queryset.none().values("id", "bench_id", "equipment_id", "role", "position", "monitor", "assigned_at")
    return queryset.order_by("pk").values(
        "id", "bench_id", "equipment_id", "role", "position", "monitor", "assigned_at"
    )


def bench_assignment_subquery(*, category_id=None, search=None) -> QuerySet:
    """Active placements of live units on the outer bench (``OuterRef("pk")``), for ``Exists`` / count annotations.

    ``category_id`` keeps units of one equipment category; ``search`` matches the unit's SKU or name.
    """
    queryset = EquipmentAssignment.objects.filter(
        bench_id=OuterRef("pk"), unassigned_at__isnull=True, equipment__deleted_at__isnull=True
    )
    if category_id is not None:
        queryset = queryset.filter(equipment__kind__category_id=category_id)
    if search:
        queryset = queryset.filter(text_search_q(search, ("equipment__sku", "equipment__name")))
    return queryset


def bench_computers(*, bench_ids) -> dict[int, list[dict[str, Any]]]:
    """The computers on each bench now: units of a monitored category, with their hostname. One query.

    Returns ``{bench_id: [{"id", "sku", "name", "hostname"}]}`` ordered by placement position, then name.
    """
    rows = (
        EquipmentAssignment.objects.filter(
            bench_id__in=list(bench_ids),
            unassigned_at__isnull=True,
            equipment__deleted_at__isnull=True,
            equipment__kind__category__monitored=True,
        )
        .order_by("bench_id", "position", "equipment__name", "equipment_id")
        .values(
            "bench_id", "equipment_id", "equipment__sku", "equipment__name", "equipment__computing_profile__hostname"
        )
    )
    computers: dict[int, list[dict[str, Any]]] = {}
    for row in rows:
        computers.setdefault(row["bench_id"], []).append(
            {
                "id": row["equipment_id"],
                "sku": row["equipment__sku"],
                "name": row["equipment__name"],
                "hostname": row["equipment__computing_profile__hostname"] or "",
            }
        )
    return computers


# Typed foreign keys and the computing profile read by the equipment collection (step 6).
TYPED_JOINS = (
    "material",
    "size",
    "resolution",
    "protocol",
    "customer",
    "computing_profile__technical_user",
    "activity",
)
TYPED_PREFETCHES = ("interfaces", "characteristics")


def equipment_queryset() -> QuerySet[Equipment]:
    """List and detail projection of the single equipment collection.

    ``list_equipment`` plus the typed references, the computing profile and its activity (one
    joined query) and two prefetches for interfaces and characteristics.
    """
    return with_last_audit(list_equipment().select_related(*TYPED_JOINS).prefetch_related(*TYPED_PREFETCHES))


def equipment_form_reference_data(*, category_id: int | None = None) -> dict[str, QuerySet]:
    """Reference rows for the create and edit form, narrowed to one category when given."""
    kinds = EquipmentKind.objects.filter(active=True, category__active=True).select_related("category")
    categories = EquipmentCategory.objects.filter(active=True)
    manufacturers = EquipmentManufacturer.objects.filter(active=True)
    product_models = EquipmentProductModel.objects.filter(
        active=True, manufacturer__active=True, equipment_type__active=True, equipment_type__kind__active=True
    )
    if category_id is not None:
        categories = categories.filter(pk=category_id)
        kinds = kinds.filter(category_id=category_id)
        manufacturers = manufacturers.filter(categories__in=categories).distinct()
        product_models = product_models.filter(
            manufacturer__categories__in=categories, equipment_type__kind__in=kinds
        ).distinct()
    from core.labs.models.resource.equipment import (
        DisplayResolution,
        DisplaySize,
        EquipmentInterface,
        Material,
        NetworkingProtocol,
        SampleCharacteristic,
        SampleCustomer,
        TechnicalUser,
    )

    return {
        "categories": categories,
        "kinds": kinds,
        "types": EquipmentType.objects.filter(active=True, kind__active=True, kind__in=kinds),
        "manufacturers": manufacturers,
        "product_models": product_models,
        "groups": Group.objects.filter(active=True),
        "owners": get_user_model().objects.filter(is_active=True).order_by("username", "pk"),
        "materials": Material.objects.all(),
        "sizes": DisplaySize.objects.all(),
        "resolutions": DisplayResolution.objects.all(),
        "protocols": NetworkingProtocol.objects.all(),
        "customers": SampleCustomer.objects.all(),
        "interfaces": EquipmentInterface.objects.all(),
        "characteristics": SampleCharacteristic.objects.all(),
        "technical_users": TechnicalUser.objects.all(),
    }


def list_equipment_options(
    *,
    assignable: bool | None = None,
    category_id: int | None = None,
    category: str | int | None = None,
    kind_id: int | None = None,
    kind: str | int | None = None,
    type_id: int | None = None,
    equipment_type: int | None = None,
    manufacturer_id: int | None = None,
    manufacturer: int | None = None,
    lifecycle_state: str | None = None,
    status: str | None = None,
    assigned: bool | None = None,
    q: str | None = None,
    search: str | None = None,
    include_ids: Any = None,
    actor: Any = None,
) -> QuerySet[Equipment]:
    """Return equipment options for selectors, projecting only id, sku, and name.

    Reserved for selector data: GET /api/<resource>/options/.
    Ordered stably by name. Uses Exists(...) for has/has-not filters.
    """
    queryset = Equipment.objects.filter(deleted_at__isnull=True)

    active_assignment = EquipmentAssignment.objects.filter(
        equipment_id=OuterRef("pk"),
        unassigned_at__isnull=True,
    )

    cat_val = category_id if category_id is not None else category
    kind_val = kind_id if kind_id is not None else kind
    type_val = type_id if type_id is not None else equipment_type
    mfr_val = manufacturer_id if manufacturer_id is not None else manufacturer
    search_val = q or search

    cond = Q(deleted_at__isnull=True)

    if cat_val:
        category_filter = (
            Q(kind__category_id=cat_val)
            if isinstance(cat_val, int) or str(cat_val).isdigit()
            else Q(kind__category__name__iexact=cat_val)
        )
        cond &= category_filter

    if kind_val:
        kind_filter = (
            Q(kind_id=kind_val) if isinstance(kind_val, int) or str(kind_val).isdigit() else Q(kind__key=kind_val)
        )
        cond &= kind_filter

    if type_val:
        cond &= Q(type_id=type_val)

    if mfr_val:
        cond &= Q(manufacturer_id=mfr_val)

    # Has / has-not filter using Exists(...)
    if assigned is not None:
        if assigned:
            cond &= Q(Exists(active_assignment))
        else:
            cond &= ~Q(Exists(active_assignment))

    # Assignable: available right now (in service, operational, not on a bench, calibrated).
    if assignable is not None or status:
        queryset = with_display_status(queryset)
    if assignable is not None:
        available = Q(display_status=EquipmentDisplayStatus.AVAILABLE)
        cond &= available if assignable else ~available

    if status:
        cond &= Q(display_status=status)

    if lifecycle_state:
        cond &= Q(lifecycle_state=lifecycle_state)

    if search_val:
        cond &= text_search_q(search_val, EQUIPMENT_SEARCH_FIELDS)

    query_filter = cond
    if include_ids:
        query_filter |= Q(pk__in=include_ids, deleted_at__isnull=True)

    return queryset.filter(query_filter).only("id", "sku", "name").order_by("name", "id")


def get_active_equipment_assignment(*, equipment_id: int) -> EquipmentAssignment:
    """Return the active bench assignment for an equipment record."""
    return EquipmentAssignment.objects.select_related("equipment", "bench").get(
        equipment_id=equipment_id, unassigned_at__isnull=True
    )


def active_equipment_bench_assignment(*, equipment_id: int) -> ActiveEquipmentBenchAssignment | None:
    """Return the active equipment-to-live-bench binding as an immutable projection."""
    row = (
        EquipmentAssignment.objects.filter(
            equipment_id=equipment_id,
            unassigned_at__isnull=True,
            equipment__deleted_at__isnull=True,
            bench__deleted_at__isnull=True,
        )
        .values("equipment_id", "bench_id")
        .first()
    )
    if row is None:
        return None
    return ActiveEquipmentBenchAssignment(equipment_id=row["equipment_id"], bench_id=row["bench_id"])


def lock_active_equipment_bench_assignment(*, equipment_id: int) -> ActiveEquipmentBenchAssignment | None:
    """Lock the equipment row and project its current active bench assignment.

    All equipment assignment writers lock Equipment before changing EquipmentAssignment. Holding
    this owner-row lock through the caller's transaction therefore prevents the binding changing
    between authorization and the caller's write.

    Must run inside the caller's transaction: opening one here would commit and release the
    lock on return. ``select_for_update`` raises TransactionManagementError in autocommit mode.
    """
    equipment = Equipment.objects.select_for_update().filter(pk=equipment_id, deleted_at__isnull=True).first()
    if equipment is None:
        return None
    assignment = (
        EquipmentAssignment.objects.filter(
            equipment_id=equipment.pk,
            unassigned_at__isnull=True,
            bench__deleted_at__isnull=True,
        )
        .values("equipment_id", "bench_id")
        .first()
    )
    if assignment is None:
        return None
    return ActiveEquipmentBenchAssignment(
        equipment_id=assignment["equipment_id"],
        bench_id=assignment["bench_id"],
    )


def active_bench_ids(*, equipment_ids) -> dict[int, int]:
    """Bench of each live equipment item with an open assignment to a live bench, in one query.

    Unassigned equipment is absent: it has no physical placement (telemetry rejects it).
    """
    return dict(
        EquipmentAssignment.objects.filter(
            equipment_id__in=equipment_ids,
            unassigned_at__isnull=True,
            bench__isnull=False,
            bench__deleted_at__isnull=True,
            equipment__deleted_at__isnull=True,
        ).values_list("equipment_id", "bench_id")
    )
