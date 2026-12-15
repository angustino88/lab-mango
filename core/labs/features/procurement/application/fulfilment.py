"""Finishing an order: close what will never come, undo an allocation, receive one delivery for several
requisitions, hand a loan back, and amend an order after it was committed.

The rules of ``receiving`` apply here as well: the requisition row is locked first, state changes require its
strong ETag, nothing evidential is deleted, and every change appends one hash-chained audit event in the same
transaction. Requisitions are always locked in ascending id order, so two multi-requisition deliveries cannot
deadlock each other.
"""

from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from typing import Any

from django.db import transaction
from django.db.models import Count, Max, Sum
from django.utils import timezone

from core.common.domain.errors import DomainError
from core.labs.features.procurement.application.audit import record_requisition_audit
from core.labs.features.procurement.application.channels import channel_policy
from core.labs.features.procurement.application.commands import (
    DraftLineInput,
    _require_match,
    _validate_draft_line,
    requisition_etag,
)
from core.labs.features.procurement.application.notifications import actor_name, notify_followers
from core.labs.features.procurement.application.receiving import (
    RECEIVED_AT_CLOCK_SKEW,
    ReceiptLineInput,
    RecordGoodsReceiptInput,
    _bump,
    _lock_requisition,
    _require_reason,
    accepted_quantities,
    outstanding_quantity,
    record_goods_receipt,
    settle_receiving_status,
)
from core.labs.features.procurement.exceptions import (
    GoodsReceiptConflict,
    RequisitionAllocationConflict,
    RequisitionDraftValidationFailed,
    RequisitionEvidenceRequired,
    RequisitionNotFound,
    RequisitionTransitionNotAllowed,
)
from core.labs.models import (
    GoodsReceipt,
    Requisition,
    RequisitionAuditAction,
    RequisitionDocument,
    RequisitionDocumentType,
    RequisitionItem,
    RequisitionItemResource,
    RequisitionStatus,
)

MAX_DELIVERY_PARTS = 20
MAX_AMENDED_LINES = 200
AMENDABLE_STATUSES = (RequisitionStatus.SUBMITTED, RequisitionStatus.ORDERED, RequisitionStatus.RECEIVED)


# --- Close the remaining quantity ---------------------------------------------------------------------------


@dataclass(frozen=True)
class CloseRemainingInput:
    requisition_id: int
    if_match: str | None
    reason: str
    # Lines to close; empty closes every line that still expects units.
    item_ids: tuple[int, ...] = ()
    request_id: str = ""


@transaction.atomic
def close_remaining_quantity(command: CloseRemainingInput, *, actor) -> Requisition:
    """Record that the units still outstanding will never arrive (back-order cancelled, short delivery accepted).

    The ordered quantity is kept; ``quantity_closed`` records the shortfall, so the order, what arrived and what
    was given up stay visible. When every line is settled the requisition becomes received. Voiding a receipt
    later reopens the units it had accepted. A requisition with nothing received is cancelled instead.
    """
    requisition = _lock_requisition(command.requisition_id)
    _require_match(command.if_match, requisition_etag(requisition))
    reason = _require_reason(command.reason, what="close the remaining quantity")
    if requisition.status not in (RequisitionStatus.SUBMITTED, RequisitionStatus.ORDERED):
        raise RequisitionTransitionNotAllowed(
            f"Only a requisition awaiting delivery can close its remaining quantity (it is {requisition.status})."
        )
    accepted = accepted_quantities(requisition.pk)
    if not any(accepted.values()):
        raise RequisitionTransitionNotAllowed(
            "Nothing was received on this requisition; cancel it instead of closing the remaining quantity."
        )
    items = list(RequisitionItem.objects.select_for_update().filter(requisition=requisition).order_by("pk"))
    wanted = set(command.item_ids)
    unknown = wanted - {item.pk for item in items}
    if unknown:
        raise RequisitionNotFound(f"Requisition line {min(unknown)} is not part of this requisition.")
    before: dict[str, Any] = {}
    after: dict[str, Any] = {}
    for item in items:
        if wanted and item.pk not in wanted:
            continue
        remaining = outstanding_quantity(item, accepted.get(item.pk, 0))
        if remaining == 0:
            continue
        before[f"item:{item.pk}"] = {"quantity_closed": item.quantity_closed}
        item.quantity_closed += remaining
        after[f"item:{item.pk}"] = {"quantity_closed": item.quantity_closed, "closed_now": remaining}
        item.version += 1
        item.save(actor=actor, update_fields={"quantity_closed", "version", "modified"})
    if not after:
        raise RequisitionTransitionNotAllowed("No units are outstanding on the selected lines.")
    previous_status = requisition.status
    settle_receiving_status(requisition, accepted)
    requisition.last_modified_by = actor
    _bump(requisition, actor)
    record_requisition_audit(
        requisition=requisition,
        action=RequisitionAuditAction.CLOSE,
        entity_type="requisition",
        entity_id=requisition.pk,
        actor=actor,
        request_id=command.request_id,
        reason=reason,
        before={"status": previous_status, **before},
        after={"status": requisition.status, **after},
    )
    notify_followers(
        requisition,
        actor=actor,
        message="remaining quantity closed",
        details=f"{actor_name(actor)}: {reason}",
    )
    return requisition


