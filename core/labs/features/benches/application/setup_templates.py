"""Create, replace and delete bench setup templates.

Race guards: the unique ``name`` (a second create with the same name is a conflict, mapped by constraint
name); a replace locks the template row before it rewrites the lines and connections. Replacing is idempotent:
the same body twice leaves the same template.

A connection names its two lines by their position in the request, because lines are written again on every save.
A client that does not send ``connections`` keeps those whose lines it did not change (``_kept_connections``).
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Callable, Hashable, Sequence
from typing import Any

from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction

from core.common.domain.errors import DetailMessage, ValidationFailed
from core.labs.models import (
    BenchSetupTemplate,
    BenchSetupTemplateConnection,
    BenchSetupTemplateItem,
    BenchType,
    EquipmentCategory,
    EquipmentKind,
    EquipmentManufacturer,
    EquipmentProductModel,
    EquipmentType,
)
from core.labs.models.resource.bench.setup_template import MAX_TEMPLATE_CONNECTIONS, MAX_TEMPLATE_ITEMS
from core.labs.models.resource.equipment.connection import EquipmentConnectionType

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


def _validate(
    bench_type_id: int | None, items: Sequence[dict[str, Any]], connections: Sequence[dict[str, Any]] | None
) -> None:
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
    if invalid := _connection_errors(connections or (), len(items)):
        raise ValidationFailed(
            details={field: DetailMessage(message, "invalid") for field, message in invalid.items()}
        )


def _connection_errors(connections: Sequence[dict[str, Any]], line_count: int) -> dict[str, str]:
    errors: dict[str, str] = {}
    if len(connections) > MAX_TEMPLATE_CONNECTIONS:
        errors["connections"] = f"A template has at most {MAX_TEMPLATE_CONNECTIONS} connections."
    seen: set[tuple[int, int, str]] = set()
    for index, row in enumerate(connections):
        source, target = row["source_position"], row["target_position"]
        for field, position in (("source_position", source), ("target_position", target)):
            if not 0 <= position < line_count:
                errors[f"connections[{index}].{field}"] = "No line has this position."
        if row["connection_type"] not in EquipmentConnectionType.values:
            errors[f"connections[{index}].connection_type"] = "Select a valid connection type."
        if source == target:
            errors[f"connections[{index}]"] = "Choose two different lines."
        elif (source, target, row["connection_type"]) in seen:
            errors[f"connections[{index}]"] = "This connection is listed twice."
        seen.add((source, target, row["connection_type"]))
    return errors


def _kept_connections(template: BenchSetupTemplate, items: Sequence[dict[str, Any]]) -> list[dict[str, Any]]:
    """The stored connections, at their lines' new positions, for a save that did not send ``connections``.

    A line is the same when it is the only one with its criteria, or with its criteria and label, before and after.
    When a connected line cannot be recognised the save is refused: dropping the connection would lose it silently.
    """
    stored = list(
        BenchSetupTemplateConnection.objects.filter(source_item__template=template).select_related(
            "source_item", "target_item"
        )
    )
    if not stored:
        return []
    before = [
        {
            "label": line.label,
            **{field: getattr(line, column) for field, (_, column) in CRITERIA.items()},
            "pk": line.pk,
        }
        for line in template.items.all()
    ]
    moved: dict[int, int] = {}
    keys: tuple[Callable[[dict[str, Any]], Hashable], ...] = (
        lambda line: tuple(line.get(field) for field in CRITERIA),
        lambda line: (*(line.get(field) for field in CRITERIA), (line.get("label") or "").strip()),
    )
    for key in keys:
        old, new = Counter(map(key, before)), Counter(map(key, items))
        positions = {key(line): index for index, line in enumerate(items)}
        for line in before:
            if old[key(line)] == new[key(line)] == 1:
                moved.setdefault(line["pk"], positions[key(line)])
    if any(pk not in moved for row in stored for pk in (row.source_item_id, row.target_item_id)):
        raise ValidationFailed(
            details={
                "connections": DetailMessage(
                    "Lines used by this template's connections changed. Send the connections the template should have.",
                    "required",
                )
            }
        )
    return [
        {
            "source_position": moved[row.source_item_id],
            "target_position": moved[row.target_item_id],
            "connection_type": row.connection_type,
            "is_optional": row.is_optional,
        }
        for row in stored
    ]


def _write_lines(
    template: BenchSetupTemplate, items: Sequence[dict[str, Any]], connections: Sequence[dict[str, Any]]
) -> None:
    template.items.all().delete()  # its connections go with the lines
    lines = BenchSetupTemplateItem.objects.bulk_create(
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
    BenchSetupTemplateConnection.objects.bulk_create(
        BenchSetupTemplateConnection(
            source_item=lines[row["source_position"]],
            target_item=lines[row["target_position"]],
            connection_type=row["connection_type"],
            is_optional=bool(row.get("is_optional", False)),
        )
        for row in connections
    )


def _save(
    template: BenchSetupTemplate, *, actor, name, description, bench_type_id, is_active, items, connections
) -> None:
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
    _write_lines(template, items, _kept_connections(template, items) if connections is None else connections)


def create_setup_template(
    *,
    actor,
    name: str,
    items: Sequence[dict[str, Any]],
    connections: Sequence[dict[str, Any]] | None = None,
    description: str = "",
    bench_type_id: int | None = None,
    is_active: bool = True,
) -> BenchSetupTemplate:
    _validate(bench_type_id, items, connections)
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
            connections=connections,
        )
    return template


def replace_setup_template(
    *,
    template_id: int,
    actor,
    name: str,
    items: Sequence[dict[str, Any]],
    connections: Sequence[dict[str, Any]] | None = None,
    description: str = "",
    bench_type_id: int | None = None,
    is_active: bool = True,
) -> BenchSetupTemplate:
    _validate(bench_type_id, items, connections)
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
            connections=connections,
        )
    return template


def delete_setup_template(*, template_id: int, actor) -> None:
    with transaction.atomic():
        BenchSetupTemplate.objects.select_for_update().get(pk=template_id).delete()


__all__ = ("create_setup_template", "delete_setup_template", "replace_setup_template")
