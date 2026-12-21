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
from core.labs.features.procurement.application.collaboration import Capability, require_requisition_capability
from core.labs.features.procurement.application.commands import (
    DraftLineInput,
    _require_match,
    _validate_draft_line,
    require_line_capacity,
    requisition_etag,
)
from core.labs.features.procurement.application.notifications import actor_name, notify_followers
from core.labs.features.procurement.application.receiving import (
    RECEIVED_AT_CLOCK_SKEW,
    ReceiptLineInput,
    RecordGoodsReceiptInput,
    UploadRequisitionDocumentInput,
    _bump,
    _inspect_upload,
    _lock_requisition,
    _require_reason,
    accepted_quantities,
    evidence_snapshot,
    outstanding_quantity,
    record_goods_receipt,
    require_change_evidence,
    require_correction_evidence,
    settle_receiving_status,
    upload_requisition_document,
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
    RECEIPT_EVIDENCE_TYPES,
    GoodsReceipt,
    LineCloseReason,
    Requisition,
    RequisitionAuditAction,
    RequisitionDocument,
    RequisitionDocumentType,
    RequisitionItem,
    RequisitionItemResource,
    RequisitionStatus,
)

MAX_DELIVERY_PARTS = 20
AWAITING_DELIVERY = (RequisitionStatus.SUBMITTED, RequisitionStatus.ORDERED)
# A replacement answers "this cannot be supplied"; accepting a short delivery or dropping the need is a closure.
REPLACE_REASONS = frozenset(
    {
        LineCloseReason.OUT_OF_STOCK,
        LineCloseReason.NO_VENDOR,
        LineCloseReason.DISCONTINUED,
        LineCloseReason.SUPPLIER_CANCELLED,
        LineCloseReason.OTHER,
    }
)
MAX_AMENDED_LINES = 200
AMENDABLE_STATUSES = (RequisitionStatus.SUBMITTED, RequisitionStatus.ORDERED, RequisitionStatus.RECEIVED)


# --- Close the remaining quantity ---------------------------------------------------------------------------


@dataclass(frozen=True)
class CloseRemainingInput:
    requisition_id: int
    if_match: str | None
    reason: str
    # Why the units will not come (``LineCloseReason``), recorded on every closed line.
    reason_code: str = ""
    # Lines to close; empty closes every line that still expects units.
    item_ids: tuple[int, ...] = ()
    # The supplier's or company's notice (out of stock, discontinued, short delivery accepted).
    document_ids: tuple[int, ...] = ()
    request_id: str = ""


def _close_reason(code: str, *, allowed=None) -> str:
    choices = allowed if allowed is not None else set(LineCloseReason.values)
    if code not in choices:
        raise RequisitionEvidenceRequired(
            "Explain why the remaining units will not be delivered.",
            details={"reason_code": f"One of: {', '.join(sorted(choices))}."},
        )
    return code


@transaction.atomic
def close_remaining_quantity(command: CloseRemainingInput, *, actor) -> Requisition:
    """Record that the units still outstanding on some or all lines will never arrive.

    Each closure carries a reason code (out of stock, no vendor, discontinued, short delivery accepted, ...) and the
    supplier's or company's notice. The ordered quantity is kept; ``quantity_closed`` records the shortfall, so the
    order, what arrived and what was given up stay visible. When every line is settled the requisition becomes
    received. Voiding a receipt later reopens the units it had accepted. Closing every line of a requisition that
    received nothing is refused: cancel it instead.
    """
    requisition = _lock_requisition(command.requisition_id)
    _require_match(command.if_match, requisition_etag(requisition))
    reason = _require_reason(command.reason, what="close the remaining quantity")
    code = _close_reason(command.reason_code)
    if requisition.status not in AWAITING_DELIVERY:
        raise RequisitionTransitionNotAllowed(
            f"Only a requisition awaiting delivery can close its remaining quantity (it is {requisition.status})."
        )
    documents = require_change_evidence(requisition, command.document_ids, what="close the remaining quantity")
    accepted = accepted_quantities(requisition.pk)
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
        before[f"item:{item.pk}"] = {"quantity_closed": item.quantity_closed, "close_reason": item.close_reason}
        item.quantity_closed += remaining
        item.close_reason = code
        after[f"item:{item.pk}"] = {
            "quantity_closed": item.quantity_closed,
            "closed_now": remaining,
            "close_reason": code,
        }
        item.version += 1
        item.save(actor=actor, update_fields={"quantity_closed", "close_reason", "version", "modified"})
    if not after:
        raise RequisitionTransitionNotAllowed("No units are outstanding on the selected lines.")
    still_open = any(outstanding_quantity(item, accepted.get(item.pk, 0)) for item in items)
    if not still_open and not any(accepted.values()):
        raise RequisitionTransitionNotAllowed(
            "Nothing was received on this requisition and this would close every line; cancel it instead."
        )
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
        after={"status": requisition.status, **after, "documents": evidence_snapshot(documents)},
    )
    notify_followers(
        requisition,
        actor=actor,
        message="remaining quantity closed",
        details=f"{actor_name(actor)}: {reason}",
        event_type="procurement.remaining_closed",
    )
    return requisition


