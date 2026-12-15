"""Who last changed each cell of a requisition's lines, read from the audit trail."""

from dataclasses import dataclass
from datetime import datetime
from typing import Any

from core.labs.models import Requisition, RequisitionAuditAction, RequisitionAuditEvent, RequisitionItem

# Audit snapshot key -> sheet field. Every line create/update stores the whole line, so a field changed when
# its value differs between the event's `before` and `after` (a create sets every field).
_SNAPSHOT_FIELDS = (
    ("description", "description"),
    ("quantity", "quantity"),
    ("unit", "unit"),
    ("unit_price", "unit_price"),
    ("purpose", "purpose"),
    ("priority", "priority_id"),
    ("notes", "notes"),
)
_LINE_ACTIONS = (RequisitionAuditAction.CREATE, RequisitionAuditAction.UPDATE)


@dataclass(frozen=True)
class LineCellChange:
    item_id: int
    field: str
    actor: Any
    actor_ref: str
    changed_at: datetime
    is_creation: bool


def list_line_cell_changes(*, requisition_id: int) -> list[LineCellChange]:
    """The latest change to every cell of the requisition's current lines, in line and column order."""
    Requisition.objects.get(pk=requisition_id)
    item_ids = list(
        RequisitionItem.objects.filter(requisition_id=requisition_id).order_by("pk").values_list("pk", flat=True)
    )
    latest: dict[tuple[int, str], LineCellChange] = {}
    events = (
        RequisitionAuditEvent.objects.filter(
            requisition_id=requisition_id, item_id__in=item_ids, action__in=_LINE_ACTIONS
        )
        .select_related("actor")
        .only("id", "item_id", "action", "actor", "actor_ref", "before", "after", "occurred_at")
        .order_by("id")
    )
    for event in events.iterator(chunk_size=500):
        before = event.before if isinstance(event.before, dict) else {}
        after = event.after if isinstance(event.after, dict) else {}
        is_creation = event.action == RequisitionAuditAction.CREATE
        for key, field in _SNAPSHOT_FIELDS:
            if key not in after or (not is_creation and before.get(key) == after.get(key)):
                continue
            latest[(event.item_id, field)] = LineCellChange(
                item_id=event.item_id,
                field=field,
                actor=event.actor,
                actor_ref=event.actor_ref,
                changed_at=event.occurred_at,
                is_creation=is_creation,
            )
    position = {item_id: index for index, item_id in enumerate(item_ids)}
    column = {field: index for index, (_, field) in enumerate(_SNAPSHOT_FIELDS)}
    return sorted(latest.values(), key=lambda change: (position[change.item_id], column[change.field]))


__all__ = ["LineCellChange", "list_line_cell_changes"]
