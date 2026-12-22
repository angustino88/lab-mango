"""Requisition lifecycle after drafting: ordering, goods receipt (GRN), evidence documents, corrections.

Lab Mango is the requesting and receiving side; the company's procurement system buys from the vendor.

Lifecycle (enforced here; see docs/architecture.md section 6)::

    draft --submit--> submitted --company ordered--> ordered --receipts cover every line--> received
      ^                  |  |                           |                                     |
      +--returned(reason)+  +--cancel(reason)-----------+          void receipt (reason) <----+

Rules shared by every command in this module:

* The requisition row is locked first (``SELECT ... FOR UPDATE``), as in every other procurement writer.
* State-changing commands require the requisition strong ETag (``If-Match``) to reject stale clients.
* Nothing is hard-deleted. Corrections are *voids* with a mandatory reason; the voided row, its documents and
  the hash-chained audit event remain (PostgreSQL triggers reject updates and deletes of evidence).
* Every mutation appends one audit event in the same transaction.
"""

import hashlib
import os
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from decimal import Decimal
from typing import Any

from django.core.files.base import File
from django.db import IntegrityError, transaction
from django.db.models import Max, Sum
from django.utils import timezone

from core.common.domain.money import check_currency
from core.labs.features.procurement.application.audit import record_requisition_audit
from core.labs.features.procurement.application.channels import allowed_transitions, channel_policy
from core.labs.features.procurement.application.collaboration import (
    Capability,
    require_draft_editor,
    require_requisition_capability,
)
from core.labs.features.procurement.application.commands import (
    _require_match,
    _set_lock_timeout,
    requisition_etag,
)
from core.labs.features.procurement.application.notifications import actor_name, notify_followers
from core.labs.features.procurement.exceptions import (
    GoodsReceiptConflict,
    RequisitionDocumentConflict,
    RequisitionDocumentRejected,
    RequisitionDraftConflict,
    RequisitionDraftValidationFailed,
    RequisitionEvidenceRequired,
    RequisitionLocked,
    RequisitionNotFound,
    RequisitionTransitionNotAllowed,
)
from core.labs.models import (
    COMPANY_ORDER_EVIDENCE_TYPES,
    CORRECTION_EVIDENCE_TYPES,
    ORDER_CHANGE_EVIDENCE_TYPES,
    RECEIPT_EVIDENCE_TYPES,
    REJECT_ONLY_DISCREPANCIES,
    GoodsReceipt,
    GoodsReceiptLine,
    ReceiptDiscrepancy,
    Requisition,
    RequisitionAuditAction,
    RequisitionDocument,
    RequisitionDocumentType,
    RequisitionItem,
    RequisitionItemResource,
    RequisitionStatus,
    SourcingChannel,
)

MAX_DOCUMENT_BYTES = 25 * 1024 * 1024
MAX_ACTIVE_DOCUMENTS = 200
MIN_REASON_LENGTH = 5
MAX_REASON_LENGTH = 2_000
MAX_SERIAL_LENGTH = 100
RECEIVED_AT_CLOCK_SKEW = timedelta(minutes=5)