# --- Remove a resource allocation --------------------------------------------------------------------------


@dataclass(frozen=True)
class ReleaseAllocationInput:
    requisition_item_id: int
    allocation_id: int
    reason: str
    # The correction record behind removing the link.
    document_ids: tuple[int, ...] = ()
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
    evidence = require_correction_evidence(
        requisition, tuple(command.document_ids), what="remove a resource allocation"
    )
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
        after={"removed": True, "documents": evidence_snapshot(evidence)},
    )


# --- One delivery for several requisitions ------------------------------------------------------------------


@dataclass(frozen=True)
class DeliveryPartInput:
    requisition_id: int
    if_match: str | None
    lines: tuple[ReceiptLineInput, ...]
    # Evidence already on this requisition (photos, a packing list); the shared proof is added to it.
    document_ids: tuple[int, ...] = ()


@dataclass(frozen=True)
class DeliveryProofInput:
    """The proof of delivery (delivery note, packing list, photo), sent once and filed on every requisition."""

    file: Any
    filename: str
    content_type: str
    document_type: str = RequisitionDocumentType.DELIVERY_NOTE


@dataclass(frozen=True)
class RecordDeliveryInput:
    received_at: datetime
    parts: tuple[DeliveryPartInput, ...]
    proof: DeliveryProofInput | None = None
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


def record_delivery(command: RecordDeliveryInput, *, actor) -> list[GoodsReceipt]:
    """Record one physical delivery that covers several requisitions: one goods receipt per requisition, all or
    nothing, evidence included.

    The proof of delivery is sent once. Under each requisition's lock, after its access and version checks, a copy
    is filed on that requisition and its receipt recorded, in one transaction: a refused part leaves no receipt
    and no document anywhere, and the stored files of a rolled-back delivery are removed again.
    """
    stored: list = []
    try:
        return _record_delivery(command, actor=actor, stored=stored)
    except BaseException:
        for file in stored:
            file.storage.delete(file.name)
        raise


