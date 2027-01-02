"""Read-only query selectors for the laboratory dashboard feature."""

from __future__ import annotations

from typing import Any

from django.db.models import (
    BooleanField,
    Count,
    Exists,
    OuterRef,
    Prefetch,
    Q,
    QuerySet,
    Value,
)
from django.utils import timezone

from core.common.queries.text_search import text_search_q
from core.labs.features.equipment.public import annotate_effective_activity_status, computing_equipment
from core.labs.models import (
    Bench,
    BenchBooking,
    BenchFavorite,
    BookingStatus,
    ComputingActivityStatus,
    ComputingProfile,
    Equipment,
    LicenseAssignment,
    ResourceCondition,
    ResourceLifecycleStatus,
)
from core.labs.models.resource.base.downtime import condition_expression
from core.labs.models.resource.equipment.assignment import EquipmentAssignment

from ..exceptions import DashboardResourceNotFound


def list_dashboard_benches(
    actor: Any = None,
    *,
    search: str | None = None,
    bench_group: int | None = None,
    lifecycle_status: str | None = None,
    condition: str | None = None,
    activity_status: str | None = None,
    is_booked: bool | None = None,
    is_favorite: bool | None = None,
    location: int | None = None,
    has_computing: bool | None = None,
    is_mapped: bool | None = None,
) -> QuerySet[Bench]:
    """Retrieve an optimized queryset of active benches for the dashboard view.

    Prefetches active bookings and computing equipment/activity states to eliminate
    N+1 database roundtrips during serialization.
    """
    now = timezone.now()

    active_bookings_prefetch = Prefetch(
        "bookings",
        queryset=BenchBooking.objects.filter(
            starts_at__lte=now,
            ends_at__gte=now,
            status__in=[BookingStatus.RESERVED, BookingStatus.IN_PROGRESS],
        ).select_related("creator"),
        to_attr="_active_bookings",
    )

    active_assignments_prefetch = Prefetch(
        "equipment_assignments",
        queryset=EquipmentAssignment.objects.filter(
            unassigned_at__isnull=True,
            equipment__deleted_at__isnull=True,
        ).select_related(
            "equipment",
            "equipment__kind__category",
            "equipment__computing_profile",
            "equipment__activity",
        ).annotate(
            equipment_condition=condition_expression(Equipment, outer_ref="equipment_id"),
        ).prefetch_related(
            Prefetch(
                "equipment__license_assignments",
                queryset=LicenseAssignment.objects.filter(
                    unassigned_at__isnull=True,
                    license__deleted_at__isnull=True,
                ).select_related("license"),
                to_attr="_active_license_assignments",
            )
        ).order_by("position", "pk"),
        to_attr="_active_equipment_assignments",
    )

    queryset = (
        Bench.objects.filter(deleted_at__isnull=True)
        .select_related(
            "type",
            "bench_group",
            "owner",
            "station_slot",
            "setup_location",
            "setup_location__room__building",
            "setup_location__room__city",
            "setup_location__room__country",
        )
        .prefetch_related(active_bookings_prefetch, active_assignments_prefetch)
    )
    queryset = queryset.annotate(condition=condition_expression(Bench))

    if actor is not None and getattr(actor, "is_authenticated", False):
        queryset = queryset.annotate(
            is_favorite=Exists(BenchFavorite.objects.filter(user=actor, bench_id=OuterRef("pk")))
        )
    else:
        queryset = queryset.annotate(is_favorite=Value(False, output_field=BooleanField()))

    queryset = queryset.annotate(
        equipment_count=Count(
            "equipment_assignments",
            filter=Q(
                equipment_assignments__unassigned_at__isnull=True,
                equipment_assignments__equipment__deleted_at__isnull=True,
            ),
            distinct=True,
        )
    )

    has_joins_for_filter = False

    if bench_group is not None:
        queryset = queryset.filter(bench_group_id=bench_group)

    if lifecycle_status is not None:
        queryset = queryset.filter(lifecycle_status=lifecycle_status)

    if condition is not None:
        queryset = queryset.filter(condition=condition)

    if location is not None:
        queryset = queryset.filter(
            Q(setup_location_id=location) | Q(setup_location__room_id=location)
        )

    if is_favorite is not None:
        if actor is not None and getattr(actor, "is_authenticated", False):
            bookmarks = BenchFavorite.objects.filter(user=actor, bench_id=OuterRef("pk"))
            queryset = queryset.filter(Exists(bookmarks) if is_favorite else ~Exists(bookmarks))
        elif is_favorite:
            return queryset.none()

    if is_booked is not None:
        active_booking_subquery = BenchBooking.objects.filter(
            bench_id=OuterRef("pk"),
            starts_at__lte=now,
            ends_at__gte=now,
            status__in=[BookingStatus.RESERVED, BookingStatus.IN_PROGRESS],
        )
        queryset = queryset.filter(
            Exists(active_booking_subquery) if is_booked else ~Exists(active_booking_subquery)
        )

    if has_computing is not None:
        computing_subquery = EquipmentAssignment.objects.filter(
            bench_id=OuterRef("pk"),
            unassigned_at__isnull=True,
            equipment__deleted_at__isnull=True,
            equipment__computing_profile__isnull=False,
        )
        queryset = queryset.filter(
            Exists(computing_subquery) if has_computing else ~Exists(computing_subquery)
        )

    if is_mapped is not None:
        mapping_condition = (
            Q(setup_location__isnull=False, setup_location__deleted_at__isnull=True)
            | Q(station_slot__isnull=False)
        )
        queryset = queryset.filter(mapping_condition if is_mapped else ~mapping_condition)

    if activity_status is not None:
        # The effective status, as the list shows it: ``maintaining`` follows Downtime, a computer that has never
        # reported is ``offline``, every other value is what the agent reported.
        queryset = queryset.filter(
            Exists(
                annotate_effective_activity_status(
                    computing_equipment().filter(
                        bench_assignments__bench_id=OuterRef("pk"),
                        bench_assignments__unassigned_at__isnull=True,
                    )
                ).filter(effective_status=activity_status)
            )
        )

    if search:
        has_joins_for_filter = True
        queryset = queryset.filter(
            text_search_q(
                search,
                (
                    "name",
                    "sku",
                    "description",
                    "bench_group__name",
                    "setup_location__name",
                    "setup_location__room__name",
                ),
                also=lambda token: (
                    text_search_q(
                        token,
                        (
                            "equipment_assignments__equipment__computing_profile__ip_address",
                            "equipment_assignments__equipment__activity__remote_user",
                        ),
                    )
                    & Q(equipment_assignments__unassigned_at__isnull=True)
                ),
            )
        )


    if has_joins_for_filter:
        queryset = queryset.distinct()

    return queryset.order_by("name", "id")


