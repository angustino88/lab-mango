"""Read-only queries for the live activity of computing equipment."""

from collections.abc import Sequence
from datetime import datetime, timedelta
from typing import Any

from django.db.models import Case, CharField, F, OuterRef, QuerySet, Subquery, Value, When
from django.db.models.functions import Coalesce

from core.labs.models import (
    Bench,
    ComputingActivity,
    ComputingActivityStatus,
    Equipment,
    EquipmentAssignment,
    ResourceCondition,
)
from core.labs.models.resource.base.downtime import condition_expression


def computing_equipment() -> QuerySet[Equipment]:
    """Active units that carry a computing profile (category ``monitored``)."""
    return Equipment.objects.filter(deleted_at__isnull=True, computing_profile__isnull=False)


def effective_activity_status(stored: str | None, *conditions: str | None) -> str:
    """The activity status readers see: ``maintaining`` while Downtime says so, else the stored status.

    ``maintaining`` is never reported by the agent. It follows the ``in_maintenance`` condition, which is
    computed from the Downtime windows of the computer and of the bench it sits on. Pass every condition
    that applies; any one of them in maintenance wins (a computer being serviced may well be offline).
    """
    if any(condition == ResourceCondition.IN_MAINTENANCE for condition in conditions):
        return ComputingActivityStatus.MAINTAINING.value
    return stored or ComputingActivityStatus.OFFLINE.value


def annotate_effective_activity_status(queryset: QuerySet[Equipment]) -> QuerySet[Equipment]:
    """Annotate ``effective_status`` (see ``effective_activity_status``) on a queryset of computers.

    It starts from the computer, not from its activity row: a computer that has never reported has no row and
    counts as offline, as in ``effective_activity_status``. The bench is the one the computer is actively assigned to.
    Correlated subqueries and one one-to-one join, so no row is multiplied.
    """
    return queryset.annotate(
        _assigned_bench_id=Subquery(
            EquipmentAssignment.objects.filter(
                equipment_id=OuterRef("pk"), unassigned_at__isnull=True
            ).values("bench_id")[:1]
        ),
    ).annotate(
        _equipment_condition=condition_expression(Equipment),
        _bench_condition=condition_expression(Bench, outer_ref="_assigned_bench_id"),
    ).annotate(
        effective_status=Case(
            When(
                _equipment_condition=ResourceCondition.IN_MAINTENANCE,
                then=Value(ComputingActivityStatus.MAINTAINING.value),
            ),
            When(
                _bench_condition=ResourceCondition.IN_MAINTENANCE,
                then=Value(ComputingActivityStatus.MAINTAINING.value),
            ),
            default=Coalesce(F("activity__status"), Value(ComputingActivityStatus.OFFLINE.value)),
            output_field=CharField(),
        )
    )


def get_computing_activity(equipment_id: int) -> ComputingActivity:
    """Return the activity of an active computing equipment record.

    A computer that has not reported yet has no row; an unsaved offline default is returned so
    readers get a stable shape without a write on GET. Raises ``Equipment.DoesNotExist``
    for a missing or soft-deleted computer.
    """
    computing = computing_equipment().select_related("activity").get(pk=equipment_id)
    try:
        return computing.activity
    except ComputingActivity.DoesNotExist:
        return ComputingActivity(computing=computing)


def computing_activity_projection(
    *, equipment_ids: Sequence[int], evaluated_at: datetime
) -> dict[int, dict[str, Any]]:
    """Batch safe live-state facts, without fetching remote identity or telemetry.

    Only units with a computing profile appear in the result. Missing activity is an
    offline read default, never persisted. Freshness does not change stored status. ``maintaining`` is
    derived from Downtime (``effective_activity_status``), not read from the agent.
    """
    rows = (
        computing_equipment()
        .filter(pk__in=equipment_ids)
        .annotate(
            _assigned_bench_id=Subquery(
                EquipmentAssignment.objects.filter(
                    equipment_id=OuterRef("pk"), unassigned_at__isnull=True
                ).values("bench_id")[:1]
            )
        )
        .annotate(
            _equipment_condition=condition_expression(Equipment),
            _bench_condition=condition_expression(Bench, outer_ref="_assigned_bench_id"),
        )
        .values(
            "pk",
            "activity__status",
            "activity__last_agent_report_at",
            "_equipment_condition",
            "_bench_condition",
        )
    )
    cutoff = evaluated_at - timedelta(minutes=10)
    result = {}
    for row in rows:
        status = effective_activity_status(
            row["activity__status"], row["_equipment_condition"], row["_bench_condition"]
        )
        heartbeat = row["activity__last_agent_report_at"]
        result[row["pk"]] = {
            "status": {"value": status, "label": str(ComputingActivityStatus(status).label)},
            "last_agent_report_at": heartbeat,
            "is_stale": heartbeat < cutoff if heartbeat is not None else None,
        }
    return result


__all__ = (
    "annotate_effective_activity_status",
    "computing_activity_projection",
    "effective_activity_status",
    "computing_equipment",
    "get_computing_activity",
)
