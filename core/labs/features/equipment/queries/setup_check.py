"""Check setup requirement lines against the inventory and, optionally, against one bench.

For each line the answer is: units already on the bench that count toward it, ready units to add (closest
first), how many more exist with a problem, and what is still missing. A unit counts toward one line only:
narrower lines (a product model before "any oscilloscope") take units first.

A unit that stands elsewhere but feeds or drives a unit on the bench (a shared power supply or PC), directly or through
other units, fills a line too, after the units on the bench. A unit elsewhere that this bench feeds does not: it belongs
to the set-up of its own bench.

``check_required_connections`` then looks at the units that fill each line: is each one connected from a unit of the
line that should feed or drive it?

Query budget: one query for the bench's units and at most ``MAX_STEPS_UP`` for the units that feed them, then two per
line (counts, then a short page of rows). Lines are capped by the template (20), so a check is at most 45 queries,
whatever the inventory size. The connection check adds one.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Sequence

from django.db.models import Count, Exists, OuterRef, Q

from core.labs.models.resource.equipment.assignment import EquipmentAssignment
from core.labs.models.resource.equipment.connection import EquipmentConnection
from core.labs.models.resource.equipment.equipment import Equipment

from ..contracts import RequiredConnection, RequiredConnectionCheck, SetupRequirement, SetupRequirementCheck
from .bench_candidates import list_bench_equipment_candidates

SUGGESTIONS = 3
# PC, hub, debugger, unit under test: a longer chain of shared units is not followed.
MAX_STEPS_UP = 4


def _matches(unit: Equipment, line: SetupRequirement) -> bool:
    return all(
        expected is None or actual == expected
        for expected, actual in (
            (line.category_id, unit.kind.category_id),
            (line.kind_id, unit.kind_id),
            (line.type_id, unit.type_id),
            (line.manufacturer_id, unit.manufacturer_id),
            (line.product_model_id, unit.product_model_id),
        )
    )


def _one(value: int | None) -> list[int] | None:
    return [value] if value is not None else None


def _is_ready(unit: Equipment) -> bool:
    return getattr(unit, "has_problem", 1) == 0


def _units_on_bench(bench_id: int) -> list[Equipment]:
    """Connected units first: of two units that fit a line, the one in use is meant."""
    active = EquipmentConnection.objects.filter(disconnected_at__isnull=True)
    return list(
        Equipment.objects.filter(
            deleted_at__isnull=True,
            pk__in=EquipmentAssignment.objects.filter(bench_id=bench_id, unassigned_at__isnull=True).values(
                "equipment_id"
            ),
        )
        .annotate(
            is_connected=Exists(active.filter(Q(source_id=OuterRef("pk")) | Q(target_id=OuterRef("pk")))),
        )
        .select_related("kind", "kind__category", "type", "manufacturer", "product_model")
        .order_by("-is_connected", "name", "pk")
    )


def _units_feeding(bench_units: Sequence[Equipment]) -> list[Equipment]:
    """Units elsewhere that feed or drive these units, nearest first. One query per step, at most ``MAX_STEPS_UP``."""
    seen = {unit.pk for unit in bench_units}
    found: list[Equipment] = []
    step = seen
    for _ in range(MAX_STEPS_UP):
        if not step:
            break
        units = list(
            Equipment.objects.filter(
                pk__in=EquipmentConnection.objects.filter(target__in=step, disconnected_at__isnull=True).values(
                    "source_id"
                ),
                deleted_at__isnull=True,
            )
            .exclude(pk__in=seen)
            .select_related("kind", "kind__category", "type", "manufacturer", "product_model")
            .order_by("name", "pk")
        )
        found.extend(units)
        step = {unit.pk for unit in units}
        seen = seen | step
    return found


def check_setup_requirements(
    *,
    requirements: Sequence[SetupRequirement],
    bench_id: int | None = None,
    station_id: int | None = None,
    room_id: int | None = None,
    suggestions: int = SUGGESTIONS,
) -> list[SetupRequirementCheck]:
    """One result per line, in the order given."""
    bench_units: list[Equipment] = []
    connected_units: list[Equipment] = []
    if bench_id is not None:
        bench_units = _units_on_bench(bench_id)
        connected_units = _units_feeding(bench_units)

    taken: set[int] = set()
    results: dict[int, SetupRequirementCheck] = {}
    for line in sorted(requirements, key=lambda item: (-item.specificity, item.key)):
        on_bench = [unit for unit in bench_units if unit.pk not in taken and _matches(unit, line)][: line.quantity]
        taken.update(unit.pk for unit in on_bench)
        connected = [unit for unit in connected_units if unit.pk not in taken and _matches(unit, line)][
            : line.quantity - len(on_bench)
        ]
        taken.update(unit.pk for unit in connected)
        still_needed = line.quantity - len(on_bench) - len(connected)

        candidates = list_bench_equipment_candidates(
            station_id=station_id,
            room_id=room_id,
            readiness="all",
            category=_one(line.category_id),
            kind=_one(line.kind_id),
            type=_one(line.type_id),
            manufacturer=_one(line.manufacturer_id),
            product_model_id=_one(line.product_model_id),
            ready_first=True,
        ).exclude(pk__in=[unit.pk for unit in connected_units])
        counts = candidates.aggregate(total=Count("pk"), ready=Count("pk", filter=Q(has_problem=0)))
        # Enough rows to fill the line even after units taken by other lines, plus a few with problems.
        limit = max(still_needed, 0) + len(taken) + suggestions
        rows = list(candidates[:limit])
        ready = [unit for unit in rows if _is_ready(unit) and unit.pk not in taken][: max(still_needed, 0)]
        taken.update(unit.pk for unit in ready)
        problems = [unit for unit in rows if not _is_ready(unit)][:suggestions]

        results[line.key] = SetupRequirementCheck(
            key=line.key,
            quantity=line.quantity,
            on_bench=tuple(on_bench),
            connected=tuple(connected),
            ready=tuple(ready),
            with_problems=tuple(problems),
            ready_count=counts["ready"],
            with_problems_count=counts["total"] - counts["ready"],
        )
    return [results[line.key] for line in requirements]


def check_required_connections(
    *,
    connections: Sequence[RequiredConnection],
    requirements: Sequence[SetupRequirement],
    checks: Sequence[SetupRequirementCheck],
    bench_id: int | None = None,
) -> list[RequiredConnectionCheck]:
    """One result per connection, in the order given. ``checks`` come from ``check_setup_requirements``. 1 query.

    Every unit in ``checks`` stands on the bench or feeds it, so a connection between two shared units counts too.
    """
    if bench_id is None:
        return [RequiredConnectionCheck(key=needed.key, status="not_checked") for needed in connections]
    lines = {line.key: line for line in requirements}
    filled = {check.key: check.in_use for check in checks}
    targets = {unit.pk for needed in connections for unit in filled[needed.target_key]}
    sources: dict[tuple[int, str], list[Equipment]] = defaultdict(list)
    if targets:
        rows = (
            EquipmentConnection.objects.filter(
                target__in=targets,
                source__deleted_at__isnull=True,
                disconnected_at__isnull=True,
            )
            .select_related("source", "source__kind")
            .order_by("pk")
        )
        for row in rows:
            sources[(row.target_id, row.connection_type)].append(row.source)

    results = []
    for needed in connections:
        units = filled[needed.target_key]
        without = tuple(
            unit
            for unit in units
            if not any(
                _matches(source, lines[needed.source_key])
                for source in sources.get((unit.pk, needed.connection_type), ())
            )
        )
        status = "not_checked" if not units else "missing" if without else "present"
        results.append(RequiredConnectionCheck(key=needed.key, status=status, units_without=without))
    return results


__all__ = ("check_required_connections", "check_setup_requirements")