def _benches_with_computing() -> QuerySet[Bench]:
    """Live benches with a computing unit placed on them: the benches the dashboard lists and people can book."""
    computing_subquery = EquipmentAssignment.objects.filter(
        bench_id=OuterRef("pk"),
        unassigned_at__isnull=True,
        equipment__deleted_at__isnull=True,
        equipment__computing_profile__isnull=False,
    )
    return Bench.objects.filter(Exists(computing_subquery), deleted_at__isnull=True)


def get_dashboard_summary(actor: Any = None) -> dict[str, Any]:
    """Calculate aggregate dashboard statistics across benches with computing assets (the ones the list shows)."""
    now = timezone.now()

    benches = _benches_with_computing()
    total_benches = benches.count()

    active_bookings_count = BenchBooking.objects.filter(
        starts_at__lte=now,
        ends_at__gte=now,
        status__in=[BookingStatus.RESERVED, BookingStatus.IN_PROGRESS],
        bench__in=benches,
    ).count()

    favorited_benches_count = 0
    if actor is not None and getattr(actor, "is_authenticated", False):
        favorited_benches_count = BenchFavorite.objects.filter(
            user=actor,
            bench__in=benches,
        ).count()

    lifecycle_distribution = dict.fromkeys(ResourceLifecycleStatus.values, 0)
    lifecycle_distribution.update(
        benches.values("lifecycle_status").annotate(total=Count("id")).values_list("lifecycle_status", "total")
    )

    condition_distribution = dict.fromkeys(ResourceCondition.values, 0)
    condition_distribution.update(
        benches.annotate(condition=condition_expression(Bench))
        .values("condition")
        .annotate(total=Count("id"))
        .values_list("condition", "total")
    )

    activity_distribution: dict[str, int] = {
        choice[0]: 0 for choice in ComputingActivityStatus.choices
    }
    activity_rows = (
        annotate_effective_activity_status(
            computing_equipment().filter(
                bench_assignments__unassigned_at__isnull=True,
                bench_assignments__bench__isnull=False,
                bench_assignments__bench__deleted_at__isnull=True,
            )
        )
        .values("effective_status")
        .annotate(total=Count("id"), benches=Count("bench_assignments__bench_id", distinct=True))
    )
    # Benches, not computers: a bench with computers in two statuses counts under both, as the filter lists it.
    bench_activity_distribution = dict.fromkeys(activity_distribution, 0)
    for row in activity_rows:
        activity_key = row["effective_status"]
        if activity_key in activity_distribution:
            activity_distribution[activity_key] = row["total"]
            bench_activity_distribution[activity_key] = row["benches"]

    utilization_rate = (
        round((active_bookings_count / total_benches) * 100.0, 2)
        if total_benches > 0
        else 0.0
    )

    return {
        "total_benches": total_benches,
        "active_bookings_count": active_bookings_count,
        "favorited_benches_count": favorited_benches_count,
        "lifecycle_distribution": lifecycle_distribution,
        "condition_distribution": condition_distribution,
        "activity_distribution": activity_distribution,
        "bench_activity_distribution": bench_activity_distribution,
        "utilization_rate": utilization_rate,
    }


