from decimal import Decimal

from django.conf import settings
from django.contrib.contenttypes.fields import GenericForeignKey
from django.contrib.contenttypes.models import ContentType
from django.core.exceptions import ValidationError
from django.core.validators import MinValueValidator
from django.db import models
from django.db.models import Q
from django.db.models.functions import Lower
from django.utils import timezone
from django.utils.translation import gettext_lazy as _
from model_utils.models import TimeStampedModel

from core.common.models import UserStampedModel
from core.labs.models.finance.billing import (
    PaymentTransactionType,
    default_currency,
    validate_currency_code,
)
from core.labs.models.resource.base.generic_links import resource_root_model

REQUISITION_RESOURCE_MODELS = {
    ("labs", "bench"),
    ("labs", "equipment"),
    ("labs", "license"),
    ("labs", "station"),
}


class RequisitionStatus(models.TextChoices):
    """Lab-side lifecycle of a requisition; the company's procurement system buys from the vendor."""

    DRAFT = "draft", _("Draft")
    SUBMITTED = "submitted", _("Sent to company")
    ORDERED = "ordered", _("Ordered by company")
    RECEIVED = "received", _("Received")
    CANCELLED = "cancelled", _("Cancelled")
    # Loan channel only: the borrowed equipment went back to the lender (terminal).
    RETURNED = "returned", _("Returned to lender")


class SourcingChannel(models.TextChoices):
    """How the goods reach the lab. Each channel has its own commitment step and required evidence
    (see ``core/labs/features/procurement/application/channels.py``); receiving and evidence rules are shared."""

    COMPANY_PROCUREMENT = "company_procurement", _("Company procurement")
    DIRECT_PURCHASE = "direct_purchase", _("Direct purchase by the lab")
    DONATION = "donation", _("Donation / sponsorship")
    INTERNAL_TRANSFER = "internal_transfer", _("Internal transfer")
    LOAN = "loan", _("Loan / rental")


class RequisitionPriority(models.Model):
    """Admin-managed priority reference for requisition lines."""

    code = models.SlugField(max_length=32, unique=True)
    name = models.CharField(max_length=64)
    rank = models.PositiveSmallIntegerField()
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        app_label = "labs"
        verbose_name_plural = "requisition priorities"
        ordering = ("-rank", "id")
        constraints = [models.UniqueConstraint(Lower("name"), name="requisitionpriority_name_ci_uniq")]

    def __str__(self) -> str:
        return self.name


