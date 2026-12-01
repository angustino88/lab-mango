"""Read side of goods receipts, evidence documents and receiving progress."""

import hashlib
from dataclasses import dataclass
from typing import IO, Any

from django.db.models import Count, IntegerField, OuterRef, Prefetch, Q, QuerySet, Subquery, Sum, Value
from django.db.models.functions import Coalesce

from core.labs.features.procurement.exceptions import PurchaseDocumentIntegrityFailed, PurchaseNotFound
from core.labs.features.procurement.queries.audit import canonical_json
from core.labs.models import (
    Purchase,
    PurchaseDocument,
    PurchaseDocumentType,
    PurchaseItem,
    PurchaseItemResource,
    PurchaseReceipt,
    PurchaseReceiptLine,
)


def _item_sum(field: str) -> Coalesce:
    rows = (
        PurchaseReceiptLine.objects.filter(purchase_item=OuterRef("pk"), receipt__voided_at__isnull=True)
        .order_by()
        .values("purchase_item")
        .annotate(total=Sum(field))
        .values("total")
    )
    return Coalesce(Subquery(rows, output_field=IntegerField()), Value(0))


def with_receiving_progress(items: QuerySet[PurchaseItem]) -> QuerySet[PurchaseItem]:
    """Annotate accepted, rejected and allocated unit counts without multiplying joins (one subquery each)."""
    allocated = (
        PurchaseItemResource.objects.filter(purchase_item=OuterRef("pk"))
        .order_by()
        .values("purchase_item")
        .annotate(total=Count("pk"))
        .values("total")
    )
    return items.annotate(
        quantity_accepted=_item_sum("quantity_accepted"),
        quantity_rejected=_item_sum("quantity_rejected"),
        allocated_count=Coalesce(Subquery(allocated, output_field=IntegerField()), Value(0)),
    )


@dataclass(frozen=True)
class ReceivingSummary:
    ordered_quantity: int
    accepted_quantity: int
    rejected_quantity: int
    allocated_quantity: int
    active_receipt_count: int
    voided_receipt_count: int
    active_document_count: int
    unpriced_line_count: int
    line_count: int

    @property
    def pricing_status(self) -> str:
        if self.line_count == 0 or self.unpriced_line_count == self.line_count:
            return "unpriced"
        return "partially_priced" if self.unpriced_line_count else "priced"


def get_receiving_summary(purchase: Purchase) -> ReceivingSummary:
    items: list[dict[str, Any]] = [
        {
            "quantity": item.quantity,
            "unit_price": item.unit_price,
            "quantity_accepted": getattr(item, "quantity_accepted", 0),
            "quantity_rejected": getattr(item, "quantity_rejected", 0),
            "allocated_count": getattr(item, "allocated_count", 0),
        }
        for item in with_receiving_progress(
            PurchaseItem.objects.filter(purchase=purchase).only("quantity", "unit_price")
        )
    ]
    receipts = purchase.receipts.aggregate(
        active=Count("pk", filter=Q(voided_at__isnull=True)), voided=Count("pk", filter=Q(voided_at__isnull=False))
    )
    return ReceivingSummary(
        ordered_quantity=sum(row["quantity"] for row in items),
        accepted_quantity=sum(row["quantity_accepted"] for row in items),
        rejected_quantity=sum(row["quantity_rejected"] for row in items),
        allocated_quantity=sum(row["allocated_count"] for row in items),
        active_receipt_count=receipts["active"],
        voided_receipt_count=receipts["voided"],
        active_document_count=purchase.documents.filter(voided_at__isnull=True).count(),
        unpriced_line_count=sum(1 for row in items if row["unit_price"] == 0),
        line_count=len(items),
    )


def list_purchase_documents(*, purchase_id: int, include_voided: bool = True) -> QuerySet[PurchaseDocument]:
    Purchase.objects.get(pk=purchase_id)
    documents = PurchaseDocument.objects.filter(purchase_id=purchase_id)
    if not include_voided:
        documents = documents.filter(voided_at__isnull=True)
    return documents.select_related("uploaded_by", "voided_by", "receipt").order_by("uploaded_at", "id")


