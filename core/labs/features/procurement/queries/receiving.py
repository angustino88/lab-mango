"""Read side of goods receipts, evidence documents and receiving progress."""

import hashlib
from dataclasses import dataclass
from datetime import date
from typing import IO, Any

from django.contrib.postgres.expressions import ArraySubquery
from django.db.models import Count, Exists, IntegerField, OuterRef, Prefetch, Q, QuerySet, Subquery, Sum, Value
from django.db.models.functions import Coalesce

from core.common.queries.text_search import text_search_q
from core.labs.features.procurement.exceptions import RequisitionDocumentIntegrityFailed, RequisitionNotFound
from core.labs.features.procurement.queries.audit import canonical_json
from core.labs.features.procurement.queries.date_ranges import timestamp_day_range_q
from core.labs.features.procurement.queries.visibility import visible_requisitions, with_receive_access
from core.labs.models import (
    GoodsReceipt,
    GoodsReceiptLine,
    Requisition,
    RequisitionDocument,
    RequisitionDocumentType,
    RequisitionItem,
    RequisitionItemResource,
)


def _item_sum(field: str) -> Coalesce:
    rows = (
        GoodsReceiptLine.objects.filter(requisition_item=OuterRef("pk"), receipt__voided_at__isnull=True)
        .order_by()
        .values("requisition_item")
        .annotate(total=Sum(field))
        .values("total")
    )
    return Coalesce(Subquery(rows, output_field=IntegerField()), Value(0))


def with_receiving_progress(items: QuerySet[RequisitionItem]) -> QuerySet[RequisitionItem]:
    """Annotate accepted, rejected and allocated unit counts and the replacing lines' ids (one subquery each)."""
    allocated = (
        RequisitionItemResource.objects.filter(requisition_item=OuterRef("pk"))
        .order_by()
        .values("requisition_item")
        .annotate(total=Count("pk"))
        .values("total")
    )
    return items.annotate(
        quantity_accepted=_item_sum("quantity_accepted"),
        quantity_rejected=_item_sum("quantity_rejected"),
        allocated_count=Coalesce(Subquery(allocated, output_field=IntegerField()), Value(0)),
        replaced_by_ids=ArraySubquery(
            RequisitionItem.objects.filter(replaces=OuterRef("pk")).order_by("pk").values("pk")
        ),
    )


@dataclass(frozen=True)
class ReceivingSummary:
    ordered_quantity: int
    accepted_quantity: int
    closed_quantity: int
    rejected_quantity: int
    allocated_quantity: int
    active_receipt_count: int
    voided_receipt_count: int
    active_document_count: int
    unpriced_line_count: int
    line_count: int

    @property
    def outstanding_quantity(self) -> int:
        return max(self.ordered_quantity - self.accepted_quantity - self.closed_quantity, 0)

    @property
    def pricing_status(self) -> str:
        if self.line_count == 0 or self.unpriced_line_count == self.line_count:
            return "unpriced"
        return "partially_priced" if self.unpriced_line_count else "priced"


def get_receiving_summary(requisition: Requisition) -> ReceivingSummary:
    items: list[dict[str, Any]] = [
        {
            "quantity": item.quantity,
            "quantity_closed": item.quantity_closed,
            "unit_price": item.unit_price,
            "quantity_accepted": getattr(item, "quantity_accepted", 0),
            "quantity_rejected": getattr(item, "quantity_rejected", 0),
            "allocated_count": getattr(item, "allocated_count", 0),
        }
        for item in with_receiving_progress(
            RequisitionItem.objects.filter(requisition=requisition).only("quantity", "quantity_closed", "unit_price")
        )
    ]
    receipts = requisition.receipts.aggregate(
        active=Count("pk", filter=Q(voided_at__isnull=True)), voided=Count("pk", filter=Q(voided_at__isnull=False))
    )
    return ReceivingSummary(
        ordered_quantity=sum(row["quantity"] for row in items),
        accepted_quantity=sum(row["quantity_accepted"] for row in items),
        closed_quantity=sum(row["quantity_closed"] for row in items),
        rejected_quantity=sum(row["quantity_rejected"] for row in items),
        allocated_quantity=sum(row["allocated_count"] for row in items),
        active_receipt_count=receipts["active"],
        voided_receipt_count=receipts["voided"],
        active_document_count=requisition.documents.filter(voided_at__isnull=True).count(),
        unpriced_line_count=sum(1 for row in items if row["unit_price"] == 0),
        line_count=len(items),
    )