class Requisition(TimeStampedModel, UserStampedModel):
    """A lab requisition (RQN-000042): goods the lab asks for and receives, by one sourcing channel.

    Lab Mango is the requesting and receiving side only: it drafts the request, sends it to the company,
    records the company's references (request/ticket and PO numbers) and confirms receipt with evidence.
    """

    supplier = models.CharField(
        max_length=255,
        blank=True,
        help_text=_("Suggested supplier in the request; the vendor the company bought from once known."),
    )
    purchase_order_number = models.CharField(
        max_length=100, blank=True, default="", help_text=_("PO number issued by the company to the vendor.")
    )
    company_request_number = models.CharField(
        max_length=100,
        blank=True,
        default="",
        help_text=_("Reference of this request in the company procurement system (PR / ticket number)."),
    )
    sourcing_channel = models.CharField(
        max_length=32,
        choices=SourcingChannel.choices,
        default=SourcingChannel.COMPANY_PROCUREMENT,
        help_text=_("How the goods reach the lab; fixed once the request leaves draft."),
    )
    loan_return_date = models.DateField(
        null=True, blank=True, help_text=_("Loan channel: date the equipment must be returned to the lender.")
    )
    source_department = models.ForeignKey(
        "labs.Department",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="+",
        help_text=_(
            "Internal transfer: the department the goods come from (required before the transfer is approved)."
        ),
    )
    source_group = models.ForeignKey(
        "labs.Group",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="+",
        help_text=_("Internal transfer: the group of the source department the goods come from (optional)."),
    )
    source_user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="+",
        help_text=_("Internal transfer: the Lab Mango user the goods come from."),
    )
    source_name = models.CharField(
        max_length=255,
        blank=True,
        default="",
        help_text=_("Internal transfer: a team or person outside Lab Mango the goods come from (typed in)."),
    )
    needed_by_date = models.DateField(null=True, blank=True, help_text=_("Date the lab needs the goods."))
    submitted_at = models.DateTimeField(
        null=True, blank=True, help_text=_("When the request was sent to the company.")
    )
    request_date = models.DateField()
    currency = models.CharField(
        max_length=3,
        default=default_currency,
        validators=[validate_currency_code],
        help_text=_("ISO 4217 currency code."),
    )
    total_amount = models.DecimalField(
        max_digits=14,
        decimal_places=2,
        validators=[MinValueValidator(Decimal("0.00"))],
        help_text=_("Agreed total requisition amount."),
    )
    status = models.CharField(max_length=20, choices=RequisitionStatus.choices, default=RequisitionStatus.DRAFT)
    notes = models.TextField(blank=True, default="")
    version = models.PositiveIntegerField(default=1)
    amendment_number = models.PositiveIntegerField(
        default=0, help_text=_("How many times the order was amended after it was committed (0: never).")
    )
    returned_at = models.DateTimeField(
        null=True, blank=True, help_text=_("Loan channel: when the equipment was handed back to the lender.")
    )

    @property
    def requisition_number(self) -> str:
        """Requisition number shown on screen and printed on the form (``RQN-000042``)."""
        return f"RQN-{self.pk:06d}"

    @property
    def items_total(self) -> Decimal:
        """Sum of quantity x unit price of all lines (compare with ``total_amount``)."""
        return sum((item.quantity * item.unit_price for item in self.items.all()), Decimal("0.00"))

    @property
    def is_balanced(self) -> bool:
        return self.items_total == self.total_amount

    def __str__(self) -> str:
        return f"{self.purchase_order_number or self.pk} - {self.supplier}"

    class Meta:
        app_label = "labs"
        ordering = ("-request_date", "-id")
        constraints = [
            models.CheckConstraint(condition=Q(total_amount__gte=0), name="requisition_total_nonnegative"),
            # Only an internal transfer names a source: a department (and group), a user, or a typed-in name; a group
            # is always of the named department (checked by the commands, which keep ``supplier`` as its label).
            models.CheckConstraint(
                condition=Q(sourcing_channel="internal_transfer")
                | (
                    Q(source_department__isnull=True)
                    & Q(source_group__isnull=True)
                    & Q(source_user__isnull=True)
                    & Q(source_name="")
                ),
                name="requisition_source_only_for_transfers",
            ),
            models.CheckConstraint(
                condition=(Q(source_department__isnull=True) & Q(source_user__isnull=True))
                | (Q(source_department__isnull=True) & Q(source_name=""))
                | (Q(source_user__isnull=True) & Q(source_name="")),
                name="requisition_source_single_kind",
            ),
            models.CheckConstraint(
                condition=Q(source_group__isnull=True) | Q(source_department__isnull=False),
                name="requisition_source_group_has_department",
            ),
        ]
        indexes = [
            models.Index(fields=("request_date",), name="request_date_idx"),
            models.Index(fields=("status", "request_date"), name="requisition_status_date_idx"),
        ]


class LineCloseReason(models.TextChoices):
    """Why the outstanding units of a line will never arrive (recorded with the supplier's or company's notice)."""

    OUT_OF_STOCK = "out_of_stock", _("Out of stock")
    NO_VENDOR = "no_vendor", _("No vendor can supply it")
    DISCONTINUED = "discontinued", _("Discontinued")
    SHORT_DELIVERY = "short_delivery", _("Short delivery accepted")
    SUPPLIER_CANCELLED = "supplier_cancelled", _("Cancelled by the supplier or company")
    NOT_NEEDED = "not_needed", _("No longer needed")
    OTHER = "other", _("Other")


class RequisitionItem(TimeStampedModel, UserStampedModel):
    requisition = models.ForeignKey(Requisition, related_name="items", on_delete=models.PROTECT)
    description = models.CharField(max_length=255)
    quantity = models.PositiveIntegerField(default=1, validators=[MinValueValidator(1)])
    unit_price = models.DecimalField(
        max_digits=14,
        decimal_places=2,
        validators=[MinValueValidator(Decimal("0.00"))],
    )
    notes = models.TextField(blank=True, default="")
    purpose = models.TextField(null=True, blank=True)
    priority = models.ForeignKey(
        RequisitionPriority,
        related_name="requisition_items",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
    )
    unit = models.CharField(max_length=32, null=True, blank=True)
    version = models.PositiveIntegerField(default=1)
    quantity_closed = models.PositiveIntegerField(
        default=0,
        help_text=_(
            "Units that will not be delivered (closed short with a reason); they no longer count as outstanding."
        ),
    )
    close_reason = models.CharField(
        max_length=32,
        choices=LineCloseReason.choices,
        blank=True,
        default="",
        help_text=_("Why the closed units will not arrive (the latest closure); empty while nothing is closed."),
    )
    replaces = models.ForeignKey(
        "self",
        related_name="replacements",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        help_text=_("The line of the same requisition this line replaces (out of stock, no vendor, discontinued)."),
    )

    class Meta:
        app_label = "labs"
        ordering = ("id",)
        indexes = [
            models.Index(fields=("requisition",), name="rqn_item_requisition_idx"),
        ]
        constraints = [
            models.CheckConstraint(condition=Q(quantity__gte=1), name="requisition_item_quantity_positive"),
            models.CheckConstraint(condition=Q(unit_price__gte=0), name="requisition_item_price_nonnegative"),
            models.CheckConstraint(
                condition=Q(quantity_closed__lte=models.F("quantity")), name="requisition_item_closed_within_quantity"
            ),
            models.CheckConstraint(
                condition=Q(quantity_closed=0) | ~Q(close_reason=""), name="requisition_item_closed_has_reason"
            ),
            models.CheckConstraint(condition=~Q(replaces=models.F("id")), name="requisition_item_not_self_replacing"),
        ]