@transaction.atomic
def _record_delivery(command: RecordDeliveryInput, *, actor, stored: list) -> list[GoodsReceipt]:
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
    proof_sha = _check_proof(command.proof)
    shared_note = f"One delivery for {numbers}." if len(ids) > 1 else ""
    notes = "\n".join(text for text in (command.notes.strip(), shared_note) if text)
    receipts: dict[int, GoodsReceipt] = {}
    order = sorted(range(len(command.parts)), key=lambda index: command.parts[index].requisition_id)
    for index in order:
        part = command.parts[index]
        try:
            document_ids = part.document_ids
            if command.proof is not None:
                proof_id = _file_proof(command, part, numbers=numbers, sha256=proof_sha, actor=actor, stored=stored)
                document_ids = (*document_ids, proof_id)
            receipts[index] = record_goods_receipt(
                RecordGoodsReceiptInput(
                    requisition_id=part.requisition_id,
                    if_match=part.if_match,
                    received_at=command.received_at,
                    lines=part.lines,
                    document_ids=document_ids,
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


def _proof_upload(proof: DeliveryProofInput, *, requisition_id: int = 0, **extra) -> UploadRequisitionDocumentInput:
    return UploadRequisitionDocumentInput(
        requisition_id=requisition_id,
        document_type=proof.document_type,
        filename=proof.filename,
        content_type=proof.content_type,
        file=proof.file,
        **extra,
    )


def _check_proof(proof: DeliveryProofInput | None) -> str:
    """Validate the shared proof before any requisition is touched; return its SHA-256."""
    if proof is None:
        return ""
    if proof.document_type not in RECEIPT_EVIDENCE_TYPES:
        names = ", ".join(sorted(str(RequisitionDocumentType(t).label) for t in RECEIPT_EVIDENCE_TYPES))
        raise RequisitionDraftValidationFailed(
            f"The proof of delivery must be one of: {names}.", details={"document_type": "Not proof of delivery."}
        )
    sha256, _size, _extension = _inspect_upload(_proof_upload(proof))
    return sha256


def _file_proof(command: RecordDeliveryInput, part: DeliveryPartInput, *, numbers, sha256, actor, stored) -> int:
    """File the shared proof on one requisition (under its lock, after its access and version checks).

    A copy already on the requisition and not yet used by a receipt (left by an earlier attempt) is reused.
    """
    requisition = _lock_requisition(part.requisition_id)
    require_requisition_capability(requisition, actor, Capability.RECEIVE)
    _require_match(part.if_match, requisition_etag(requisition))
    existing = requisition.documents.filter(
        voided_at__isnull=True, sha256=sha256, receipt__isnull=True, document_type__in=RECEIPT_EVIDENCE_TYPES
    ).first()
    if existing is not None:
        return existing.pk
    document = upload_requisition_document(
        _proof_upload(
            command.proof,
            requisition_id=part.requisition_id,
            reference_number=command.delivery_note_number,
            document_date=timezone.localdate(command.received_at) if timezone.is_aware(command.received_at) else None,
            description=f"Proof of one delivery for {numbers}.",
            request_id=command.request_id,
        ),
        actor=actor,
    )
    stored.append(document.file)
    return document.pk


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
            "documents": evidence_snapshot(documents),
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
    # The change order or supplier notice behind the amendment, uploaded to the requisition first (required).
    document_ids: tuple[int, ...] = ()
    request_id: str = ""


def _added_line(
    requisition: Requisition, line: DraftLineInput, *, field: str, actor, replaces=None
) -> RequisitionItem:
    """Validate and create one line added to a committed order (an amendment or a replacement)."""
    try:
        priority = _validate_draft_line(line)
    except RequisitionDraftValidationFailed as exc:
        exc.details = {f"{field}.{key}": value for key, value in (exc.details or {}).items()}
        raise
    if line.currency is not None and line.currency != requisition.currency:
        raise RequisitionDraftValidationFailed(
            f"Use the requisition currency, {requisition.currency}.",
            details={f"{field}.unit_price": "Wrong currency."},
        )
    if not (line.purpose or "").strip():
        raise RequisitionDraftValidationFailed(
            "Every added line needs a purpose.", details={f"{field}.purpose": "Required."}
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
        replaces=replaces,
        creator=actor,
        last_modified_by=actor,
    )
    item.save(actor=actor)
    return item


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
    documents = require_change_evidence(requisition, command.document_ids, what="amend the order")
    if command.new_lines:
        require_line_capacity(requisition, adding=len(command.new_lines))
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
        item = _added_line(requisition, line, field=f"new_lines[{index}]", actor=actor)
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
            "documents": evidence_snapshot(documents),
        },
    )
    notify_followers(
        requisition,
        actor=actor,
        message=f"order amended (amendment {requisition.amendment_number})",
        details=f"{actor_name(actor)}: {reason}",
        message_type="warning",
        event_type="procurement.amended",
    )
    return requisition


# --- Replace a line that cannot be supplied -----------------------------------------------------------------