# --- Remove a resource allocation --------------------------------------------------------------------------


@dataclass(frozen=True)
class ReleaseAllocationInput:
    requisition_item_id: int
    allocation_id: int
    reason: str
    request_id: str = ""


@transaction.atomic
def release_requisition_allocation(command: ReleaseAllocationInput, *, actor) -> None:
    """Undo a resource registered against the wrong line (or before a receipt is voided). The link row is removed;
    the audit event keeps what it was, who removed it and why. The resource itself is not touched."""
    requisition_id = (
        RequisitionItem.objects.filter(pk=command.requisition_item_id).values_list("requisition_id", flat=True).first()
    )
    if requisition_id is None:
        raise RequisitionNotFound("Requisition line not found.")
    requisition = _lock_requisition(requisition_id)
    reason = _require_reason(command.reason, what="remove a resource allocation")
    allocation = (
        RequisitionItemResource.objects.select_for_update()
        .select_related("resource_type")
        .filter(pk=command.allocation_id, requisition_item_id=command.requisition_item_id)
        .first()
    )
    if allocation is None:
        raise RequisitionNotFound("Resource allocation not found.")
    snapshot = {
        "resource_kind": allocation.resource_type.model,
        "resource_id": allocation.resource_id,
        "acquisition_price": format(allocation.acquisition_price, ".2f"),
    }
    allocation_id = allocation.pk
    allocation.delete()
    record_requisition_audit(
        requisition=requisition,
        item_id=command.requisition_item_id,
        action=RequisitionAuditAction.RELEASE,
        entity_type="requisition_item_resource",
        entity_id=allocation_id,
        actor=actor,
        request_id=command.request_id,
        reason=reason,
        before=snapshot,
        after=None,
    )


# --- One delivery for several requisitions ------------------------------------------------------------------


@dataclass(frozen=True)
class DeliveryPartInput:
    requisition_id: int
    if_match: str | None
    lines: tuple[ReceiptLineInput, ...]
    document_ids: tuple[int, ...]


@dataclass(frozen=True)
class RecordDeliveryInput:
    received_at: datetime
    parts: tuple[DeliveryPartInput, ...]
    received_by_name: str = ""
    carrier: str = ""
    delivery_note_number: str = ""
    notes: str = ""
    request_id: str = ""


def _scoped_error(exc: DomainError, *, index: int, requisition_id: int) -> DomainError:
    """Say which requisition of the delivery failed: prefix the message and the detail keys."""
    exc.args = (f"RQN-{requisition_id:06d}: {exc.message}",)
    if exc.details:
        exc.details = {f"parts[{index}].{key}": value for key, value in exc.details.items()}
    return exc