class RequisitionItemResource(TimeStampedModel, UserStampedModel):
    """Allocates a requisition line's acquisition cost to one physical resource."""

    requisition_item = models.ForeignKey(
        RequisitionItem,
        related_name="resource_allocations",
        on_delete=models.PROTECT,
    )
    resource_type = models.ForeignKey(
        ContentType,
        related_name="requisition_item_resources",
        on_delete=models.PROTECT,
        limit_choices_to=Q(
            app_label__in={app for app, _ in REQUISITION_RESOURCE_MODELS},
            model__in={model for _, model in REQUISITION_RESOURCE_MODELS},
        ),
    )
    resource_id = models.PositiveBigIntegerField()
    resource = GenericForeignKey("resource_type", "resource_id")
    acquisition_price = models.DecimalField(
        max_digits=14,
        decimal_places=2,
        validators=[MinValueValidator(Decimal("0.00"))],
    )

    def clean(self) -> None:
        super().clean()

        errors = {}
        if self.resource_type_id:
            model_label = (self.resource_type.app_label, self.resource_type.model)
            model = self.resource_type.model_class()
            if model_label not in REQUISITION_RESOURCE_MODELS:
                errors["resource_type"] = "This resource type cannot be allocated to a requisition item."
            elif model is not None and resource_root_model(model) is not model:
                errors["resource_type"] = "Use the root resource model (e.g. Equipment)."
            elif self.resource_id is not None and self.resource is None:
                errors["resource_id"] = "The referenced resource does not exist."

        if not self.requisition_item_id:
            if errors:
                raise ValidationError(errors)
            return

        allocations = RequisitionItemResource.objects.filter(requisition_item_id=self.requisition_item_id)
        if self.pk:
            allocations = allocations.exclude(pk=self.pk)

        allocation_count = allocations.count() + 1
        if allocation_count > self.requisition_item.quantity:
            errors["requisition_item"] = "Allocated resources exceed the requisition line quantity."

        allocated_value = (
            sum(allocation.acquisition_price for allocation in allocations.only("acquisition_price"))
            + self.acquisition_price
        )
        line_value = self.requisition_item.quantity * self.requisition_item.unit_price
        if allocated_value > line_value:
            errors["acquisition_price"] = "Allocated acquisition cost exceeds the requisition line value."

        if errors:
            raise ValidationError(errors)

    class Meta:
        app_label = "labs"
        ordering = ("id",)
        indexes = [
            models.Index(
                fields=("resource_type", "resource_id"),
                name="requisition_item_resource_idx",
            ),
        ]
        constraints = [
            models.UniqueConstraint(
                fields=("resource_type", "resource_id"),
                name="requisition_resource_unique",
            ),
            models.CheckConstraint(
                condition=Q(acquisition_price__gte=0),
                name="requisition_item_resource_price_nonnegative",
            ),
        ]


class RequisitionTransaction(TimeStampedModel, UserStampedModel):
    """A settled payment or refund associated with a requisition."""

    requisition = models.ForeignKey(Requisition, related_name="transactions", on_delete=models.PROTECT)
    transaction_type = models.CharField(max_length=10, choices=PaymentTransactionType.choices)
    amount = models.DecimalField(
        max_digits=14,
        decimal_places=2,
        validators=[MinValueValidator(Decimal("0.01"))],
    )
    settled_at = models.DateTimeField()
    reference = models.CharField(
        max_length=255,
        blank=True,
        default="",
        help_text=_("Invoice, receipt, bank transaction, or refund reference."),
    )
    notes = models.TextField(blank=True, default="")

    class Meta:
        app_label = "labs"
        ordering = ("-settled_at", "-id")
        indexes = [
            models.Index(fields=("requisition", "settled_at"), name="rqn_txn_requisition_idx"),
            models.Index(fields=("settled_at",), name="requisition_txn_settled_idx"),
        ]
        constraints = [
            models.CheckConstraint(condition=Q(amount__gt=0), name="requisition_txn_amount_positive"),
        ]