@dataclass(frozen=True)
class ReplaceLineInput:
    requisition_id: int
    if_match: str | None
    item_id: int
    reason_code: str
    reason: str
    replacement: DraftLineInput
    # The supplier's or company's notice (out of stock, no vendor, discontinued) and/or the replacement's quotation.
    document_ids: tuple[int, ...] = ()
    request_id: str = ""


@transaction.atomic
def replace_requisition_line(command: ReplaceLineInput, *, actor) -> RequisitionItem:
    """Replace a line that cannot be supplied: close its outstanding units and add the replacement, linked to it.

    The original line is never edited beyond ``quantity_closed`` and ``close_reason`` (what arrived on it stays);
    the new line records ``replaces`` so reports and the audit trail show what was substituted, by what and why.
    A replacement is a change order: ``amendment_number`` increments and one ``replace`` audit event records both
    lines and the evidence.
    """
    requisition = _lock_requisition(command.requisition_id)
    _require_match(command.if_match, requisition_etag(requisition))
    reason = _require_reason(command.reason, what="replace a line")
    code = _close_reason(command.reason_code, allowed=set(REPLACE_REASONS))
    if requisition.status not in AWAITING_DELIVERY:
        raise RequisitionTransitionNotAllowed(
            f"Only a requisition awaiting delivery can replace a line (it is {requisition.status})."
        )
    documents = require_change_evidence(requisition, command.document_ids, what="replace a line")
    require_line_capacity(requisition)
    original = RequisitionItem.objects.select_for_update().filter(pk=command.item_id, requisition=requisition).first()
    if original is None:
        raise RequisitionNotFound(f"Requisition line {command.item_id} is not part of this requisition.")
    accepted = accepted_quantities(requisition.pk)
    remaining = outstanding_quantity(original, accepted.get(original.pk, 0))
    if remaining == 0:
        raise RequisitionTransitionNotAllowed(
            f"Line '{original.description}' expects no more units; there is nothing to replace."
        )
    before = {"quantity_closed": original.quantity_closed, "close_reason": original.close_reason}
    original.quantity_closed += remaining
    original.close_reason = code
    original.version += 1
    original.save(actor=actor, update_fields={"quantity_closed", "close_reason", "version", "modified"})
    replacement = _added_line(requisition, command.replacement, field="replacement", actor=actor, replaces=original)
    previous_status = requisition.status
    requisition.amendment_number += 1
    settle_receiving_status(requisition, accepted)
    requisition.last_modified_by = actor
    requisition.version += 1
    requisition.save(actor=actor, update_fields={"amendment_number", "status", "version", "modified"})
    record_requisition_audit(
        requisition=requisition,
        action=RequisitionAuditAction.REPLACE,
        entity_type="requisition_item",
        entity_id=original.pk,
        actor=actor,
        request_id=command.request_id,
        reason=reason,
        before={
            "status": previous_status,
            "amendment_number": requisition.amendment_number - 1,
            f"item:{original.pk}": before,
        },
        after={
            "status": requisition.status,
            "amendment_number": requisition.amendment_number,
            f"item:{original.pk}": {
                "quantity_closed": original.quantity_closed,
                "closed_now": remaining,
                "close_reason": code,
                "replaced_by": replacement.pk,
            },
            f"item:{replacement.pk}": {
                "added": True,
                "replaces": original.pk,
                "description": replacement.description,
                "quantity": replacement.quantity,
                "unit_price": format(replacement.unit_price, ".2f"),
            },
            "documents": evidence_snapshot(documents),
        },
    )
    notify_followers(
        requisition,
        actor=actor,
        message=f"line replaced: {original.description} -> {replacement.description}",
        details=f"{actor_name(actor)}: {reason}",
        message_type="warning",
        event_type="procurement.line_replaced",
    )
    return replacement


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
    "ReplaceLineInput",
    "amend_requisition_order",
    "close_remaining_quantity",
    "record_delivery",
    "record_loan_return",
    "release_requisition_allocation",
    "replace_requisition_line",
]