@transaction.atomic
def record_delivery(command: RecordDeliveryInput, *, actor) -> list[GoodsReceipt]:
    """Record one physical delivery that covers several requisitions: one goods receipt per requisition, all or
    nothing. Each requisition keeps its own evidence (the delivery note is uploaded to each of them first)."""
    if not 1 <= len(command.parts) <= MAX_DELIVERY_PARTS:
        raise RequisitionDraftValidationFailed(
            f"A delivery covers 1 to {MAX_DELIVERY_PARTS} requisitions.", details={"parts": "Wrong number."}
        )
    ids = [part.requisition_id for part in command.parts]
    if len(set(ids)) != len(ids):
        raise RequisitionDraftValidationFailed(
            "Each requisition appears once per delivery.", details={"parts": "Duplicate requisition."}
        )
    numbers = ", ".join(f"RQN-{pk:06d}" for pk in sorted(ids))
    shared_note = f"One delivery for {numbers}." if len(ids) > 1 else ""
    notes = "\n".join(text for text in (command.notes.strip(), shared_note) if text)
    receipts: dict[int, GoodsReceipt] = {}
    order = sorted(range(len(command.parts)), key=lambda index: command.parts[index].requisition_id)
    for index in order:
        part = command.parts[index]
        try:
            receipts[index] = record_goods_receipt(
                RecordGoodsReceiptInput(
                    requisition_id=part.requisition_id,
                    if_match=part.if_match,
                    received_at=command.received_at,
                    lines=part.lines,
                    document_ids=part.document_ids,
                    received_by_name=command.received_by_name,
                    carrier=command.carrier,
                    delivery_note_number=command.delivery_note_number,
                    notes=notes,
                    request_id=command.request_id,
                ),
                actor=actor,
            )
        except DomainError as exc:
            raise _scoped_error(exc, index=index, requisition_id=part.requisition_id) from None
    return [receipts[index] for index in range(len(command.parts))]


# --- Loan return --------------------------------------------------------------------------------------------


@dataclass(frozen=True)
class RecordLoanReturnInput:
    requisition_id: int
    if_match: str | None
    returned_at: datetime
    document_ids: tuple[int, ...]
    notes: str = ""
    request_id: str = ""


@transaction.atomic
def record_loan_return(command: RecordLoanReturnInput, *, actor) -> Requisition:
    """Close a loan: the equipment went back to the lender. Needs the signed return record and no resource still
    registered against the loan (remove the allocations first, they describe equipment the lab no longer has)."""
    requisition = _lock_requisition(command.requisition_id)
    _require_match(command.if_match, requisition_etag(requisition))
    policy = channel_policy(requisition.sourcing_channel)
    if not policy.is_returnable:
        raise RequisitionTransitionNotAllowed(f"A {policy.label.lower()} request is not returned to a lender.")
    if requisition.status != RequisitionStatus.RECEIVED:
        raise RequisitionTransitionNotAllowed(
            "Only a received loan can be returned (close the remaining quantity first if part never arrived)."
        )
    if timezone.is_naive(command.returned_at) or command.returned_at > timezone.now() + RECEIVED_AT_CLOCK_SKEW:
        raise RequisitionDraftValidationFailed(
            "The return time cannot be in the future.", details={"returned_at": "In the future."}
        )
    last_receipt = requisition.receipts.filter(voided_at__isnull=True).aggregate(last=Max("received_at"))["last"]
    if last_receipt is not None and command.returned_at < last_receipt:
        raise RequisitionDraftValidationFailed(
            "The equipment cannot be returned before it was received.",
            details={"returned_at": "Before the last goods receipt."},
        )
    if RequisitionItemResource.objects.filter(requisition_item__requisition=requisition).exists():
        raise RequisitionAllocationConflict(
            "Remove the resources registered against this loan before recording its return."
        )
    document_ids = set(command.document_ids)
    documents = list(
        RequisitionDocument.objects.filter(pk__in=document_ids, requisition=requisition, voided_at__isnull=True)
    )
    if not document_ids or len(documents) != len(document_ids):
        raise RequisitionEvidenceRequired(
            "Attach the return record (upload it to the requisition first) and reference it by id.",
            details={"document_ids": "Unknown, voided or missing documents."},
        )
    if not any(document.document_type == RequisitionDocumentType.RETURN_RECORD for document in documents):
        raise RequisitionEvidenceRequired(
            "A loan return needs the signed return / handback record.",
            details={"document_ids": "No return record."},
        )
    requisition.status = RequisitionStatus.RETURNED
    requisition.returned_at = command.returned_at
    requisition.last_modified_by = actor
    requisition.version += 1
    requisition.save(actor=actor, update_fields={"status", "returned_at", "version", "modified"})
    record_requisition_audit(
        requisition=requisition,
        action=RequisitionAuditAction.LOAN_RETURN,
        entity_type="requisition",
        entity_id=requisition.pk,
        actor=actor,
        request_id=command.request_id,
        reason=command.notes.strip()[:2_000],
        before={"status": RequisitionStatus.RECEIVED},
        after={
            "status": RequisitionStatus.RETURNED,
            "returned_at": command.returned_at.isoformat(),
            "documents": [{"id": d.pk, "sha256": d.sha256, "document_type": d.document_type} for d in documents],
        },
    )
    return requisition