class RequisitionIdempotencyRecord(models.Model):
    """Credential-scoped ``Idempotency-Key`` replay state for procurement and expense creates.

    Written by ``core.labs.features.base.idempotency``; never stores credentials (API keys are hashed).
    """

    credential_ref = models.CharField(max_length=128)
    key = models.CharField(max_length=64)
    method = models.CharField(max_length=8)
    path = models.CharField(max_length=512)
    body_hash = models.CharField(max_length=64)
    state = models.CharField(max_length=16, choices=(("in_progress", "In progress"), ("completed", "Completed")))
    status_code = models.PositiveSmallIntegerField(null=True, blank=True)
    response_body = models.JSONField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    expires_at = models.DateTimeField()

    class Meta:
        app_label = "labs"
        constraints = [
            models.UniqueConstraint(fields=("credential_ref", "key"), name="requisition_idempotency_cred_key_uniq"),
            models.CheckConstraint(
                condition=Q(state="in_progress", status_code__isnull=True, response_body__isnull=True)
                | Q(state="completed", status_code__isnull=False, response_body__isnull=False),
                name="requisition_idempotency_state_result",
            ),
        ]
        indexes = [models.Index(fields=("expires_at",), name="rqn_idempotency_exp_idx")]


class RequisitionAuditAction(models.TextChoices):
    CREATE = "create", _("Create")
    UPDATE = "update", _("Update")
    DELETE = "delete", _("Delete")
    TRANSITION = "transition", _("Status transition")
    RECEIVE = "receive", _("Goods received")
    ATTACH = "attach", _("Document attached")
    VOID = "void", _("Voided")
    REPRICE = "reprice", _("Price revision")
    ALLOCATE = "allocate", _("Resource allocated")
    TRANSACTION = "transaction", _("Payment or refund")
    ACCESS = "access", _("Collaborator access changed")
    CLOSE = "close", _("Outstanding quantity closed")
    RELEASE = "release", _("Resource allocation removed")
    APPROVAL = "approval", _("Approval requested or decided")
    LOAN_RETURN = "loan_return", _("Returned to lender")
    AMEND = "amend", _("Order amended")
    REPLACE = "replace", _("Line replaced")


class RequisitionAuditEvent(models.Model):
    """Append-only, attributable, tamper-evident record of each requisition mutation.

    Rows are never updated or deleted (a PostgreSQL trigger rejects it, except clearing ``actor`` when the
    user account is removed). Each row stores ``event_hash = sha256(prev_hash + canonical payload)`` so a
    modified or removed row breaks the per-requisition chain (``verify_requisition_audit_chain``).
    """

    requisition = models.ForeignKey(Requisition, related_name="audit_events", on_delete=models.PROTECT)
    item_id = models.PositiveBigIntegerField(null=True, blank=True)
    action = models.CharField(max_length=16, choices=RequisitionAuditAction.choices)
    entity_type = models.CharField(max_length=32, blank=True, default="")
    entity_id = models.PositiveBigIntegerField(null=True, blank=True)
    actor = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        related_name="requisition_audit_events",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
    )
    actor_ref = models.CharField(
        max_length=255,
        blank=True,
        default="",
        help_text=_("Immutable actor label captured at the time of the event (survives account removal)."),
    )
    credential_ref = models.CharField(max_length=128, null=True, blank=True)
    request_id = models.CharField(max_length=128)
    reason = models.TextField(blank=True, default="")
    before = models.JSONField(null=True, blank=True)
    after = models.JSONField(null=True, blank=True)
    # Set by the command before hashing (not auto_now_add) so the stored instant is part of the hash.
    occurred_at = models.DateTimeField(default=timezone.now, editable=False)
    prev_hash = models.CharField(max_length=64, blank=True, default="")
    event_hash = models.CharField(max_length=64)

    class Meta:
        app_label = "labs"
        ordering = ("occurred_at", "id")
        indexes = [
            models.Index(fields=("requisition", "occurred_at"), name="requisition_audit_time_idx"),
        ]
        constraints = [
            # Every event is part of the chain: a row without a SHA-256 hash cannot be stored.
            models.CheckConstraint(condition=Q(event_hash__regex=r"^[0-9a-f]{64}$"), name="rqn_audit_event_hashed"),
        ]
