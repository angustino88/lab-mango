"""Check setup requirement lines against the inventory and, optionally, against one bench.

For each line the answer is: units already on the bench that count toward it, ready units to add (closest
first), how many more exist with a problem, and what is still missing. A unit counts toward one line only:
narrower lines (a product model before "any oscilloscope") take units first.

Query budget: one query for the bench's units, then two per line (counts, then a short page of rows).
Lines are capped by the template (20), so a check is at most 41 queries, whatever the inventory size.
"""

from __future__ import annotations

from collections.abc import Sequence

from django.db.models import Count, Q

from core.labs.models.resource.equipment.assignment import EquipmentAssignment
from core.labs.models.resource.equipment.equipment import Equipment

from ..contracts import SetupRequirement, SetupRequirementCheck
from .bench_candidates import list_bench_equipment_candidates

SUGGESTIONS = 3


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
    if bench_id is not None:
        bench_units = list(
            Equipment.objects.filter(
                deleted_at__isnull=True,
                pk__in=EquipmentAssignment.objects.filter(bench_id=bench_id, unassigned_at__isnull=True).values(
                    "equipment_id"
                ),
            )
            .select_related("kind", "kind__category", "type", "manufacturer", "product_model")
            .order_by("name", "pk")
        )

    taken: set[int] = set()
    results: dict[int, SetupRequirementCheck] = {}
    for line in sorted(requirements, key=lambda item: (-item.specificity, item.key)):
        on_bench = [unit for unit in bench_units if unit.pk not in taken and _matches(unit, line)][: line.quantity]
        taken.update(unit.pk for unit in on_bench)
        still_needed = line.quantity - len(on_bench)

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
        )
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
            ready=tuple(ready),
            with_problems=tuple(problems),
            ready_count=counts["ready"],
            with_problems_count=counts["total"] - counts["ready"],
        )
    return [results[line.key] for line in requirements]


__all__ = ("check_setup_requirements",)