def list_requisition_documents(*, requisition_id: int, include_voided: bool = True) -> QuerySet[RequisitionDocument]:
    Requisition.objects.get(pk=requisition_id)
    documents = RequisitionDocument.objects.filter(requisition_id=requisition_id)
    if not include_voided:
        documents = documents.filter(voided_at__isnull=True)
    return documents.select_related("uploaded_by", "voided_by", "receipt").order_by("uploaded_at", "id")


def list_goods_receipts(*, requisition_id: int) -> QuerySet[GoodsReceipt]:
    Requisition.objects.get(pk=requisition_id)
    return (
        GoodsReceipt.objects.filter(requisition_id=requisition_id)
        .select_related("recorded_by", "voided_by", "requisition")
        .prefetch_related(
            Prefetch("lines", queryset=GoodsReceiptLine.objects.select_related("requisition_item").order_by("id")),
            Prefetch("documents", queryset=RequisitionDocument.objects.order_by("id")),
        )
        .order_by("sequence")
    )


RECEIPT_STATES = ("active", "voided", "awaiting_signature")


def list_all_goods_receipts(
    *,
    actor,
    state: str | None = None,
    search: str = "",
    receivable: bool = False,
    received_from: date | None = None,
    received_to: date | None = None,
) -> QuerySet[GoodsReceipt]:
    """Goods receipts across the requisitions ``actor`` may see, newest delivery first (Receiving Management).

    ``state``: ``active``, ``voided`` or ``awaiting_signature`` (active, no signed record uploaded yet).
    ``search`` matches the requisition or receipt number digits, the supplier, delivery note and carrier.
    Each row says whether ``actor`` may receive on its requisition (``can_receive``: upload the signed copy,
    void); ``receivable`` keeps only those. ``received_from`` / ``received_to`` keep receipts delivered on a day in
    that range (the server's time zone), ends included.
    """
    receipts = with_receive_access(
        visible_requisitions(GoodsReceipt.objects.all(), actor, prefix="requisition__"),
        actor,
        prefix="requisition__",
        only_receivable=receivable,
    )
    receipts = receipts.select_related("recorded_by", "voided_by", "requisition").prefetch_related(
        Prefetch("lines", queryset=GoodsReceiptLine.objects.select_related("requisition_item").order_by("id")),
        Prefetch("documents", queryset=RequisitionDocument.objects.order_by("id")),
    )
    if state in ("active", "awaiting_signature"):
        receipts = receipts.filter(voided_at__isnull=True)
    elif state == "voided":
        receipts = receipts.filter(voided_at__isnull=False)
    if state == "awaiting_signature":
        signed = RequisitionDocument.objects.filter(
            receipt_id=OuterRef("pk"),
            voided_at__isnull=True,
            document_type=RequisitionDocumentType.GOODS_RECEIPT,
            uploaded_at__gt=OuterRef("recorded_at"),
        )
        receipts = receipts.exclude(Exists(signed))
    receipts = receipts.filter(timestamp_day_range_q("received_at", received_from, received_to))
    term = search.strip()
    if term:
        matches = text_search_q(term, ("requisition__supplier", "delivery_note_number", "carrier"))

        digits = term.upper().removeprefix("GRN-").removeprefix("RQN-").split("-")[0]
        if digits.isdigit():
            matches |= Q(requisition_id=int(digits))
        receipts = receipts.filter(matches)
    return receipts.order_by("-received_at", "-id")


def get_goods_receipt(*, requisition_id: int, receipt_id: int) -> GoodsReceipt:
    receipt = list_goods_receipts(requisition_id=requisition_id).filter(pk=receipt_id).first()
    if receipt is None:
        raise RequisitionNotFound("Goods receipt not found.")
    return receipt


