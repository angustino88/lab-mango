"""Equipment that can be set up on a bench: one read for the bench setup screen and the chatbot.

A unit is a candidate when ``assign_equipment`` would accept it right now (the hard rules): it is not
deleted, it is in service, its category is placeable on a bench, it is not on loan and it is not on a bench.
``readiness="ready"`` (the default) also drops units with a soft problem: broken, in maintenance,
calibration overdue, or held by an upcoming equipment reservation. ``readiness="all"`` keeps them, and the
API reports each problem as a warning.

Units are ordered by how close they rest to the bench (same station, same room, elsewhere, unknown), then
by name, so the first page is the most practical choice.
"""

from __future__ import annotations

from typing import Literal

from django.db.models import (
    Case,
    IntegerField,
    Min,
    OuterRef,
    Q,
    QuerySet,
    Subquery,
    Value,
    When,
)
from django.db.models.functions import Coalesce, Now

from core.common.queries.text_search import text_search_q
from core.labs.models import (
    EquipmentBooking,
    EquipmentDisplayStatus,
    EquipmentLifecycleState,
    EquipmentLoan,
)
from core.labs.models.resource.equipment.assignment import EquipmentAssignment
from core.labs.models.resource.equipment.equipment import Equipment

from .equipment import EQUIPMENT_SEARCH_FIELDS, with_display_status

Readiness = Literal["ready", "all"]
Near = Literal["station", "room"]

# Proximity ranks; the API maps them to values.
SAME_STATION, SAME_ROOM, ELSEWHERE, UNKNOWN = 0, 1, 2, 3
PROXIMITY_VALUES = {SAME_STATION: "same_station", SAME_ROOM: "same_room", ELSEWHERE: "elsewhere", UNKNOWN: "unknown"}

# Display statuses a candidate may have: the hard rules already exclude on order, transferred, retired,
# lost (lifecycle), borrowed (loan) and in use (bench).
SOFT_PROBLEM_STATUSES = (
    EquipmentDisplayStatus.BROKEN,
    EquipmentDisplayStatus.MAINTENANCE,
    EquipmentDisplayStatus.CALIBRATION_OVERDUE,
)


def _resting_placement() -> QuerySet[EquipmentAssignment]:
    """The unit's open placement that is not on a bench: at a station, in a room or at a noted place."""
    return EquipmentAssignment.all_placements.filter(
        equipment_id=OuterRef("pk"), unassigned_at__isnull=True, bench__isnull=True
    ).order_by("-assigned_at", "-pk")


def list_bench_equipment_candidates(
    *,
    station_id: int | None,
    room_id: int | None,
    readiness: Readiness = "ready",
    near: Near | None = None,
    q: str | None = None,
    category: list[int] | None = None,
    kind: list[int] | None = None,
    type: list[int] | None = None,
    manufacturer: list[int] | None = None,
    product_model_id: list[int] | None = None,
    ready_first: bool = False,
) -> QuerySet[Equipment]:
    """Candidates for a bench set up at ``station_id`` in ``room_id`` (both None for an unplaced bench).

    Annotates ``display_status``, ``reservation_starts_at`` (start of the earliest reservation that has not ended),
    ``has_problem`` (0 or 1), ``resting_station_id``/``_name``, ``resting_room_id``/``_name``, ``resting_note`` and ``proximity``. A fixed number of queries
    for the page: one for the rows, plus the related rows selected with them.
    """
    # NOT IN over the (non-null) equipment ids, not NOT EXISTS: Postgres hashes the subquery once. With NOT EXISTS
    # it underestimates the rows left by the status filters and picks a nested-loop anti join that compares every
    # candidate with every open assignment (about 2 million comparisons, 150+ ms, for 3,000 units).
    open_loan = EquipmentLoan.objects.filter(returned_at__isnull=True).values("equipment_id")
    on_bench = EquipmentAssignment.objects.filter(unassigned_at__isnull=True).values("equipment_id")
    resting = _resting_placement()

    queryset = (
        Equipment.objects.filter(
            deleted_at__isnull=True,
            lifecycle_state=EquipmentLifecycleState.IN_SERVICE,
            kind__category__placeable_on_bench=True,
        )
        .exclude(pk__in=open_loan)
        .exclude(pk__in=on_bench)
    )

    if q:
        queryset = queryset.filter(text_search_q(q, EQUIPMENT_SEARCH_FIELDS))
    for field, values in (
        ("kind__category_id", category),
        ("kind_id", kind),
        ("type_id", type),
        ("manufacturer_id", manufacturer),
        ("product_model_id", product_model_id),
    ):
        if values:
            queryset = queryset.filter(**{f"{field}__in": values})

    queryset = with_display_status(queryset).annotate(
        reservation_starts_at=Subquery(
            EquipmentBooking.objects.filter(equipment_id=OuterRef("pk"), status="reserved", ends_at__gt=Now())
            .values("equipment_id")
            .annotate(first=Min("starts_at"))
            .values("first")[:1]
        ),
        resting_station_id=Subquery(resting.values("station_id")[:1]),
        resting_station_name=Subquery(resting.values("station__name")[:1]),
        resting_room_id=Coalesce(
            Subquery(resting.values("room_id")[:1]),
            Subquery(resting.values("station__room_id")[:1]),
        ),
        resting_room_name=Coalesce(
            Subquery(resting.values("room__name")[:1]),
            Subquery(resting.values("station__room__name")[:1]),
        ),
        resting_note=Subquery(resting.values("location_note")[:1]),
    )

    queryset = queryset.annotate(
        has_problem=Case(
            When(
                Q(display_status=EquipmentDisplayStatus.AVAILABLE, reservation_starts_at__isnull=True), then=Value(0)
            ),
            default=Value(1),
            output_field=IntegerField(),
        )
    )
    if readiness == "ready":
        queryset = queryset.filter(has_problem=0)

    station_match = Q(resting_station_id=station_id) if station_id is not None else Q(pk__in=[])
    room_match = Q(resting_room_id=room_id) if room_id is not None else Q(pk__in=[])
    queryset = queryset.annotate(
        proximity=Case(
            When(station_match, then=Value(SAME_STATION)),
            When(room_match, then=Value(SAME_ROOM)),
            When(Q(resting_station_id__isnull=False) | Q(resting_room_id__isnull=False), then=Value(ELSEWHERE)),
            default=Value(UNKNOWN),
            output_field=IntegerField(),
        )
    )
    if near == "station":
        queryset = queryset.filter(proximity=SAME_STATION)
    elif near == "room":
        queryset = queryset.filter(proximity__lte=SAME_ROOM)

    return queryset.select_related("kind", "kind__category", "type", "manufacturer", "product_model").order_by(
        "proximity", "name", "pk"
    )


__all__ = (
    "PROXIMITY_VALUES",
    "SOFT_PROBLEM_STATUSES",
    "list_bench_equipment_candidates",
)