# --- Order amendment (change order) -------------------------------------------------------------------------


@dataclass(frozen=True)
class AmendLineInput:
    item_id: int
    quantity: int


@dataclass(frozen=True)
class AmendOrderInput:
    requisition_id: int
    if_match: str | None
    reason: str
    lines: tuple[AmendLineInput, ...] = ()
    new_lines: tuple[DraftLineInput, ...] = ()
    # Optional change-order evidence, uploaded to the requisition first (type order_amendment).
    document_ids: tuple[int, ...] = ()
    request_id: str = ""


def _amendment_documents(requisition: Requisition, document_ids: tuple[int, ...]) -> list[RequisitionDocument]:
    wanted = set(document_ids)
    if not wanted:
        return []
    documents = list(
        RequisitionDocument.objects.filter(pk__in=wanted, requisition=requisition, voided_at__isnull=True)
    )
    if len(documents) != len(wanted):
        raise RequisitionEvidenceRequired(
            "Reference documents uploaded to this requisition (and not voided).",
            details={"document_ids": "Unknown or voided documents."},
        )
    return documents


@transaction.atomic
def amend_requisition_order(command: AmendOrderInput, *, actor) -> Requisition:
    """Change the committed order: new quantities for existing lines and/or extra lines.

    A quantity never drops below what was already accepted plus closed, nor below the resources registered; prices
    are revised with ``revise_requisition_pricing``. Every amendment increments ``amendment_number`` and the
    receiving status is recomputed (extra units reopen a received order; a reduction can complete it).
    """
    requisition = _lock_requisition(command.requisition_id)
    _require_match(command.if_match, requisition_etag(requisition))
    reason = _require_reason(command.reason, what="amend the order")
    if requisition.status not in AMENDABLE_STATUSES:
        raise RequisitionTransitionNotAllowed(
            f"Only a sent, ordered or received requisition can be amended (it is {requisition.status}); "
            "edit a draft directly."
        )
    if not command.lines and not command.new_lines:
        raise RequisitionDraftValidationFailed("Change at least one line or add one.", details={"lines": "Empty."})
    if len(command.lines) + len(command.new_lines) > MAX_AMENDED_LINES:
        raise RequisitionDraftValidationFailed(
            f"An amendment changes at most {MAX_AMENDED_LINES} lines.", details={"lines": "Too many."}
        )
    documents = _amendment_documents(requisition, command.document_ids)
    items = {item.pk: item for item in RequisitionItem.objects.select_for_update().filter(requisition=requisition)}
    accepted = accepted_quantities(requisition.pk)
    allocations = {
        row["requisition_item_id"]: (row["count"], row["value"] or Decimal("0.00"))
        for row in RequisitionItemResource.objects.filter(requisition_item__requisition=requisition)
        .values("requisition_item_id")
        .annotate(count=Count("pk"), value=Sum("acquisition_price"))
    }
    before: dict[str, Any] = {}
    after: dict[str, Any] = {}
    seen: set[int] = set()
    for index, line in enumerate(command.lines):
        item = items.get(line.item_id)
        if item is None:
            raise RequisitionNotFound(f"Requisition line {line.item_id} is not part of this requisition.")
        if line.item_id in seen:
            raise RequisitionDraftValidationFailed(
                "Each line appears once.", details={f"lines[{index}].item_id": "Duplicate line."}
            )
        seen.add(line.item_id)
        allocated_count, allocated_value = allocations.get(item.pk, (0, Decimal("0.00")))
        floor = max(accepted.get(item.pk, 0) + item.quantity_closed, allocated_count, 1)
        if not floor <= line.quantity <= 1_000_000:
            raise GoodsReceiptConflict(
                f"Line '{item.description}' cannot go below {floor} (already received, closed or allocated).",
                details={f"lines[{index}].quantity": f"At least {floor}."},
            )
        if line.quantity * item.unit_price < allocated_value:
            raise GoodsReceiptConflict(
                f"Line '{item.description}' already allocates {allocated_value:.2f} in acquisition cost.",
                details={f"lines[{index}].quantity": "Below allocated cost."},
            )
        if line.quantity == item.quantity:
            continue
        before[f"item:{item.pk}"] = {"quantity": item.quantity}
        after[f"item:{item.pk}"] = {"quantity": line.quantity}
        item.quantity = line.quantity
        item.version += 1
        item.save(actor=actor, update_fields={"quantity", "version", "modified"})
    for index, line in enumerate(command.new_lines):
        try:
            priority = _validate_draft_line(line)
        except RequisitionDraftValidationFailed as exc:
            exc.details = {f"new_lines[{index}].{key}": value for key, value in (exc.details or {}).items()}
            raise
        if line.currency is not None and line.currency != requisition.currency:
            raise RequisitionDraftValidationFailed(
                f"Use the requisition currency, {requisition.currency}.",
                details={f"new_lines[{index}].unit_price": "Wrong currency."},
            )
        if not (line.purpose or "").strip():
            raise RequisitionDraftValidationFailed(
                "Every added line needs a purpose.", details={f"new_lines[{index}].purpose": "Required."}
            )
        item = RequisitionItem(
            requisition=requisition,
            description=line.description.strip(),
            quantity=line.quantity,
            unit_price=line.unit_price,
            notes=line.notes,
            purpose=line.purpose.strip() if line.purpose else line.purpose,
            priority=priority,
            unit=line.unit.strip() if line.unit else line.unit,
            creator=actor,
            last_modified_by=actor,
        )
        item.save(actor=actor)
        after[f"item:{item.pk}"] = {
            "added": True,
            "description": item.description,
            "quantity": item.quantity,
            "unit_price": format(item.unit_price, ".2f"),
        }
    if not after:
        raise RequisitionDraftValidationFailed("The amendment changes nothing.", details={"lines": "No change."})
    previous_status = requisition.status
    requisition.amendment_number += 1
    settle_receiving_status(requisition, accepted)
    requisition.last_modified_by = actor
    requisition.version += 1
    requisition.save(actor=actor, update_fields={"amendment_number", "status", "version", "modified"})
    record_requisition_audit(
        requisition=requisition,
        action=RequisitionAuditAction.AMEND,
        entity_type="requisition",
        entity_id=requisition.pk,
        actor=actor,
        request_id=command.request_id,
        reason=reason,
        before={"status": previous_status, "amendment_number": requisition.amendment_number - 1, **before},
        after={
            "status": requisition.status,
            "amendment_number": requisition.amendment_number,
            **after,
            "documents": [{"id": d.pk, "sha256": d.sha256, "document_type": d.document_type} for d in documents],
        },
    )
    notify_followers(
        requisition,
        actor=actor,
        message=f"order amended (amendment {requisition.amendment_number})",
        details=f"{actor_name(actor)}: {reason}",
        message_type="warning",
    )
    return requisition


__all__ = [
    "AMENDABLE_STATUSES",
    "MAX_DELIVERY_PARTS",
    "AmendLineInput",
    "AmendOrderInput",
    "CloseRemainingInput",
    "DeliveryPartInput",
    "RecordDeliveryInput",
    "RecordLoanReturnInput",
    "ReleaseAllocationInput",
    "amend_requisition_order",
    "close_remaining_quantity",
    "record_delivery",
    "record_loan_return",
    "release_requisition_allocation",
]