def receipt_record_payload(receipt: GoodsReceipt) -> dict[str, Any]:
    """Content of the printed goods-receipt record. Excludes later events (void, signed scan) so the fingerprint
    printed on the paper still matches the system after the parties sign it."""
    documents = sorted(
        (doc for doc in receipt.documents.all() if doc.uploaded_at <= receipt.recorded_at),
        key=lambda doc: doc.pk,
    )
    return {
        "requisition_id": receipt.requisition_id,
        "receipt_number": receipt.receipt_number,
        "received_at": receipt.received_at.isoformat(),
        "received_by_name": receipt.received_by_name,
        "carrier": receipt.carrier,
        "delivery_note_number": receipt.delivery_note_number,
        "notes": receipt.notes,
        "lines": [
            {
                "item_id": line.requisition_item_id,
                "ordered_description": line.requisition_item.description,
                "ordered_quantity": line.requisition_item.quantity,
                "quantity_accepted": line.quantity_accepted,
                "quantity_rejected": line.quantity_rejected,
                "serial_numbers": list(line.serial_numbers or []),
                "discrepancy": line.discrepancy,
                "received_description": line.received_description,
                "condition_notes": line.condition_notes,
            }
            for line in sorted(receipt.lines.all(), key=lambda line: line.pk)
        ],
        "documents": [{"id": doc.pk, "document_type": doc.document_type, "sha256": doc.sha256} for doc in documents],
    }


def receipt_fingerprint(receipt: GoodsReceipt) -> str:
    return hashlib.sha256(canonical_json(receipt_record_payload(receipt)).encode("utf-8")).hexdigest()


def list_requisition_lines(requisition: Requisition) -> list[RequisitionItem]:
    return list(RequisitionItem.objects.filter(requisition=requisition).select_related("priority").order_by("pk"))


def requisition_fingerprint(requisition: Requisition, lines: list[RequisitionItem]) -> str:
    """SHA-256 of the requested content (header and lines) printed on the requisition form."""
    payload = {
        "requisition_id": requisition.pk,
        "request_date": requisition.request_date.isoformat(),
        "needed_by_date": requisition.needed_by_date.isoformat() if requisition.needed_by_date else None,
        "supplier": requisition.supplier,
        "sourcing_channel": requisition.sourcing_channel,
        "loan_return_date": requisition.loan_return_date.isoformat() if requisition.loan_return_date else None,
        "currency": requisition.currency,
        "notes": requisition.notes,
        "lines": [
            {
                "id": item.pk,
                "description": item.description,
                "purpose": item.purpose,
                "priority": item.priority.code if item.priority is not None else None,
                "quantity": item.quantity,
                "unit": item.unit,
                "unit_price": format(item.unit_price, ".2f"),
                "notes": item.notes,
            }
            for item in lines
        ],
    }
    return hashlib.sha256(canonical_json(payload).encode("utf-8")).hexdigest()


def signed_record_count(receipt: GoodsReceipt) -> int:
    """Active signed goods-receipt scans linked to the receipt (uploaded after the receipt was recorded)."""
    return sum(
        1
        for doc in receipt.documents.all()
        if doc.voided_at is None
        and doc.document_type == RequisitionDocumentType.GOODS_RECEIPT
        and doc.uploaded_at > receipt.recorded_at
    )


def open_verified_requisition_document(
    *, requisition_id: int, document_id: int
) -> tuple[RequisitionDocument, IO[bytes]]:
    """Return the document and an open binary handle after re-checking the stored SHA-256 (tamper detection)."""
    document = RequisitionDocument.objects.filter(pk=document_id, requisition_id=requisition_id).first()
    if document is None:
        raise RequisitionNotFound("Document not found.")
    storage = document.file.storage
    if not document.file.name or not storage.exists(document.file.name):
        raise RequisitionDocumentIntegrityFailed("The stored file is missing; contact an administrator.")
    digest = hashlib.sha256()
    with storage.open(document.file.name, "rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    if digest.hexdigest() != document.sha256:
        raise RequisitionDocumentIntegrityFailed(
            "The stored file no longer matches the fingerprint recorded at upload."
        )
    return document, storage.open(document.file.name, "rb")


__all__ = [
    "ReceivingSummary",
    "get_goods_receipt",
    "get_receiving_summary",
    "list_requisition_documents",
    "RECEIPT_STATES",
    "list_all_goods_receipts",
    "list_goods_receipts",
    "open_verified_requisition_document",
    "list_requisition_lines",
    "requisition_fingerprint",
    "receipt_fingerprint",
    "receipt_record_payload",
    "signed_record_count",
    "with_receiving_progress",
]
