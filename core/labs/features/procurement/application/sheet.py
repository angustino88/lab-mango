"""Batch edits of a requisition draft's lines (the sheet's paste, range clear and multi-row delete).

One request, one transaction, one live announcement. Each line names the version it was edited from:

- a line whose version moved on, was removed, or has allocations is not written and comes back as a conflict, so
  the client can merge or ask; the other lines are still applied (the caller never overwrites anyone silently);
- any invalid value rejects the whole request (422) before anything is kept.

Race guard: the requisition row lock taken first (``_locked_draft``) serializes every draft writer, and each line
reuses the single-line commands, so access, validation, versions and the audit chain behave exactly as one by one.
"""

from dataclasses import dataclass, field

from django.core.exceptions import ValidationError
from django.db import transaction

from core.labs.features.procurement.application.commands import (
    CreateDraftLineInput,
    DeleteDraftLineInput,
    DraftLineInput,
    UpdateDraftLineInput,
    _locked_draft,
    create_draft_line,
    delete_draft_line,
    update_draft_line,
)
from core.labs.features.procurement.application.live import batched_changes
from core.labs.features.procurement.exceptions import (
    RequisitionDraftConflict,
    RequisitionDraftValidationFailed,
    RequisitionNotFound,
    RequisitionPreconditionFailed,
)
from core.labs.models import RequisitionItem

MAX_LINE_CHANGES = 200


@dataclass(frozen=True)
class DraftLineChange:
    item_id: int
    version: int
    changes: dict[str, object]


@dataclass(frozen=True)
class DraftLineRemoval:
    item_id: int
    version: int


@dataclass(frozen=True)
class ApplyDraftLineChangesInput:
    requisition_id: int
    updates: tuple[DraftLineChange, ...] = ()
    creates: tuple[DraftLineInput, ...] = ()
    deletes: tuple[DraftLineRemoval, ...] = ()
    request_id: str = ""


class ConflictReason:
    CHANGED = "changed"  # someone saved the line after the given version
    REMOVED = "removed"  # the line no longer exists
    LOCKED = "locked"  # the line has resource allocations


@dataclass(frozen=True)
class DraftLineConflict:
    item_id: int
    reason: str
    current: RequisitionItem | None


@dataclass
class DraftLineChangesResult:
    updated: list[RequisitionItem] = field(default_factory=list)
    created: list[RequisitionItem] = field(default_factory=list)
    deleted: list[int] = field(default_factory=list)
    conflicts: list[DraftLineConflict] = field(default_factory=list)


def _tag(item_id: int, version: int) -> str:
    return f'"item-{item_id}-v{version}"'


def _invalid(kind: str, index: int, error: Exception) -> RequisitionDraftValidationFailed:
    message = getattr(error, "message", None) or (
        "; ".join(error.messages) if isinstance(error, ValidationError) else str(error)
    )
    return RequisitionDraftValidationFailed(
        f"{kind.capitalize()} {index + 1} is not valid: {message}", details={f"{kind}[{index}]": message}
    )


def _conflict(item_id: int, error: Exception) -> DraftLineConflict:
    current = RequisitionItem.objects.select_related("priority").filter(pk=item_id).first()
    if isinstance(error, RequisitionNotFound) or current is None:
        return DraftLineConflict(item_id=item_id, reason=ConflictReason.REMOVED, current=None)
    reason = ConflictReason.LOCKED if isinstance(error, RequisitionDraftConflict) else ConflictReason.CHANGED
    return DraftLineConflict(item_id=item_id, reason=reason, current=current)


@transaction.atomic
def apply_draft_line_changes(command: ApplyDraftLineChangesInput, *, actor) -> DraftLineChangesResult:
    total = len(command.updates) + len(command.creates) + len(command.deletes)
    if total == 0:
        raise RequisitionDraftValidationFailed("Send at least one line change.", details={"updates": "Empty."})
    if total > MAX_LINE_CHANGES:
        raise RequisitionDraftValidationFailed(
            f"Send at most {MAX_LINE_CHANGES} line changes per request.", details={"updates": "Too many changes."}
        )
    ids = [change.item_id for change in command.updates] + [removal.item_id for removal in command.deletes]
    if len(ids) != len(set(ids)):
        raise RequisitionDraftValidationFailed(
            "Each line may appear once per request.", details={"updates": "Repeated line."}
        )
    _locked_draft(command.requisition_id, actor)  # lock and authorize once, before any line
    result = DraftLineChangesResult()
    with batched_changes(requisition_id=command.requisition_id, actor=actor):
        for index, change in enumerate(command.updates):
            update = UpdateDraftLineInput(
                requisition_id=command.requisition_id,
                item_id=change.item_id,
                if_match=_tag(change.item_id, change.version),
                changes=change.changes,
                request_id=command.request_id,
            )
            try:
                result.updated.append(update_draft_line(update, actor=actor))
            except (RequisitionPreconditionFailed, RequisitionNotFound, RequisitionDraftConflict) as error:
                result.conflicts.append(_conflict(change.item_id, error))
            except (RequisitionDraftValidationFailed, ValidationError) as error:
                raise _invalid("update", index, error) from error
        for removal in command.deletes:
            delete = DeleteDraftLineInput(
                requisition_id=command.requisition_id,
                item_id=removal.item_id,
                if_match=_tag(removal.item_id, removal.version),
                request_id=command.request_id,
            )
            try:
                delete_draft_line(delete, actor=actor)
                result.deleted.append(removal.item_id)
            except (RequisitionPreconditionFailed, RequisitionNotFound, RequisitionDraftConflict) as error:
                result.conflicts.append(_conflict(removal.item_id, error))
        for index, line in enumerate(command.creates):
            create = CreateDraftLineInput(
                requisition_id=command.requisition_id, if_match=None, line=line, request_id=command.request_id
            )
            try:
                result.created.append(create_draft_line(create, actor=actor))
            except (RequisitionDraftValidationFailed, ValidationError) as error:
                raise _invalid("create", index, error) from error
    return result


__all__ = [
    "MAX_LINE_CHANGES",
    "ApplyDraftLineChangesInput",
    "ConflictReason",
    "DraftLineChange",
    "DraftLineChangesResult",
    "DraftLineConflict",
    "DraftLineRemoval",
    "apply_draft_line_changes",
]
