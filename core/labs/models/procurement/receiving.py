"""Goods receipt (GRN) and evidence documents for a purchase.

Traceability rules (owner: Labs / Procurement):

* Evidence is never deleted. A document or a goods receipt that was recorded by mistake is *voided*
  with a mandatory reason; the row, the stored binary and its SHA-256 stay available for audit.
* Every goods receipt is backed by at least one evidence document (delivery note, signed goods
  receipt, handover record, inspection report or photo) that was uploaded before the receipt.
* Received quantities are recorded per purchase line as accepted and rejected units. Only accepted
  units count toward the line quantity and can be registered as lab resources.
"""

from django.conf import settings
from django.db import models
from django.db.models import Q
from django.utils.translation import gettext_lazy as _


class PurchaseDocumentType(models.TextChoices):
    QUOTATION = "quotation", _("Quotation")
    PURCHASE_ORDER = "purchase_order", _("Purchase order")
    ORDER_CONFIRMATION = "order_confirmation", _("Order confirmation")
    CONTRACT = "contract", _("Contract")
    PACKING_LIST = "packing_list", _("Packing list")
    DELIVERY_NOTE = "delivery_note", _("Delivery note")
    GOODS_RECEIPT = "goods_receipt", _("Signed goods receipt")
    HANDOVER_RECORD = "handover_record", _("Handover record")
    INSPECTION_REPORT = "inspection_report", _("Inspection / acceptance report")
    PHOTO = "photo", _("Photo of received goods")
    INVOICE = "invoice", _("Invoice")
    PAYMENT_PROOF = "payment_proof", _("Payment proof")
    WARRANTY = "warranty", _("Warranty certificate")
    CERTIFICATE = "certificate", _("Certificate (CO/CQ, calibration)")
    DONATION_AGREEMENT = "donation_agreement", _("Donation / sponsorship agreement")
    TRANSFER_RECORD = "transfer_record", _("Internal transfer record")
    LOAN_AGREEMENT = "loan_agreement", _("Loan / rental agreement")
    CORRECTION = "correction", _("Correction / cancellation record")
    OTHER = "other", _("Other")


class ReceiptDiscrepancy(models.TextChoices):
    """How the delivered goods differ from the ordered line (the purchase line itself is never rewritten)."""

    NONE = "none", _("As ordered")
    SUBSTITUTE = "substitute", _("Substitute (different brand/model)")
    SPEC_MISMATCH = "spec_mismatch", _("Specification differs")
    DAMAGED = "damaged", _("Damaged")
    WRONG_ITEM = "wrong_item", _("Wrong item")
    OVER_DELIVERY = "over_delivery", _("Delivered more than ordered")
    OTHER = "other", _("Other deviation")


# Deviations whose units can never be accepted against the ordered line (they are returned to the supplier).
REJECT_ONLY_DISCREPANCIES = frozenset({ReceiptDiscrepancy.WRONG_ITEM, ReceiptDiscrepancy.OVER_DELIVERY})


# Document types that prove the goods physically arrived; a goods receipt needs at least one.
RECEIPT_EVIDENCE_TYPES = frozenset(
    {
        PurchaseDocumentType.DELIVERY_NOTE,
        PurchaseDocumentType.GOODS_RECEIPT,
        PurchaseDocumentType.HANDOVER_RECORD,
        PurchaseDocumentType.INSPECTION_REPORT,
        PurchaseDocumentType.PHOTO,
    }
)

_VOID_CONSISTENT = Q(voided_at__isnull=True, voided_by__isnull=True, void_reason="") | (
    Q(voided_at__isnull=False) & ~Q(void_reason="")
)


class PurchaseReceipt(models.Model):
    """A goods receipt note (GRN): one physical delivery checked against the purchase order."""

    purchase = models.ForeignKey("labs.Purchase", related_name="receipts", on_delete=models.PROTECT)
    sequence = models.PositiveIntegerField(help_text=_("Receipt number within the purchase (1, 2, ...)."))
    received_at = models.DateTimeField(help_text=_("When the goods physically arrived."))
    received_by_name = models.CharField(
        max_length=255,
        blank=True,
        default="",
        help_text=_("Person who physically took delivery, if not the recording user."),
    )
    carrier = models.CharField(max_length=255, blank=True, default="")
    delivery_note_number = models.CharField(max_length=100, blank=True, default="")
    notes = models.TextField(blank=True, default="")
    recorded_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        related_name="purchase_receipts_recorded",
        null=True,
        on_delete=models.SET_NULL,
    )
    recorded_at = models.DateTimeField(auto_now_add=True)
    voided_at = models.DateTimeField(null=True, blank=True)
    voided_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        related_name="purchase_receipts_voided",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
    )
    void_reason = models.TextField(blank=True, default="")

    @property
    def receipt_number(self) -> str:
        """Receipt number: the requisition's digits and the receipt's sequence (``GRN-000042-01``)."""
        return f"GRN-{self.purchase_id:06d}-{self.sequence:02d}"

    @property
    def is_voided(self) -> bool:
        return self.voided_at is not None

    def __str__(self) -> str:
        return self.receipt_number

    class Meta:
        app_label = "labs"
        ordering = ("purchase", "sequence")
        constraints = [
            models.UniqueConstraint(fields=("purchase", "sequence"), name="purchase_receipt_sequence_uniq"),
            models.CheckConstraint(condition=Q(sequence__gte=1), name="purchase_receipt_sequence_positive"),
            models.CheckConstraint(condition=_VOID_CONSISTENT, name="purchase_receipt_void_consistent"),
        ]
        indexes = [models.Index(fields=("purchase", "received_at"), name="purchase_receipt_time_idx")]


