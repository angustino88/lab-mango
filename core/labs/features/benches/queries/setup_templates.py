"""Read bench setup templates and check one against the inventory."""

from __future__ import annotations

from typing import Any

from django.db.models import Prefetch, QuerySet

from core.labs.features.equipment.contracts import SetupRequirement, SetupRequirementCheck
from core.labs.features.equipment.public import check_setup_requirements
from core.labs.models import BenchSetupTemplate, BenchSetupTemplateItem

from .selectors import get_bench


def list_setup_templates(
    *, q: str | None = None, bench_type: int | None = None, is_active: bool | None = None
) -> QuerySet[BenchSetupTemplate]:
    """Templates with their lines and every name a line shows: two queries for any page."""
    items = BenchSetupTemplateItem.objects.select_related(
        "category", "kind", "equipment_type", "manufacturer", "product_model"
    ).order_by("position", "pk")
    queryset = BenchSetupTemplate.objects.select_related("bench_type").prefetch_related(
        Prefetch("items", queryset=items)
    )
    if q:
        queryset = queryset.filter(name__icontains=q)
    if bench_type is not None:
        queryset = queryset.filter(bench_type_id=bench_type)
    if is_active is not None:
        queryset = queryset.filter(is_active=is_active)
    return queryset.order_by("name", "pk")


def get_setup_template(*, template_id: int) -> BenchSetupTemplate:
    return list_setup_templates().get(pk=template_id)


def check_setup_template(*, template_id: int, bench_id: int | None = None, actor: Any = None) -> dict[str, Any]:
    """Each line's status against the inventory, and against the bench when one is given."""
    template = get_setup_template(template_id=template_id)
    bench = get_bench(bench_id=bench_id, actor=actor) if bench_id is not None else None
    station = bench.setup_location if bench is not None else None
    lines = list(template.items.all())
    checks: list[SetupRequirementCheck] = check_setup_requirements(
        requirements=[
            SetupRequirement(
                key=line.pk,
                quantity=line.quantity,
                category_id=line.category_id,
                kind_id=line.kind_id,
                type_id=line.equipment_type_id,
                manufacturer_id=line.manufacturer_id,
                product_model_id=line.product_model_id,
            )
            for line in lines
        ],
        bench_id=bench.pk if bench is not None else None,
        station_id=station.pk if station is not None else None,
        room_id=station.room_id if station is not None else None,
    )
    results: list[dict[str, Any]] = [{"item": line, "check": check} for line, check in zip(lines, checks, strict=True)]
    return {
        "template": template,
        "bench": bench,
        "is_ready": all(r["check"].status != "short" for r in results if not r["item"].is_optional),
        "lines": results,
    }


__all__ = ("check_setup_template", "get_setup_template", "list_setup_templates")