def list_purchase_receipts(*, purchase_id: int) -> QuerySet[PurchaseReceipt]:
    Purchase.objects.get(pk=purchase_id)
    return (
        PurchaseReceipt.objects.filter(purchase_id=purchase_id)
        .select_related("recorded_by", "voided_by", "purchase")
        .prefetch_related(
            Prefetch("lines", queryset=PurchaseReceiptLine.objects.select_related("purchase_item").order_by("id")),
            Prefetch("documents", queryset=PurchaseDocument.objects.order_by("id")),
        )
        .order_by("sequence")
    )


def get_purchase_receipt(*, purchase_id: int, receipt_id: int) -> PurchaseReceipt:
    receipt = list_purchase_receipts(purchase_id=purchase_id).filter(pk=receipt_id).first()
    if receipt is None:
        raise PurchaseNotFound("Goods receipt not found.")
    return receipt


def receipt_record_payload(receipt: PurchaseReceipt) -> dict[str, Any]:
    """Content of the printed goods-receipt record. Excludes later events (void, signed scan) so the fingerprint
    printed on the paper still matches the system after the parties sign it."""
    documents = sorted(
        (doc for doc in receipt.documents.all() if doc.uploaded_at <= receipt.recorded_at),
        key=lambda doc: doc.pk,
    )
    return {
        "purchase_id": receipt.purchase_id,
        "receipt_number": receipt.receipt_number,
        "received_at": receipt.received_at.isoformat(),
        "received_by_name": receipt.received_by_name,
        "carrier": receipt.carrier,
        "delivery_note_number": receipt.delivery_note_number,
        "notes": receipt.notes,
        "lines": [
            {
                "item_id": line.purchase_item_id,
                "ordered_description": line.purchase_item.description,
                "ordered_quantity": line.purchase_item.quantity,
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


def receipt_fingerprint(receipt: PurchaseReceipt) -> str:
    return hashlib.sha256(canonical_json(receipt_record_payload(receipt)).encode("utf-8")).hexdigest()


def list_purchase_request_lines(purchase: Purchase) -> list[PurchaseItem]:
    return list(PurchaseItem.objects.filter(purchase=purchase).select_related("priority").order_by("pk"))


def purchase_request_fingerprint(purchase: Purchase, lines: list[PurchaseItem]) -> str:
    """SHA-256 of the requested content (header and lines) printed on the purchase request form."""
    payload = {
        "purchase_id": purchase.pk,
        "purchase_date": purchase.purchase_date.isoformat(),
        "needed_by_date": purchase.needed_by_date.isoformat() if purchase.needed_by_date else None,
        "supplier": purchase.supplier,
        "sourcing_channel": purchase.sourcing_channel,
        "loan_return_date": purchase.loan_return_date.isoformat() if purchase.loan_return_date else None,
        "currency": purchase.currency,
        "notes": purchase.notes,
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


def signed_record_count(receipt: PurchaseReceipt) -> int:
    """Active signed goods-receipt scans linked to the receipt (uploaded after the receipt was recorded)."""
    return sum(
        1
        for doc in receipt.documents.all()
        if doc.voided_at is None
        and doc.document_type == PurchaseDocumentType.GOODS_RECEIPT
        and doc.uploaded_at > receipt.recorded_at
    )


def open_verified_purchase_document(*, purchase_id: int, document_id: int) -> tuple[PurchaseDocument, IO[bytes]]:
    """Return the document and an open binary handle after re-checking the stored SHA-256 (tamper detection)."""
    document = PurchaseDocument.objects.filter(pk=document_id, purchase_id=purchase_id).first()
    if document is None:
        raise PurchaseNotFound("Document not found.")
    storage = document.file.storage
    if not document.file.name or not storage.exists(document.file.name):
        raise PurchaseDocumentIntegrityFailed("The stored file is missing; contact an administrator.")
    digest = hashlib.sha256()
    with storage.open(document.file.name, "rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    if digest.hexdigest() != document.sha256:
        raise PurchaseDocumentIntegrityFailed("The stored file no longer matches the fingerprint recorded at upload.")
    return document, storage.open(document.file.name, "rb")


__all__ = [
    "ReceivingSummary",
    "get_purchase_receipt",
    "get_receiving_summary",
    "list_purchase_documents",
    "list_purchase_receipts",
    "open_verified_purchase_document",
    "list_purchase_request_lines",
    "purchase_request_fingerprint",
    "receipt_fingerprint",
    "receipt_record_payload",
    "signed_record_count",
    "with_receiving_progress",
]