_ZIP = (b"PK\x03\x04", b"PK\x05\x06")
_OLE = (b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1",)
# Extension -> accepted leading-byte signatures (None: text formats without a signature).
DOCUMENT_SIGNATURES: dict[str, tuple[bytes, ...] | None] = {
    ".pdf": (b"%PDF-",),
    ".png": (b"\x89PNG\r\n\x1a\n",),
    ".jpg": (b"\xff\xd8\xff",),
    ".jpeg": (b"\xff\xd8\xff",),
    ".webp": (b"RIFF",),
    ".tif": (b"II*\x00", b"MM\x00*"),
    ".tiff": (b"II*\x00", b"MM\x00*"),
    ".heic": None,
    ".docx": _ZIP,
    ".xlsx": _ZIP,
    ".odt": _ZIP,
    ".ods": _ZIP,
    ".doc": _OLE,
    ".xls": _OLE,
    ".msg": _OLE,
    ".eml": None,
    ".csv": None,
    ".txt": None,
}
# Extension -> stored media type. Derived from the checked extension, never from the client's header (E-04).
DOCUMENT_CONTENT_TYPES: dict[str, str] = {
    ".pdf": "application/pdf",
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".webp": "image/webp",
    ".tif": "image/tiff",
    ".tiff": "image/tiff",
    ".heic": "image/heic",
    ".docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    ".xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    ".odt": "application/vnd.oasis.opendocument.text",
    ".ods": "application/vnd.oasis.opendocument.spreadsheet",
    ".doc": "application/msword",
    ".xls": "application/vnd.ms-excel",
    ".msg": "application/vnd.ms-outlook",
    ".eml": "message/rfc822",
    ".csv": "text/csv",
    ".txt": "text/plain",
}
_EXECUTABLE_PREFIXES = (b"MZ", b"\x7fELF", b"#!", b"\xca\xfe\xba\xbe", b"\xcf\xfa\xed\xfe")


@dataclass(frozen=True)
class TransitionRequisitionStatusInput:
    requisition_id: int
    to_status: str
    if_match: str | None
    reason: str = ""
    # Company references recorded with the transition; None leaves the stored value unchanged.
    company_request_number: str | None = None
    purchase_order_number: str | None = None
    supplier: str | None = None
    # The document behind the step: the company's PO when it ordered; a correction record or notice to cancel or
    # return a sent request. Not needed for sending, for a channel's own commitment (its evidence is checked on the
    # requisition) or for cancelling a draft.
    document_ids: tuple[int, ...] = ()
    request_id: str = ""


@dataclass(frozen=True)
class UpdateRequisitionReferencesInput:
    """Company-side references that become known after the request was sent (never the requested content)."""

    requisition_id: int
    if_match: str | None
    company_request_number: str | None = None
    purchase_order_number: str | None = None
    supplier: str | None = None
    reason: str = ""
    request_id: str = ""


@dataclass(frozen=True)
class UploadRequisitionDocumentInput:
    requisition_id: int
    document_type: str
    filename: str
    content_type: str
    file: Any
    reference_number: str = ""
    document_date: Any = None
    description: str = ""
    receipt_id: int | None = None  # e.g. the signed goods-receipt record scanned after printing
    request_id: str = ""


@dataclass(frozen=True)
class VoidRequisitionDocumentInput:
    requisition_id: int
    document_id: int
    reason: str
    # The correction record behind the void (never the voided document itself).
    document_ids: tuple[int, ...] = ()
    request_id: str = ""


@dataclass(frozen=True)
class ReceiptLineInput:
    item_id: int
    quantity_accepted: int
    quantity_rejected: int = 0
    serial_numbers: tuple[str, ...] = ()
    condition_notes: str = ""
    discrepancy: str = ReceiptDiscrepancy.NONE
    received_description: str = ""  # what actually arrived when it differs from the ordered line


@dataclass(frozen=True)
class RecordGoodsReceiptInput:
    requisition_id: int
    if_match: str | None
    received_at: datetime
    lines: tuple[ReceiptLineInput, ...]
    document_ids: tuple[int, ...]
    received_by_name: str = ""
    carrier: str = ""
    delivery_note_number: str = ""
    notes: str = ""
    request_id: str = ""


@dataclass(frozen=True)
class VoidGoodsReceiptInput:
    requisition_id: int
    receipt_id: int
    if_match: str | None
    reason: str
    # The correction record or the supplier's notice behind the void.
    document_ids: tuple[int, ...] = ()
    request_id: str = ""


@dataclass(frozen=True)
class LinePriceInput:
    item_id: int
    unit_price: Decimal
    currency: str | None = None  # must be the requisition's (FMT-2)


@dataclass(frozen=True)
class ReviseRequisitionPricingInput:
    requisition_id: int
    if_match: str | None
    reason: str
    total_amount: Decimal | None = None
    lines: tuple[LinePriceInput, ...] = field(default_factory=tuple)
    currency: str | None = None  # currency of the submitted total; must be the requisition's (FMT-2)
    # The invoice, quotation or supplier confirmation behind the new prices (uploaded to the requisition first).
    document_ids: tuple[int, ...] = ()
    request_id: str = ""


def _lock_requisition(requisition_id: int) -> Requisition:
    _set_lock_timeout()
    requisition = Requisition.objects.select_for_update().filter(pk=requisition_id).first()
    if requisition is None:
        raise RequisitionNotFound("Requisition not found.")
    return requisition


def _require_reason(reason: str, *, what: str) -> str:
    cleaned = (reason or "").strip()
    if len(cleaned) < MIN_REASON_LENGTH or len(cleaned) > MAX_REASON_LENGTH:
        raise RequisitionEvidenceRequired(
            f"A reason ({MIN_REASON_LENGTH}-{MAX_REASON_LENGTH} characters) is required to {what}.",
            details={"reason": "Explain why this change is made."},
        )
    return cleaned


MAX_CHANGE_DOCUMENTS = 20


_CHANGE_KINDS = (
    "a supplier or company notice, change order, confirmation, quotation, invoice, contract or correction record"
)
_CORRECTION_KINDS = "a correction / cancellation record, or the supplier's or company's notice"
_COMPANY_ORDER_KINDS = "the company's purchase order, order confirmation or contract"


def require_correction_evidence(
    requisition: Requisition, document_ids: tuple[int, ...], *, what: str, exclude: int | None = None
) -> list[RequisitionDocument]:
    """The record behind a correction or a step back (cancel, return, void, remove a resource link)."""
    return require_change_evidence(
        requisition, document_ids, what=what, types=CORRECTION_EVIDENCE_TYPES, kinds=_CORRECTION_KINDS, exclude=exclude
    )


def require_change_evidence(
    requisition: Requisition,
    document_ids: tuple[int, ...],
    *,
    what: str,
    types: frozenset = ORDER_CHANGE_EVIDENCE_TYPES,
    kinds: str = _CHANGE_KINDS,
    exclude: int | None = None,
) -> list[RequisitionDocument]:
    """The supplier's or company's document behind a change to a committed order; at least one is required.

    Closing lines, replacing a line, amending quantities and revising prices all change what was agreed, so each
    one cites a document already uploaded to this requisition (not voided, not a delivery proof) whose type is in
    ``ORDER_CHANGE_EVIDENCE_TYPES``: a supplier or company notice, a change order, a confirmation, a quotation,
    an invoice, a contract or a correction record. The audit event records each document's SHA-256.
    """
    wanted = set(document_ids)
    if not wanted:
        raise RequisitionEvidenceRequired(
            f"Attach the document to {what}: {kinds}.",
            details={"document_ids": "At least one document is required."},
        )
    if len(wanted) > MAX_CHANGE_DOCUMENTS:
        raise RequisitionEvidenceRequired(
            f"Cite at most {MAX_CHANGE_DOCUMENTS} documents.", details={"document_ids": "Too many."}
        )
    documents = list(
        RequisitionDocument.objects.filter(pk__in=wanted, requisition=requisition, voided_at__isnull=True)
    )
    if len(documents) != len(wanted):
        raise RequisitionEvidenceRequired(
            "Cite documents uploaded to this requisition and not voided.",
            details={"document_ids": "Unknown or voided documents."},
        )
    unsuitable = sorted(
        d.pk for d in documents if d.document_type not in types or d.receipt_id is not None or d.pk == exclude
    )
    if unsuitable:
        raise RequisitionEvidenceRequired(
            f"Document {unsuitable[0]} cannot support this: to {what}, use {kinds}.",
            details={"document_ids": "Unsuitable document type."},
        )
    return documents


def evidence_snapshot(documents: list[RequisitionDocument]) -> list[dict[str, Any]]:
    return [{"id": d.pk, "sha256": d.sha256, "document_type": d.document_type} for d in documents]


def _bump(requisition: Requisition, actor) -> None:
    requisition.version += 1
    requisition.save(actor=actor, update_fields={"version", "status", "total_amount", "modified"})


def accepted_quantities(requisition_id: int) -> dict[int, int]:
    rows = (
        GoodsReceiptLine.objects.filter(
            requisition_item__requisition_id=requisition_id, receipt__voided_at__isnull=True
        )
        .values("requisition_item_id")
        .annotate(total=Sum("quantity_accepted"))
    )
    return {row["requisition_item_id"]: row["total"] or 0 for row in rows}


def _fully_received(requisition: Requisition, accepted: dict[int, int]) -> bool:
    """Every line is settled: its accepted units plus the quantity closed as never coming cover the order."""
    items = list(requisition.items.values_list("pk", "quantity", "quantity_closed"))
    return bool(items) and all(accepted.get(pk, 0) + closed >= quantity for pk, quantity, closed in items)


def outstanding_quantity(item: RequisitionItem, accepted: int) -> int:
    """Units still expected on a line: ordered, less accepted, less closed as never coming."""
    return max(item.quantity - item.quantity_closed - accepted, 0)


def settle_receiving_status(requisition: Requisition, accepted: dict[int, int]) -> None:
    """Recompute received/ordered after receipts, voids, closures or amendments (the caller saves)."""
    if requisition.status not in (RequisitionStatus.SUBMITTED, RequisitionStatus.ORDERED, RequisitionStatus.RECEIVED):
        return
    if _fully_received(requisition, accepted):
        requisition.status = RequisitionStatus.RECEIVED
    elif requisition.status == RequisitionStatus.RECEIVED:
        requisition.status = RequisitionStatus.ORDERED


def _document_snapshot(document: RequisitionDocument) -> dict[str, Any]:
    return {
        "document_type": document.document_type,
        "original_filename": document.original_filename,
        "content_type": document.content_type,
        "size": document.size,
        "sha256": document.sha256,
        "reference_number": document.reference_number,
        "document_date": document.document_date.isoformat() if document.document_date else None,
        "receipt_id": document.receipt_id,
    }


# --- Status transitions -------------------------------------------------------------------------------------


_REFERENCE_LIMITS = {"company_request_number": 100, "purchase_order_number": 100, "supplier": 255}


def _apply_references(
    requisition: Requisition, values: dict[str, str | None]
) -> tuple[dict[str, str], dict[str, str]]:
    before: dict[str, str] = {}
    after: dict[str, str] = {}
    for name, raw in values.items():
        if raw is None:
            continue
        value = raw.strip()
        has_source = requisition.source_department_id or requisition.source_user_id or requisition.source_name
        if name == "supplier" and has_source and value != requisition.supplier:
            raise RequisitionDraftValidationFailed(
                "A transfer's source is set on the draft; it cannot be retyped here.",
                details={"supplier": "Set by the transfer's source."},
            )
        if len(value) > _REFERENCE_LIMITS[name]:
            raise RequisitionDraftValidationFailed(
                f"{name} is too long.", details={name: f"At most {_REFERENCE_LIMITS[name]} characters."}
            )
        if value != getattr(requisition, name):
            before[name] = getattr(requisition, name)
            after[name] = value
            setattr(requisition, name, value)
    return before, after


@transaction.atomic
def _check_commitment(requisition: Requisition, policy) -> None:
    """Facts every channel needs before the request leaves draft (lines locked), plus the channel's evidence."""
    lines = list(requisition.items.values_list("description", "purpose"))
    if not lines:
        raise RequisitionTransitionNotAllowed("Add at least one line before leaving draft.")
    missing = [description for description, purpose in lines if not (purpose or "").strip()]
    if missing:
        raise RequisitionTransitionNotAllowed(
            "Every line needs a purpose before leaving draft: " + ", ".join(missing[:5]),
            details={"items": "Purpose required."},
        )
    if policy.requires_return_date and requisition.loan_return_date is None:
        raise RequisitionEvidenceRequired(
            "Record the date the equipment must be returned to the lender.",
            details={"loan_return_date": "Required for a loan."},
        )
    if policy.channel == SourcingChannel.INTERNAL_TRANSFER and not (
        requisition.source_department_id or requisition.source_user_id or requisition.source_name
    ):
        raise RequisitionEvidenceRequired(
            "Specify where the goods come from: a department or group, a user, or a team or person outside Lab Mango.",
            details={"source": "Required for an internal transfer."},
        )
    if (
        policy.commit_evidence
        and not requisition.documents.filter(voided_at__isnull=True, document_type__in=policy.commit_evidence).exists()
    ):
        names = ", ".join(sorted(str(RequisitionDocumentType(t).label) for t in policy.commit_evidence))
        raise RequisitionEvidenceRequired(
            f"{policy.label}: attach one of these documents first: {names}.",
            details={"documents": "Commitment evidence missing."},
        )


@transaction.atomic
def transition_requisition_status(command: TransitionRequisitionStatusInput, *, actor) -> Requisition:
    requisition = _lock_requisition(command.requisition_id)
    _require_match(command.if_match, requisition_etag(requisition))
    current, target = requisition.status, command.to_status
    if current == RequisitionStatus.DRAFT:
        # Sending or cancelling a draft is part of editing it: only its creator and invited editors decide.
        require_draft_editor(requisition, actor)
    if target == RequisitionStatus.RECEIVED:
        raise RequisitionTransitionNotAllowed(
            "A requisition becomes received only by recording goods receipts with evidence."
        )
    policy = channel_policy(requisition.sourcing_channel)
    if target not in allowed_transitions(requisition.sourcing_channel, current):
        raise RequisitionTransitionNotAllowed(
            f"A {policy.label.lower()} request in status {current} cannot move to {target}."
        )
    if command.company_request_number is not None and not policy.uses_company_references:
        raise RequisitionDraftValidationFailed(
            "A company request number applies only to company procurement.",
            details={"company_request_number": "Not used by this channel."},
        )
    reason = (command.reason or "").strip()
    if current == RequisitionStatus.DRAFT and target == policy.commit_status:
        _check_commitment(requisition, policy)
        _approval().require_commit_approval(requisition)
    if current == RequisitionStatus.DRAFT:
        _approval().close_pending_approval(requisition, reason=_approval().LEFT_DRAFT_REASON)
    documents: list[RequisitionDocument] = []
    if (
        current == RequisitionStatus.SUBMITTED
        and target == RequisitionStatus.ORDERED
        and policy.uses_company_references
    ):
        documents = require_change_evidence(
            requisition,
            tuple(command.document_ids),
            what="record that the company ordered",
            types=COMPANY_ORDER_EVIDENCE_TYPES,
            kinds=_COMPANY_ORDER_KINDS,
        )
    if target == RequisitionStatus.DRAFT:
        reason = _require_reason(reason, what="return the request to draft")
        documents = require_correction_evidence(
            requisition, tuple(command.document_ids), what="return the request to draft"
        )
    if target == RequisitionStatus.CANCELLED:
        reason = _require_reason(reason, what="cancel a requisition")
        if current != RequisitionStatus.DRAFT:
            # A draft was never sent: its owner may drop it with a reason. A sent request needs the record.
            documents = require_correction_evidence(
                requisition, tuple(command.document_ids), what="cancel a sent requisition"
            )
        if requisition.receipts.filter(voided_at__isnull=True).exists():
            raise RequisitionTransitionNotAllowed("Void the active goods receipts before cancelling the requisition.")
        if RequisitionItemResource.objects.filter(requisition_item__requisition=requisition).exists():
            raise RequisitionTransitionNotAllowed("A requisition with allocated resources cannot be cancelled.")
    before_refs, after_refs = _apply_references(
        requisition,
        {
            "company_request_number": command.company_request_number,
            "purchase_order_number": command.purchase_order_number,
            "supplier": command.supplier,
        },
    )
    requisition.status = target
    if target == RequisitionStatus.SUBMITTED:
        requisition.submitted_at = timezone.now()
    elif target == RequisitionStatus.DRAFT:
        requisition.submitted_at = None
    requisition.last_modified_by = actor
    requisition.version += 1
    requisition.save(
        actor=actor,
        update_fields={
            "version",
            "status",
            "submitted_at",
            "company_request_number",
            "purchase_order_number",
            "supplier",
            "modified",
        },
    )
    record_requisition_audit(
        requisition=requisition,
        action=RequisitionAuditAction.TRANSITION,
        entity_type="requisition",
        entity_id=requisition.pk,
        actor=actor,
        request_id=command.request_id,
        reason=reason,
        before={"status": current, **before_refs},
        after={
            "status": target,
            **after_refs,
            **({"documents": evidence_snapshot(documents)} if documents else {}),
        },
    )
    if target in (RequisitionStatus.DRAFT, RequisitionStatus.CANCELLED) and current != RequisitionStatus.DRAFT:
        verb = "returned to draft" if target == RequisitionStatus.DRAFT else "cancelled"
        notify_followers(
            requisition,
            actor=actor,
            message=verb,
            details=f"{actor_name(actor)}: {reason}",
            message_type="warning",
            event_type="procurement.returned_to_draft"
            if target == RequisitionStatus.DRAFT
            else "procurement.cancelled",
        )
    return requisition


def _approval():
    # Deferred: the approval module builds on this one (row lock, reasons).
    from core.labs.features.procurement.application import approval

    return approval


@transaction.atomic
def update_requisition_references(command: UpdateRequisitionReferencesInput, *, actor) -> Requisition:
    requisition = _lock_requisition(command.requisition_id)
    _require_match(command.if_match, requisition_etag(requisition))
    if (
        command.company_request_number is not None
        and not channel_policy(requisition.sourcing_channel).uses_company_references
    ):
        raise RequisitionDraftValidationFailed(
            "A company request number applies only to company procurement.",
            details={"company_request_number": "Not used by this channel."},
        )
    if requisition.status in (RequisitionStatus.DRAFT, RequisitionStatus.CANCELLED):
        raise RequisitionLocked("References are recorded after the request leaves draft and before cancellation.")
    before, after = _apply_references(
        requisition,
        {
            "company_request_number": command.company_request_number,
            "purchase_order_number": command.purchase_order_number,
            "supplier": command.supplier,
        },
    )
    if not after:
        return requisition
    reason = (command.reason or "").strip()
    if any(before.values()) and len(reason) < MIN_REASON_LENGTH:
        # Overwriting a reference that was already recorded is a correction and needs a reason.
        reason = _require_reason(reason, what="correct an existing company reference")
    requisition.last_modified_by = actor
    requisition.version += 1
    requisition.save(
        actor=actor,
        update_fields={"version", "company_request_number", "purchase_order_number", "supplier", "modified"},
    )
    record_requisition_audit(
        requisition=requisition,
        action=RequisitionAuditAction.UPDATE,
        entity_type="requisition",
        entity_id=requisition.pk,
        actor=actor,
        request_id=command.request_id,
        reason=reason,
        before=before,
        after=after,
    )
    return requisition


# --- Documents ----------------------------------------------------------------------------------------------


def _inspect_upload(command: UploadRequisitionDocumentInput) -> tuple[str, int, str]:
    """Validate type, size and magic bytes; return (sha256, size, extension). Streams in 1 MB chunks."""
    filename = os.path.basename((command.filename or "").replace("\\", "/")).strip()
    if not filename or len(filename) > 255:
        raise RequisitionDocumentRejected(
            "The file needs a name of at most 255 characters.", details={"file": "Invalid name."}
        )
    extension = os.path.splitext(filename)[1].lower()
    if extension not in DOCUMENT_SIGNATURES:
        allowed = ", ".join(sorted(DOCUMENT_SIGNATURES))
        raise RequisitionDocumentRejected(
            f"File type '{extension or '?'}' is not accepted. Allowed: {allowed}.",
            details={"file": "Unsupported type."},
        )
    upload = command.file
    if hasattr(upload, "seek"):
        upload.seek(0)
    digest = hashlib.sha256()
    size = 0
    head = b""
    for chunk in iter(lambda: upload.read(1024 * 1024), b""):
        if not head:
            head = chunk[:16]
        size += len(chunk)
        if size > MAX_DOCUMENT_BYTES:
            raise RequisitionDocumentRejected(
                f"Files are limited to {MAX_DOCUMENT_BYTES // (1024 * 1024)} MB.", details={"file": "Too large."}
            )
        digest.update(chunk)
    if hasattr(upload, "seek"):
        upload.seek(0)
    if size == 0:
        raise RequisitionDocumentRejected("The file is empty.", details={"file": "Empty file."})
    if head.startswith(_EXECUTABLE_PREFIXES):
        raise RequisitionDocumentRejected(
            "Executable files are not accepted.", details={"file": "Executable content."}
        )
    signatures = DOCUMENT_SIGNATURES[extension]
    if signatures and not head.startswith(signatures):
        raise RequisitionDocumentRejected(
            f"The file content does not match its '{extension}' extension.", details={"file": "Content mismatch."}
        )
    if extension == ".webp" and head[8:12] != b"WEBP":
        raise RequisitionDocumentRejected(
            "The file content does not match its '.webp' extension.", details={"file": "Content mismatch."}
        )
    return digest.hexdigest(), size, extension


def upload_requisition_document(command: UploadRequisitionDocumentInput, *, actor) -> RequisitionDocument:
    if command.document_type not in RequisitionDocumentType.values:
        raise RequisitionDraftValidationFailed(
            "Select a valid document type.", details={"document_type": "Invalid choice."}
        )
    sha256, size, extension = _inspect_upload(command)
    filename = os.path.basename((command.filename or "").replace("\\", "/")).strip()
    document = RequisitionDocument(
        document_type=command.document_type,
        reference_number=(command.reference_number or "").strip()[:100],
        document_date=command.document_date,
        description=(command.description or "").strip()[:500],
        original_filename=filename,
        content_type=DOCUMENT_CONTENT_TYPES.get(extension, "application/octet-stream"),
        size=size,
        sha256=sha256,
        uploaded_by=actor if getattr(actor, "pk", None) else None,
    )
    # The binary is written under a random name before the row; any failure afterwards removes it again so a
    # rolled-back upload leaves no orphan in storage.
    document.file.save(f"{uuid.uuid4().hex}{extension}", File(command.file), save=False)
    try:
        with transaction.atomic():
            requisition = _lock_requisition(command.requisition_id)
            if requisition.documents.filter(voided_at__isnull=True).count() >= MAX_ACTIVE_DOCUMENTS:
                raise RequisitionDocumentConflict(
                    f"A requisition holds at most {MAX_ACTIVE_DOCUMENTS} active documents."
                )
            duplicate = requisition.documents.filter(voided_at__isnull=True, sha256=sha256).first()
            if duplicate is not None:
                raise RequisitionDocumentConflict(
                    f"This file is already attached as document #{duplicate.pk}.",
                    details={"file": f"Duplicate of document {duplicate.pk}."},
                )
            document.requisition = requisition
            if command.receipt_id is not None:
                receipt = requisition.receipts.filter(pk=command.receipt_id).first()
                if receipt is None:
                    raise RequisitionNotFound("Goods receipt not found.")
                if receipt.voided_at is not None:
                    raise RequisitionDocumentConflict("Documents cannot be added to a voided goods receipt.")
                document.receipt = receipt
            try:
                with transaction.atomic():
                    document.save()
            except IntegrityError as exc:
                constraint = getattr(getattr(exc.__cause__, "diag", None), "constraint_name", None)
                if constraint != "requisition_document_active_sha_uniq":
                    raise
                raise RequisitionDocumentConflict("This file is already attached to the requisition.") from exc
            record_requisition_audit(
                requisition=requisition,
                action=RequisitionAuditAction.ATTACH,
                entity_type="requisition_document",
                entity_id=document.pk,
                actor=actor,
                request_id=command.request_id,
                after=_document_snapshot(document),
            )
    except BaseException:
        document.file.delete(save=False)
        raise
    return document


@transaction.atomic
def void_requisition_document(command: VoidRequisitionDocumentInput, *, actor) -> RequisitionDocument:
    requisition = _lock_requisition(command.requisition_id)
    reason = _require_reason(command.reason, what="void a document")
    document = (
        RequisitionDocument.objects.select_for_update().filter(pk=command.document_id, requisition=requisition).first()
    )
    if document is None:
        raise RequisitionNotFound("Document not found.")
    if document.voided_at is not None:
        raise RequisitionDocumentConflict("The document is already voided.")
    evidence = require_correction_evidence(
        requisition, tuple(command.document_ids), what="void a document", exclude=document.pk
    )
    if document.receipt_id is not None and document.document_type in RECEIPT_EVIDENCE_TYPES:
        receipt = document.receipt
        if receipt is not None and receipt.voided_at is None:
            remaining = (
                receipt.documents.filter(voided_at__isnull=True, document_type__in=RECEIPT_EVIDENCE_TYPES)
                .exclude(pk=document.pk)
                .exists()
            )
            if not remaining:
                raise RequisitionDocumentConflict(
                    f"This is the only receipt evidence of {receipt.receipt_number}; void the receipt first "
                    "or attach replacement evidence to a new receipt."
                )
    before = {**_document_snapshot(document), "voided": False}
    document.voided_at = timezone.now()
    document.voided_by = actor if getattr(actor, "pk", None) else None
    document.void_reason = reason
    document.save(update_fields=["voided_at", "voided_by", "void_reason"])
    record_requisition_audit(
        requisition=requisition,
        action=RequisitionAuditAction.VOID,
        entity_type="requisition_document",
        entity_id=document.pk,
        actor=actor,
        request_id=command.request_id,
        reason=reason,
        before=before,
        after={
            "voided": True,
            "voided_at": document.voided_at.isoformat(),
            "documents": evidence_snapshot(evidence),
        },
    )
    return document


# --- Goods receipts ------------------------------------------------------------------------------------------


def _clean_serials(raw: tuple[str, ...], *, index: int) -> list[str]:
    serials = [serial.strip() for serial in raw]
    if any(not serial or len(serial) > MAX_SERIAL_LENGTH for serial in serials):
        raise RequisitionDraftValidationFailed(
            "Serial numbers must be non-blank and at most 100 characters.",
            details={f"lines[{index}].serial_numbers": "Invalid serial number."},
        )
    if len(set(serials)) != len(serials):
        raise RequisitionDraftValidationFailed(
            "Serial numbers within a line must be unique.",
            details={f"lines[{index}].serial_numbers": "Duplicate serial number."},
        )
    return serials


def _check_discrepancy(line: ReceiptLineInput, *, index: int) -> None:
    """The ordered line is a commitment and is never rewritten; what differs is recorded on the receipt line."""
    if line.discrepancy not in ReceiptDiscrepancy.values:
        raise RequisitionDraftValidationFailed(
            "Select a valid discrepancy.", details={f"lines[{index}].discrepancy": "Invalid choice."}
        )
    if line.discrepancy == ReceiptDiscrepancy.NONE:
        return
    if not line.received_description.strip() and not line.condition_notes.strip():
        raise RequisitionEvidenceRequired(
            "Describe what actually arrived and how it differs from the order.",
            details={f"lines[{index}].received_description": "Required for a deviation."},
        )
    if line.discrepancy in REJECT_ONLY_DISCREPANCIES and line.quantity_accepted:
        raise GoodsReceiptConflict(
            "Wrong or surplus items cannot be accepted against this order line; record them as rejected "
            "(or, if the replacement is acceptable, record it as a substitute).",
            details={f"lines[{index}].quantity_accepted": "Must be 0."},
        )


@transaction.atomic
def record_goods_receipt(command: RecordGoodsReceiptInput, *, actor) -> GoodsReceipt:
    requisition = _lock_requisition(command.requisition_id)
    # Checked here as well as in the view: one delivery can name several requisitions in its body.
    require_requisition_capability(requisition, actor, Capability.RECEIVE)
    _require_match(command.if_match, requisition_etag(requisition))
    policy = channel_policy(requisition.sourcing_channel)
    if requisition.status == RequisitionStatus.DRAFT:
        action = policy.action_labels.get(policy.commit_status, policy.commit_status)
        raise GoodsReceiptConflict(f"{action} before receiving goods.")
    # Company procurement may deliver before reporting its PO, so a sent request is receivable there.
    if requisition.status not in policy.receivable:
        raise GoodsReceiptConflict(f"Goods cannot be received on a {requisition.status} requisition.")
    if not command.lines:
        raise RequisitionDraftValidationFailed(
            "A goods receipt needs at least one line.", details={"lines": "Required."}
        )
    if timezone.is_naive(command.received_at) or command.received_at > timezone.now() + RECEIVED_AT_CLOCK_SKEW:
        raise RequisitionDraftValidationFailed(
            "The receipt time cannot be in the future.", details={"received_at": "In the future."}
        )

    items = {item.pk: item for item in RequisitionItem.objects.select_for_update().filter(requisition=requisition)}
    accepted = accepted_quantities(requisition.pk)
    known_serials = {
        serial
        for serials in GoodsReceiptLine.objects.filter(
            requisition_item__requisition=requisition, receipt__voided_at__isnull=True
        ).values_list("serial_numbers", flat=True)
        for serial in (serials or [])
    }
    seen_items: set[int] = set()
    prepared: list[tuple[RequisitionItem, ReceiptLineInput, list[str]]] = []
    for index, line in enumerate(command.lines):
        item = items.get(line.item_id)
        if item is None:
            raise RequisitionNotFound(f"Requisition line {line.item_id} is not part of this requisition.")
        if line.item_id in seen_items:
            raise RequisitionDraftValidationFailed(
                "Each requisition line appears once per receipt.",
                details={f"lines[{index}].item_id": "Duplicate line."},
            )
        seen_items.add(line.item_id)
        if (
            line.quantity_accepted < 0
            or line.quantity_rejected < 0
            or line.quantity_accepted + line.quantity_rejected < 1
        ):
            raise RequisitionDraftValidationFailed(
                "Receive at least one unit per line.", details={f"lines[{index}]": "Empty line."}
            )
        outstanding = outstanding_quantity(item, accepted.get(item.pk, 0))
        if line.quantity_accepted > outstanding:
            raise GoodsReceiptConflict(
                f"Line '{item.description}' has {outstanding} unit(s) outstanding; {line.quantity_accepted} cannot be accepted.",
                details={f"lines[{index}].quantity_accepted": f"At most {outstanding}."},
            )
        _check_discrepancy(line, index=index)
        serials = _clean_serials(line.serial_numbers, index=index)
        if len(serials) > line.quantity_accepted:
            raise RequisitionDraftValidationFailed(
                "There are more serial numbers than accepted units.",
                details={f"lines[{index}].serial_numbers": f"At most {line.quantity_accepted}."},
            )
        repeated = known_serials.intersection(serials)
        if repeated:
            raise GoodsReceiptConflict(
                f"Serial number(s) already received on this requisition: {', '.join(sorted(repeated))}.",
                details={f"lines[{index}].serial_numbers": "Already received."},
            )
        known_serials.update(serials)
        prepared.append((item, line, serials))

    document_ids = set(command.document_ids)
    documents = list(
        RequisitionDocument.objects.select_for_update().filter(pk__in=document_ids, requisition=requisition)
    )
    if not document_ids or len(documents) != len(document_ids):
        raise RequisitionEvidenceRequired(
            "Attach the delivery evidence (upload it to the requisition first) and reference it by id.",
            details={"document_ids": "Unknown or missing documents."},
        )
    for document in documents:
        if document.voided_at is not None or document.receipt_id is not None:
            raise RequisitionDocumentConflict(
                f"Document #{document.pk} is voided or already belongs to another receipt.",
                details={"document_ids": f"Document {document.pk} unavailable."},
            )
    if not any(document.document_type in RECEIPT_EVIDENCE_TYPES for document in documents):
        names = ", ".join(sorted(str(RequisitionDocumentType(t).label) for t in RECEIPT_EVIDENCE_TYPES))
        raise RequisitionEvidenceRequired(
            f"A goods receipt needs at least one proof of delivery: {names}.",
            details={"document_ids": "No proof of delivery."},
        )

    sequence = (requisition.receipts.aggregate(last=Max("sequence"))["last"] or 0) + 1
    receipt = GoodsReceipt.objects.create(
        requisition=requisition,
        sequence=sequence,
        received_at=command.received_at,
        received_by_name=command.received_by_name.strip()[:255],
        carrier=command.carrier.strip()[:255],
        delivery_note_number=command.delivery_note_number.strip()[:100],
        notes=command.notes.strip(),
        recorded_by=actor if getattr(actor, "pk", None) else None,
    )
    GoodsReceiptLine.objects.bulk_create(
        [
            GoodsReceiptLine(
                receipt=receipt,
                requisition_item=item,
                quantity_accepted=line.quantity_accepted,
                quantity_rejected=line.quantity_rejected,
                serial_numbers=serials,
                condition_notes=line.condition_notes.strip(),
                discrepancy=line.discrepancy,
                received_description=line.received_description.strip()[:255],
            )
            for item, line, serials in prepared
        ]
    )
    RequisitionDocument.objects.filter(pk__in=document_ids).update(receipt=receipt)

    previous_status = requisition.status
    for item, line, _serials in prepared:
        accepted[item.pk] = accepted.get(item.pk, 0) + line.quantity_accepted
    if _fully_received(requisition, accepted):
        requisition.status = RequisitionStatus.RECEIVED
    elif requisition.status == RequisitionStatus.SUBMITTED and any(
        line.quantity_accepted for _i, line, _s in prepared
    ):
        requisition.status = RequisitionStatus.ORDERED  # goods arriving prove the company ordered them
    requisition.last_modified_by = actor
    _bump(requisition, actor)
    record_requisition_audit(
        requisition=requisition,
        action=RequisitionAuditAction.RECEIVE,
        entity_type="goods_receipt",
        entity_id=receipt.pk,
        actor=actor,
        request_id=command.request_id,
        before={"status": previous_status},
        after={
            "status": requisition.status,
            "receipt_number": receipt.receipt_number,
            "received_at": receipt.received_at.isoformat(),
            "delivery_note_number": receipt.delivery_note_number,
            "lines": [
                {
                    "item_id": item.pk,
                    "quantity_accepted": line.quantity_accepted,
                    "quantity_rejected": line.quantity_rejected,
                    "serial_numbers": serials,
                    "discrepancy": line.discrepancy,
                    "received_description": line.received_description.strip(),
                }
                for item, line, serials in prepared
            ],
            "documents": [{"id": d.pk, "sha256": d.sha256, "document_type": d.document_type} for d in documents],
        },
    )
    units = sum(line.quantity_accepted for _item, line, _serials in prepared)
    notify_followers(
        requisition,
        actor=actor,
        message=f"goods received ({receipt.receipt_number})",
        details=f"{actor_name(actor)} recorded {units} accepted unit(s)"
        + (" — fully received." if requisition.status == RequisitionStatus.RECEIVED else "."),
        message_type="success",
        event_type="procurement.goods_received",
    )
    return receipt


@transaction.atomic
def void_goods_receipt(command: VoidGoodsReceiptInput, *, actor) -> GoodsReceipt:
    requisition = _lock_requisition(command.requisition_id)
    _require_match(command.if_match, requisition_etag(requisition))
    reason = _require_reason(command.reason, what="void a goods receipt")
    receipt = GoodsReceipt.objects.select_for_update().filter(pk=command.receipt_id, requisition=requisition).first()
    if receipt is None:
        raise RequisitionNotFound("Goods receipt not found.")
    if receipt.voided_at is not None:
        raise GoodsReceiptConflict("The goods receipt is already voided.")
    if requisition.status == RequisitionStatus.RETURNED:
        raise GoodsReceiptConflict("The equipment was returned to the lender; its receipts are closed.")
    evidence = require_correction_evidence(requisition, tuple(command.document_ids), what="void a goods receipt")
    accepted = accepted_quantities(requisition.pk)
    lines = list(receipt.lines.select_related("requisition_item"))
    for line in lines:
        remaining = accepted.get(line.requisition_item_id, 0) - line.quantity_accepted
        allocated = line.requisition_item.resource_allocations.count()
        if allocated > remaining:
            raise GoodsReceiptConflict(
                f"Line '{line.requisition_item.description}' has {allocated} registered resource(s); voiding this "
                f"receipt would leave only {remaining} received unit(s)."
            )
    receipt.voided_at = timezone.now()
    receipt.voided_by = actor if getattr(actor, "pk", None) else None
    receipt.void_reason = reason
    receipt.save(update_fields=["voided_at", "voided_by", "void_reason"])
    previous_status = requisition.status
    settle_receiving_status(requisition, accepted_quantities(requisition.pk))
    requisition.last_modified_by = actor
    _bump(requisition, actor)
    record_requisition_audit(
        requisition=requisition,
        action=RequisitionAuditAction.VOID,
        entity_type="goods_receipt",
        entity_id=receipt.pk,
        actor=actor,
        request_id=command.request_id,
        reason=reason,
        before={"status": previous_status, "receipt_number": receipt.receipt_number, "voided": False},
        after={
            "status": requisition.status,
            "voided": True,
            "voided_at": receipt.voided_at.isoformat(),
            "documents": evidence_snapshot(evidence),
        },
    )
    return receipt


# --- Price revision (prices often arrive with the invoice, after ordering or receiving) --------------------


def _valid_money(value: Decimal) -> bool:
    exponent = value.as_tuple().exponent
    return (
        value.is_finite() and value >= 0 and isinstance(exponent, int) and exponent >= -2 and value < Decimal("1e12")
    )


@transaction.atomic
def revise_requisition_pricing(command: ReviseRequisitionPricingInput, *, actor) -> Requisition:
    requisition = _lock_requisition(command.requisition_id)
    _require_match(command.if_match, requisition_etag(requisition))
    if requisition.status == RequisitionStatus.DRAFT:
        raise RequisitionDraftConflict("Edit the draft directly; price revisions apply after the request was sent.")
    if requisition.status == RequisitionStatus.CANCELLED:
        raise RequisitionLocked("A cancelled requisition cannot be repriced.")
    reason = _require_reason(command.reason, what="revise prices")
    check_currency(command.currency, requisition.currency, field="total")
    for line in command.lines:
        check_currency(line.currency, requisition.currency, field="unit_price")
    if command.total_amount is None and not command.lines:
        raise RequisitionDraftValidationFailed("Provide a new total or at least one line price.")
    documents = require_change_evidence(requisition, command.document_ids, what="revise prices")
    before: dict[str, Any] = {}
    after: dict[str, Any] = {}
    if command.total_amount is not None:
        if not _valid_money(command.total_amount):
            raise RequisitionDraftValidationFailed(
                "The total must be non-negative with at most two decimals.", details={"total": "Invalid amount."}
            )
        if command.total_amount != requisition.total_amount:
            before["total_amount"] = format(requisition.total_amount, ".2f")
            after["total_amount"] = format(command.total_amount, ".2f")
            requisition.total_amount = command.total_amount
    items = {item.pk: item for item in RequisitionItem.objects.select_for_update().filter(requisition=requisition)}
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
        if not _valid_money(line.unit_price):
            raise RequisitionDraftValidationFailed(
                "Unit prices must be non-negative with at most two decimals.",
                details={f"lines[{index}].unit_price": "Invalid amount."},
            )
        if line.unit_price == item.unit_price:
            continue
        allocated = item.resource_allocations.aggregate(total=Sum("acquisition_price"))["total"] or Decimal("0.00")
        if line.unit_price * item.quantity < allocated:
            raise GoodsReceiptConflict(
                f"Line '{item.description}' already allocates {allocated:.2f} in acquisition cost; the new line value "
                f"{line.unit_price * item.quantity:.2f} would be lower.",
                details={f"lines[{index}].unit_price": "Below allocated cost."},
            )
        before[f"item:{item.pk}"] = {"unit_price": format(item.unit_price, ".2f")}
        after[f"item:{item.pk}"] = {"unit_price": format(line.unit_price, ".2f")}
        item.unit_price = line.unit_price
        item.version += 1
        item.save(actor=actor, update_fields={"unit_price", "version", "modified"})
    if not after:
        return requisition
    requisition.last_modified_by = actor
    _bump(requisition, actor)
    record_requisition_audit(
        requisition=requisition,
        action=RequisitionAuditAction.REPRICE,
        entity_type="requisition",
        entity_id=requisition.pk,
        actor=actor,
        request_id=command.request_id,
        reason=reason,
        before=before,
        after={**after, "documents": evidence_snapshot(documents)},
    )
    return requisition


__all__ = [
    "DOCUMENT_SIGNATURES",
    "LinePriceInput",
    "MAX_DOCUMENT_BYTES",
    "ReceiptLineInput",
    "RecordGoodsReceiptInput",
    "ReviseRequisitionPricingInput",
    "TransitionRequisitionStatusInput",
    "UpdateRequisitionReferencesInput",
    "UploadRequisitionDocumentInput",
    "VoidGoodsReceiptInput",
    "VoidRequisitionDocumentInput",
    "accepted_quantities",
    "evidence_snapshot",
    "require_change_evidence",
    "require_correction_evidence",
    "record_goods_receipt",
    "revise_requisition_pricing",
    "transition_requisition_status",
    "update_requisition_references",
    "upload_requisition_document",
    "void_goods_receipt",
    "void_requisition_document",
]