class PurchaseReceiptLine(models.Model):
    """Accepted and rejected units of one purchase line in one goods receipt."""

    receipt = models.ForeignKey(PurchaseReceipt, related_name="lines", on_delete=models.PROTECT)
    purchase_item = models.ForeignKey("labs.PurchaseItem", related_name="receipt_lines", on_delete=models.PROTECT)
    quantity_accepted = models.PositiveIntegerField(default=0)
    quantity_rejected = models.PositiveIntegerField(default=0)
    serial_numbers = models.JSONField(default=list, blank=True)
    condition_notes = models.TextField(blank=True, default="")
    discrepancy = models.CharField(max_length=20, choices=ReceiptDiscrepancy.choices, default=ReceiptDiscrepancy.NONE)
    received_description = models.CharField(
        max_length=255,
        blank=True,
        default="",
        help_text=_("What actually arrived (brand, model, specification) when it differs from the ordered line."),
    )

    class Meta:
        app_label = "labs"
        ordering = ("receipt", "id")
        constraints = [
            models.CheckConstraint(
                condition=Q(discrepancy=ReceiptDiscrepancy.NONE)
                | ~Q(received_description="")
                | ~Q(condition_notes=""),
                name="purchase_receipt_line_deviation_described",
            ),
            models.CheckConstraint(
                condition=~Q(discrepancy__in=[ReceiptDiscrepancy.WRONG_ITEM, ReceiptDiscrepancy.OVER_DELIVERY])
                | Q(quantity_accepted=0),
                name="purchase_receipt_line_reject_only_deviation",
            ),
            models.UniqueConstraint(fields=("receipt", "purchase_item"), name="purchase_receipt_line_item_uniq"),
            models.CheckConstraint(
                condition=Q(quantity_accepted__gte=1) | Q(quantity_rejected__gte=1),
                name="purchase_receipt_line_nonempty",
            ),
        ]
        indexes = [models.Index(fields=("purchase_item",), name="purchase_receipt_line_item_idx")]


class PurchaseDocument(models.Model):
    """An immutable evidence file attached to a purchase (and optionally to one goods receipt)."""

    purchase = models.ForeignKey("labs.Purchase", related_name="documents", on_delete=models.PROTECT)
    receipt = models.ForeignKey(
        PurchaseReceipt,
        related_name="documents",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
    )
    document_type = models.CharField(max_length=32, choices=PurchaseDocumentType.choices)
    reference_number = models.CharField(
        max_length=100,
        blank=True,
        default="",
        help_text=_("Number printed on the document (invoice no., delivery note no., ...)."),
    )
    document_date = models.DateField(null=True, blank=True)
    description = models.CharField(max_length=500, blank=True, default="")
    file = models.FileField(upload_to="procurement/documents/%Y/%m/", max_length=500)
    original_filename = models.CharField(max_length=255)
    content_type = models.CharField(max_length=100)
    size = models.PositiveBigIntegerField()
    sha256 = models.CharField(max_length=64)
    uploaded_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        related_name="purchase_documents_uploaded",
        null=True,
        on_delete=models.SET_NULL,
    )
    uploaded_at = models.DateTimeField(auto_now_add=True)
    voided_at = models.DateTimeField(null=True, blank=True)
    voided_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        related_name="purchase_documents_voided",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
    )
    void_reason = models.TextField(blank=True, default="")

    @property
    def is_voided(self) -> bool:
        return self.voided_at is not None

    def __str__(self) -> str:
        return f"{self.get_document_type_display()}: {self.original_filename}"

    class Meta:
        app_label = "labs"
        ordering = ("uploaded_at", "id")
        constraints = [
            models.UniqueConstraint(
                fields=("purchase", "sha256"),
                condition=Q(voided_at__isnull=True),
                name="purchase_document_active_sha_uniq",
            ),
            models.CheckConstraint(condition=Q(size__gt=0), name="purchase_document_size_positive"),
            models.CheckConstraint(condition=Q(sha256__regex=r"^[0-9a-f]{64}$"), name="purchase_document_sha256_hex"),
            models.CheckConstraint(condition=_VOID_CONSISTENT, name="purchase_document_void_consistent"),
        ]
        indexes = [
            models.Index(fields=("purchase", "uploaded_at"), name="purchase_document_time_idx"),
            models.Index(fields=("receipt",), name="purchase_document_receipt_idx"),
        ]
