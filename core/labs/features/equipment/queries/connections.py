"""Read-only connection queries: what is connected to what on a bench, or to one unit."""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
from typing import Any

from django.db.models import F, Prefetch, Q, QuerySet, Value

from core.labs.models.resource.bench.bench import Bench
from core.labs.models.resource.equipment.assignment import EquipmentAssignment
from core.labs.models.resource.equipment.connection import EquipmentConnection
from core.labs.models.resource.equipment.equipment import Equipment

from .equipment import ACTIVE_PLACEMENT_ATTR, with_active_placement

# More than any real bench; a longer answer is cut and says so (``is_truncated``).
BENCH_CONNECTIONS_CAP = 200

_LIVE_UNITS = Q(source__deleted_at__isnull=True, target__deleted_at__isnull=True)


@dataclass(frozen=True, slots=True)
class BenchConnections:
    """Units of the diagram (``equipment`` carries ``active_placements`` and ``other_benches``) and its lines."""

    bench: Bench
    equipment: list[Equipment]
    connections: list[EquipmentConnection]
    is_truncated: bool


def placement_of(unit: Any) -> EquipmentAssignment | None:
    """The prefetched active placement of a unit from this module; no query."""
    placements = getattr(unit, ACTIVE_PLACEMENT_ATTR, ())
    return placements[0] if placements else None


def _connection_rows() -> QuerySet[EquipmentConnection]:
    return EquipmentConnection.objects.select_related("source", "target")


def _on_bench(end: str, bench_id: int) -> Q:
    return Q(
        **{
            f"{end}__in": EquipmentAssignment.objects.filter(bench_id=bench_id, unassigned_at__isnull=True).values(
                "equipment_id"
            )
        }
    )


def bench_connections(*, bench_id: int) -> BenchConnections:
    """Every unit on the bench, and every active connection with an end on it. 7 queries, whatever the size.

    A unit that stands elsewhere but is connected to one on this bench is included. Raises ``Bench.DoesNotExist``.
    """
    bench = Bench.objects.only("pk", "name").get(pk=bench_id, deleted_at__isnull=True)
    cap = BENCH_CONNECTIONS_CAP
    connections = list(
        _connection_rows()
        .filter(_LIVE_UNITS, _on_bench("source", bench_id) | _on_bench("target", bench_id))
        .filter(disconnected_at__isnull=True)
        .order_by("source__name", "source_id", "target__name", "target_id", "pk")[: cap + 1]
    )
    on_bench = list(
        EquipmentAssignment.objects.filter(
            bench_id=bench_id, unassigned_at__isnull=True, equipment__deleted_at__isnull=True
        )
        .order_by("position", "pk")
        .values_list("equipment_id", flat=True)[: cap + 1]
    )
    is_truncated = len(connections) > cap or len(on_bench) > cap
    connections, on_bench = connections[:cap], on_bench[:cap]
    connected = [pk for row in connections for pk in (row.source_id, row.target_id)]
    order = {pk: index for index, pk in enumerate(dict.fromkeys([*on_bench, *connected]))}
    units = sorted(
        with_active_placement(Equipment.objects.filter(pk__in=order).select_related("kind", "kind__category")),
        key=lambda unit: order[unit.pk],
    )
    benches = _benches_connected_to(order, except_bench_id=bench_id)
    for unit in units:
        unit.other_benches = benches[unit.pk]
    return BenchConnections(bench=bench, equipment=units, connections=connections, is_truncated=is_truncated)


def _benches_connected_to(unit_ids: Any, *, except_bench_id: int) -> dict[int, list[dict[str, Any]]]:
    """Per unit, the other benches with a unit connected to it ("also used by"). 2 queries."""
    found: dict[int, dict[int, str]] = defaultdict(dict)
    for lookup, unit_end in (("connections_in", "source"), ("connections_out", "target")):
        rows = (
            EquipmentAssignment.objects.filter(
                unassigned_at__isnull=True,
                equipment__deleted_at__isnull=True,
                **{
                    f"equipment__{lookup}__disconnected_at__isnull": True,
                    f"equipment__{lookup}__{unit_end}__in": list(unit_ids),
                },
            )
            .exclude(bench_id=except_bench_id)
            .order_by()
            .values_list(f"equipment__{lookup}__{unit_end}_id", "bench_id", "bench__name")
            .distinct()
        )
        for unit_id, bench_id, name in rows:
            found[unit_id][bench_id] = name
    result: dict[int, list[dict[str, Any]]] = defaultdict(list)
    for unit_id, names in found.items():
        result[unit_id] = [
            {"id": pk, "name": name} for pk, name in sorted(names.items(), key=lambda item: (item[1], item[0]))
        ]
    return result


def equipment_connections(*, equipment_id: int, include_ended: bool = False) -> QuerySet[EquipmentConnection]:
    """One unit's connections in both directions, active first, then newest. Raises ``Equipment.DoesNotExist``.

    7 queries for a page, whatever its size: the unit, count, rows, and for each end the units and their places.
    ``unit_id`` on each row is the unit asked for, so a reader can tell the far end.
    """
    Equipment.objects.only("pk").get(pk=equipment_id, deleted_at__isnull=True)
    # With deleted units: they are the far end of ended connections.
    units = with_active_placement(Equipment.all_objects.select_related("kind", "kind__category"))
    queryset = EquipmentConnection.objects.filter(Q(source_id=equipment_id) | Q(target_id=equipment_id))
    if not include_ended:
        queryset = queryset.filter(disconnected_at__isnull=True)
    return (
        queryset.annotate(unit_id=Value(equipment_id))
        .prefetch_related(Prefetch("source", queryset=units), Prefetch("target", queryset=units))
        .order_by(F("disconnected_at").desc(nulls_first=True), "-connected_at", "-pk")
    )


def get_connection(*, connection_id: int) -> EquipmentConnection:
    """One connection, active or ended. 1 query. Raises ``EquipmentConnection.DoesNotExist``."""
    return _connection_rows().get(pk=connection_id)


__all__ = (
    "BENCH_CONNECTIONS_CAP",
    "BenchConnections",
    "bench_connections",
    "equipment_connections",
    "get_connection",
    "placement_of",
)
