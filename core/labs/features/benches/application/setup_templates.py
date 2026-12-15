"""Create, replace and delete bench setup templates.

Race guards: the unique ``name`` (a second create with the same name is a conflict, mapped by constraint
name); a replace locks the template row before it rewrites the lines. Replacing is idempotent: the same
body twice leaves the same template.
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any

from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction

from core.labs.models import (
    BenchSetupTemplate,
    BenchSetupTemplateItem,
    BenchType,
    EquipmentCategory,
    EquipmentKind,
    EquipmentManufacturer,
    EquipmentProductModel,
    EquipmentType,
)
from core.labs.models.resource.bench.setup_template import MAX_TEMPLATE_ITEMS

from ..exceptions import BenchConflict

# PostgreSQL's name for the ``unique=True`` index on ``name``.
NAME_UNIQUE_CONSTRAINT = "labs_benchsetuptemplate_name_key"

# Line field -> (model, column).
CRITERIA: dict[str, tuple[Any, str]] = {
    "category_id": (EquipmentCategory, "category_id"),
    "kind_id": (EquipmentKind, "kind_id"),
    "type_id": (EquipmentType, "equipment_type_id"),
    "manufacturer_id": (EquipmentManufacturer, "manufacturer_id"),
    "product_model_id": (EquipmentProductModel, "product_model_id"),
}


def _validate(bench_type_id: int | None, items: Sequence[dict[str, Any]]) -> None:
    """Every referenced row exists. One query per kind of reference."""
    errors: dict[str, str] = {}
    if not items:
        errors["items"] = "A template needs at least one line."
    if len(items) > MAX_TEMPLATE_ITEMS:
        errors["items"] = f"A template has at most {MAX_TEMPLATE_ITEMS} lines."
    if bench_type_id is not None and not BenchType.objects.filter(pk=bench_type_id).exists():
        errors["bench_type_id"] = "Unknown bench type."
    for field, (model, _) in CRITERIA.items():
        wanted = {item[field] for item in items if item.get(field) is not None}
        found = set(model.objects.filter(pk__in=wanted).values_list("pk", flat=True)) if wanted else set()
        for index, item in enumerate(items):
            if item.get(field) is not None and item[field] not in found:
                errors[f"items[{index}].{field}"] = "Unknown reference."
    for index, item in enumerate(items):
        if all(item.get(field) is None for field in CRITERIA):
            errors[f"items[{index}]"] = "Set at least one of category, kind, type, manufacturer or product model."
    if errors:
        raise ValidationError(errors)


def _write_items(template: BenchSetupTemplate, items: Sequence[dict[str, Any]]) -> None:
    template.items.all().delete()
    BenchSetupTemplateItem.objects.bulk_create(
        BenchSetupTemplateItem(
            template=template,
            position=index,
            label=(item.get("label") or "").strip(),
            quantity=item.get("quantity", 1),
            is_optional=bool(item.get("is_optional", False)),
            **{column: item.get(field) for field, (_, column) in CRITERIA.items()},
        )
        for index, item in enumerate(items)
    )


def _save(template: BenchSetupTemplate, *, actor, name, description, bench_type_id, is_active, items) -> None:
    template.name = name.strip()
    template.description = description.strip()
    template.bench_type_id = bench_type_id
    template.is_active = is_active
    if actor is not None and getattr(actor, "is_authenticated", False):
        if template.pk is None:
            template.creator = actor
        template.last_modified_by = actor
    try:
        with transaction.atomic():
            template.save()
    except IntegrityError as exc:
        constraint = getattr(getattr(exc.__cause__, "diag", None), "constraint_name", None)
        if constraint == NAME_UNIQUE_CONSTRAINT:
            raise BenchConflict("A setup template with this name already exists.") from exc
        raise
    _write_items(template, items)


def create_setup_template(
    *,
    actor,
    name: str,
    items: Sequence[dict[str, Any]],
    description: str = "",
    bench_type_id: int | None = None,
    is_active: bool = True,
) -> BenchSetupTemplate:
    _validate(bench_type_id, items)
    with transaction.atomic():
        template = BenchSetupTemplate()
        _save(
            template,
            actor=actor,
            name=name,
            description=description,
            bench_type_id=bench_type_id,
            is_active=is_active,
            items=items,
        )
    return template


def replace_setup_template(
    *,
    template_id: int,
    actor,
    name: str,
    items: Sequence[dict[str, Any]],
    description: str = "",
    bench_type_id: int | None = None,
    is_active: bool = True,
) -> BenchSetupTemplate:
    _validate(bench_type_id, items)
    with transaction.atomic():
        template = BenchSetupTemplate.objects.select_for_update().get(pk=template_id)
        _save(
            template,
            actor=actor,
            name=name,
            description=description,
            bench_type_id=bench_type_id,
            is_active=is_active,
            items=items,
        )
    return template


def delete_setup_template(*, template_id: int, actor) -> None:
    with transaction.atomic():
        BenchSetupTemplate.objects.select_for_update().get(pk=template_id).delete()


__all__ = ("create_setup_template", "delete_setup_template", "replace_setup_template")