def get_dashboard_bench_detail(bench_id: int, actor: Any = None) -> Bench:
    """Retrieve detailed operational state for a single bench."""
    now = timezone.now()

    active_bookings_prefetch = Prefetch(
        "bookings",
        queryset=BenchBooking.objects.filter(
            starts_at__lte=now,
            ends_at__gte=now,
            status__in=[BookingStatus.RESERVED, BookingStatus.IN_PROGRESS],
        ).select_related("creator"),
        to_attr="_active_bookings",
    )

    upcoming_bookings_prefetch = Prefetch(
        "bookings",
        queryset=BenchBooking.objects.filter(
            ends_at__gte=now,
            status__in=[BookingStatus.RESERVED, BookingStatus.IN_PROGRESS],
        ).select_related("creator").order_by("starts_at")[:10],
        to_attr="_upcoming_bookings",
    )

    active_assignments_prefetch = Prefetch(
        "equipment_assignments",
        queryset=EquipmentAssignment.objects.filter(
            unassigned_at__isnull=True,
            equipment__deleted_at__isnull=True,
        ).select_related(
            "equipment",
            "equipment__kind__category",
            "equipment__kind",
            "equipment__type",
            "equipment__computing_profile",
            "equipment__activity",
        ).annotate(
            equipment_condition=condition_expression(Equipment, outer_ref="equipment_id"),
        ).prefetch_related(
            Prefetch(
                "equipment__license_assignments",
                queryset=LicenseAssignment.objects.filter(
                    unassigned_at__isnull=True,
                    license__deleted_at__isnull=True,
                ).select_related("license"),
                to_attr="_active_license_assignments",
            )
        ).order_by("position", "pk"),
        to_attr="_active_equipment_assignments",
    )

    queryset = (
        Bench.objects.filter(pk=bench_id, deleted_at__isnull=True)
        .select_related(
            "type",
            "bench_group",
            "owner",
            "station_slot",
            "setup_location",
            "setup_location__room__building",
            "setup_location__room__city",
            "setup_location__room__country",
        )
        .prefetch_related(
            active_bookings_prefetch,
            upcoming_bookings_prefetch,
            active_assignments_prefetch,
        )
    )
    queryset = queryset.annotate(condition=condition_expression(Bench))

    if actor is not None and getattr(actor, "is_authenticated", False):
        queryset = queryset.annotate(
            is_favorite=Exists(BenchFavorite.objects.filter(user=actor, bench_id=OuterRef("pk")))
        )
    else:
        queryset = queryset.annotate(is_favorite=Value(False, output_field=BooleanField()))

    bench = queryset.first()
    if bench is None:
        raise DashboardResourceNotFound(f"Bench with ID {bench_id} does not exist.")

    return bench


def get_dashboard_computer_profile(*, equipment_id: int) -> ComputingProfile:
    """The computing profile of a computer the bench list shows, with what its .rdp file needs (one query).

    Any other unit is not found: one that is deleted, on no bench or on a deleted bench. The list is what
    dashboard readers may see; the equipment register itself is for lab operators.
    """
    unit = (
        computing_equipment()
        .filter(
            Exists(
                EquipmentAssignment.objects.filter(
                    equipment_id=OuterRef("pk"), unassigned_at__isnull=True, bench__deleted_at__isnull=True
                )
            ),
            pk=equipment_id,
        )
        .select_related("computing_profile__technical_user")
        .first()
    )
    if unit is None:
        raise DashboardResourceNotFound(f"Computer with ID {equipment_id} does not exist.")
    return unit.computing_profile


__all__ = (
    "get_dashboard_bench_detail",
    "get_dashboard_computer_profile",
    "get_dashboard_summary",
    "list_dashboard_benches",
)
