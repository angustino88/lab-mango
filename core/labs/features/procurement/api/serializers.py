from django.contrib.contenttypes.models import ContentType
from drf_spectacular.utils import extend_schema_field, extend_schema_serializer
from rest_framework import serializers

from core.common.api import AppModelSerializer
from core.common.api.money import MoneyField
from core.common.api.summary_serializers import ChoiceSerializer, choice_field, embedded_resource, to_choice
from core.labs.features.procurement import public
from core.labs.models import (
    Purchase,
    PurchaseAuditEvent,
    PurchaseDocument,
    PurchaseItem,
    PurchaseItemResource,
    PurchasePriority,
    PurchaseReceipt,
    PurchaseReceiptLine,
    PurchaseTransaction,
    SourcingChannel,
)
from core.labs.models.finance.billing import default_currency
from core.labs.models.procurement.purchase import PURCHASE_RESOURCE_MODELS

RESOURCE_KIND_MODELS = {
    model: model
    for model in ("bench", "equipment", "license", "station")
    if ("labs", model) in PURCHASE_RESOURCE_MODELS
}


_MONEY_SCHEMA = {
    "type": "object",
    "properties": {
        "amount": {"type": "string", "pattern": r"^-?[0-9]+(\.[0-9]+)?$"},
        "currency": {"type": "string", "description": "Purchase currency code."},
    },
    "required": ["amount", "currency"],
    "additionalProperties": False,
}


class PurchaseItemSerializer(AppModelSerializer):
    unit_price = MoneyField(
        amount="unit_price", currency="purchase.currency", min_value=0, write_only=True, required=False
    )
    purpose = serializers.CharField(max_length=2_000, required=False, allow_blank=False, allow_null=True)
    priority_id = serializers.IntegerField(min_value=1, required=False, allow_null=True, write_only=True)
    unit = serializers.CharField(max_length=32, required=False, allow_blank=False, allow_null=True)

    class Meta:
        model = PurchaseItem
        fields = (
            "id",
            "description",
            "quantity",
            "unit_price",
            "notes",
            "purpose",
            "priority_id",
            "unit",
            "created_at",
        )
        read_only_fields = ("id", "created_at")

    def validate(self, attrs):
        return _validate_priority_ids(attrs)


def _validate_priority_ids(attrs):
    priority_id = attrs.get("priority_id")
    if priority_id is not None and not PurchasePriority.objects.filter(pk=priority_id, is_active=True).exists():
        raise serializers.ValidationError({"priority_id": "Select an active purchase priority."})
    return attrs


class PurchaseItemReadSerializer(AppModelSerializer):
    purchase = serializers.SerializerMethodField()
    unit_price = MoneyField(amount="unit_price", currency="purchase.currency", read_only=True)
    # Legacy lines keep unknown purpose/unit as null (design D6), so the read contract is nullable.
    purpose = serializers.CharField(read_only=True, allow_null=True)
    unit = serializers.CharField(read_only=True, allow_null=True)
    line_value = serializers.SerializerMethodField()
    priority = serializers.SerializerMethodField()
    quantity_accepted = serializers.SerializerMethodField()
    quantity_rejected = serializers.SerializerMethodField()
    allocated_count = serializers.SerializerMethodField()

    class Meta:
        model = PurchaseItem
        fields = (
            "id", "purchase", "description", "quantity", "unit", "unit_price", "line_value",
            "priority", "purpose", "notes", "quantity_accepted", "quantity_rejected", "allocated_count", "created_at",
        )
        read_only_fields = fields

    def _progress(self, obj, name: str) -> int:
        # List/detail selectors annotate these; a freshly created line has no receipts or allocations yet.
        return int(getattr(obj, name, 0) or 0)

    def get_quantity_accepted(self, obj) -> int:
        return self._progress(obj, "quantity_accepted")

    def get_quantity_rejected(self, obj) -> int:
        return self._progress(obj, "quantity_rejected")

    def get_allocated_count(self, obj) -> int:
        return self._progress(obj, "allocated_count")

    @extend_schema_field(serializers.DictField(child=serializers.JSONField()))
    def get_purchase(self, obj) -> dict[str, int | str]:
        return {"id": obj.purchase_id, "name": obj.purchase.purchase_order_number or str(obj.purchase_id)}

    @extend_schema_field(_MONEY_SCHEMA)
    def get_line_value(self, obj) -> dict[str, str]:
        return {"amount": format(obj.quantity * obj.unit_price, ".2f"), "currency": obj.purchase.currency}

    def get_priority(self, obj) -> dict[str, int | str] | None:
        if obj.priority is None:
            return None
        return {"id": obj.priority_id, "code": obj.priority.code, "name": obj.priority.name}


class PurchasePriorityOptionSerializer(serializers.Serializer):
    id = serializers.IntegerField(read_only=True)
    code = serializers.CharField(read_only=True)
    name = serializers.CharField(read_only=True)


class PurchasePriorityQuerySerializer(serializers.Serializer):
    include_inactive = serializers.ChoiceField(choices=("true", "false"), required=False, default="false")


class PurchaseDraftHeaderInputSerializer(serializers.Serializer):
    supplier = serializers.CharField(max_length=255, required=False, allow_blank=True)
    needed_by_date = serializers.DateField(required=False, allow_null=True)
    sourcing_channel = serializers.ChoiceField(choices=SourcingChannel.choices, required=False)
    loan_return_date = serializers.DateField(required=False, allow_null=True)
    purchase_date = serializers.DateField(required=False)
    purchase_order_number = serializers.CharField(max_length=100, required=False, allow_blank=True)
    total = MoneyField(amount="total_amount", currency="currency", min_value=0, required=False)
    notes = serializers.CharField(max_length=2000, required=False, allow_blank=True, allow_null=False)


class DraftLineInputSerializer(serializers.Serializer):
    description = serializers.CharField(max_length=255, allow_blank=False)
    quantity = serializers.IntegerField(min_value=1, max_value=1_000_000)
    unit_price = MoneyField(amount="unit_price", currency="purchase.currency", min_value=0)
    notes = serializers.CharField(max_length=2_000, required=False, allow_blank=True)
    purpose = serializers.CharField(max_length=2_000, required=False, allow_blank=False, allow_null=True)
    priority_id = serializers.IntegerField(min_value=1, required=False, allow_null=True)
    unit = serializers.CharField(max_length=32, required=False, allow_blank=False, allow_null=True)

    def validate(self, attrs):
        return _validate_priority_ids(attrs)


class DraftLinePatchInputSerializer(serializers.Serializer):
    description = serializers.CharField(max_length=255, required=False, allow_blank=False)
    quantity = serializers.IntegerField(min_value=1, max_value=1_000_000, required=False)
    unit_price = MoneyField(amount="unit_price", currency="purchase.currency", min_value=0, required=False)
    notes = serializers.CharField(max_length=2_000, required=False, allow_blank=True)
    purpose = serializers.CharField(max_length=2_000, required=False, allow_blank=False, allow_null=True)
    priority_id = serializers.IntegerField(min_value=1, required=False, allow_null=True)
    unit = serializers.CharField(max_length=32, required=False, allow_blank=False, allow_null=True)

    def validate(self, attrs):
        return _validate_priority_ids(attrs)


CHANNEL_CHOICES = SourcingChannel.choices


def channel_status_choice(obj) -> dict[str, str] | None:
    """Status with the channel's wording (e.g. "ordered" reads "Donation accepted" for a donation)."""
    return to_choice(obj.status, public.channel_policy(obj.sourcing_channel).status_labels.items())


def channel_choice(obj) -> dict[str, str] | None:
    return to_choice(obj.sourcing_channel, CHANNEL_CHOICES)


PRICING_STATUS_CHOICES = (
    ("priced", "Priced"),
    ("partially_priced", "Partially priced"),
    ("unpriced", "Price not yet known"),
)
# Order in which allowed transitions are listed; labels come from the purchase's channel policy.
TRANSITION_CHOICES = (
    ("submitted", "Send to company"),
    ("ordered", "Ordered"),
    ("draft", "Return to draft"),
    ("cancelled", "Cancel"),
)


class ReceivingSummarySerializer(serializers.Serializer):
    ordered_quantity = serializers.IntegerField(read_only=True)
    accepted_quantity = serializers.IntegerField(read_only=True)
    rejected_quantity = serializers.IntegerField(read_only=True)
    outstanding_quantity = serializers.IntegerField(read_only=True)
    allocated_quantity = serializers.IntegerField(read_only=True)
    active_receipt_count = serializers.IntegerField(read_only=True)
    voided_receipt_count = serializers.IntegerField(read_only=True)
    active_document_count = serializers.IntegerField(read_only=True)
    pricing_status = ChoiceSerializer(read_only=True)


def receiving_summary_payload(summary) -> dict[str, int | str]:
    return {
        "ordered_quantity": summary.ordered_quantity,
        "accepted_quantity": summary.accepted_quantity,
        "rejected_quantity": summary.rejected_quantity,
        "outstanding_quantity": max(summary.ordered_quantity - summary.accepted_quantity, 0),
        "allocated_quantity": summary.allocated_quantity,
        "active_receipt_count": summary.active_receipt_count,
        "voided_receipt_count": summary.voided_receipt_count,
        "active_document_count": summary.active_document_count,
        "pricing_status": to_choice(summary.pricing_status, PRICING_STATUS_CHOICES),
    }


class PurchaseDetailSerializer(serializers.ModelSerializer):
    lines_total = serializers.SerializerMethodField()
    unpriced_line_count = serializers.SerializerMethodField()
    item_count = serializers.IntegerField(read_only=True)
    total = MoneyField(amount="total_amount", currency="currency", read_only=True)
    status = serializers.SerializerMethodField()
    created_at = serializers.DateTimeField(source="created", read_only=True)
    updated_at = serializers.DateTimeField(source="modified", read_only=True)
    receiving = serializers.SerializerMethodField()
    allowed_transitions = serializers.SerializerMethodField()
    channel = serializers.SerializerMethodField()
    lifecycle = serializers.SerializerMethodField()
    counterparty_label = serializers.SerializerMethodField()
    commit_evidence = serializers.SerializerMethodField()

    class Meta:
        model = Purchase
        fields = (
            "id", "supplier", "purchase_order_number", "company_request_number", "purchase_date", "needed_by_date",
            "submitted_at", "total", "status", "notes", "version", "item_count", "lines_total", "unpriced_line_count",
            "receiving", "allowed_transitions", "channel", "lifecycle", "counterparty_label", "commit_evidence",
            "loan_return_date", "created_at", "updated_at",
        )
        read_only_fields = fields

    @extend_schema_field(ChoiceSerializer)
    def get_status(self, obj) -> dict[str, str] | None:
        return channel_status_choice(obj)

    @extend_schema_field(ChoiceSerializer)
    def get_channel(self, obj) -> dict[str, str] | None:
        return channel_choice(obj)

    @extend_schema_field(ChoiceSerializer(many=True))
    def get_lifecycle(self, obj) -> list[dict[str, str] | None]:
        """The channel's main path, in order (cancelled is an exit, not a stage)."""
        policy = public.channel_policy(obj.sourcing_channel)
        order = ["draft", "submitted", "ordered", "received"]
        stages = [status for status in order if status in policy.status_labels]
        return [to_choice(status, policy.status_labels.items()) for status in stages]

    def get_counterparty_label(self, obj) -> str:
        """What ``supplier`` means in this channel: vendor, donor, source unit or lender."""
        return public.channel_policy(obj.sourcing_channel).counterparty_label

    @extend_schema_field(ChoiceSerializer(many=True))
    def get_commit_evidence(self, obj) -> list[dict[str, str] | None]:
        """Document types of which one must be attached before the request leaves draft (empty: none)."""
        types = public.channel_policy(obj.sourcing_channel).commit_evidence
        return [to_choice(value, PurchaseDocument._meta.get_field("document_type").choices) for value in sorted(types)]

    @extend_schema_field(_MONEY_SCHEMA)
    def get_lines_total(self, obj) -> dict[str, str]:
        return {"amount": format(obj.items_total, ".2f"), "currency": obj.currency}

    def get_unpriced_line_count(self, obj) -> int:
        return obj.items.filter(unit_price=0).count()

    @extend_schema_field(ReceivingSummarySerializer)
    def get_receiving(self, obj) -> dict[str, int | str]:
        return receiving_summary_payload(public.get_receiving_summary(obj))

    @extend_schema_field(ChoiceSerializer(many=True))
    def get_allowed_transitions(self, obj) -> list[dict[str, str] | None]:
        policy = public.channel_policy(obj.sourcing_channel)
        allowed = public.allowed_transitions(obj.sourcing_channel, obj.status)
        order = [value for value, _label in TRANSITION_CHOICES]
        return [to_choice(value, policy.action_labels.items()) for value in order if value in allowed]


class PurchaseDraftHeaderOutputSerializer(serializers.ModelSerializer):
    total = MoneyField(amount="total_amount", currency="currency", read_only=True)
    status = serializers.SerializerMethodField()
    channel = serializers.SerializerMethodField()

    @extend_schema_field(ChoiceSerializer)
    def get_status(self, obj) -> dict[str, str] | None:
        return channel_status_choice(obj)

    @extend_schema_field(ChoiceSerializer)
    def get_channel(self, obj) -> dict[str, str] | None:
        return channel_choice(obj)

    class Meta:
        model = Purchase
        fields = (
            "id", "supplier", "purchase_order_number", "company_request_number", "purchase_date", "needed_by_date",
            "total", "status", "channel", "loan_return_date", "notes", "version",
        )
        read_only_fields = fields


class PurchaseItemDetailSerializer(PurchaseItemReadSerializer):
    version = serializers.IntegerField(read_only=True)

    class Meta(PurchaseItemReadSerializer.Meta):
        fields = (*PurchaseItemReadSerializer.Meta.fields, "version")
        read_only_fields = fields


class PurchaseSerializer(AppModelSerializer):
    items = PurchaseItemSerializer(
        many=True,
        required=False,
        write_only=True,
    )
    status = serializers.SerializerMethodField(read_only=True)
    sourcing_channel = serializers.ChoiceField(
        choices=SourcingChannel.choices,
        required=False,
        write_only=True,
        help_text="How the goods reach the lab (default company_procurement); read back as `channel`.",
    )
    channel = serializers.SerializerMethodField(read_only=True)
    lines_total = serializers.SerializerMethodField(read_only=True)
    total = MoneyField(
        amount="total_amount",
        currency="currency",
        min_value=0,
        required=False,
        help_text="Agreed total. Omit (or send 0.00) when the price is not yet known; revise it later.",
    )
    item_count = serializers.SerializerMethodField(read_only=True)

    class Meta:
        model = Purchase
        fields = (
            "id",
            "supplier",
            "purchase_order_number",
            "company_request_number",
            "purchase_date",
            "needed_by_date",
            "sourcing_channel",
            "channel",
            "loan_return_date",
            "status",
            "total",
            "item_count",
            "lines_total",
            "notes",
            "created_at",
            "updated_at",
            "items",
        )
        read_only_fields = ("id", "created_at", "purchase_order_number", "company_request_number")
        extra_kwargs = {"supplier": {"help_text": "Suggested supplier (optional); the company chooses the vendor."}}

    @extend_schema_field(serializers.DictField(child=serializers.CharField()))
    def get_status(self, obj) -> dict[str, str]:
        return channel_status_choice(obj) or {"value": obj.status, "label": obj.get_status_display()}

    @extend_schema_field(ChoiceSerializer)
    def get_channel(self, obj) -> dict[str, str] | None:
        return channel_choice(obj)

    def validate(self, attrs):
        """Each line's unit price is in the purchase's currency (FMT-2); the line inputs carry no currency."""
        if "currency" not in attrs:
            # Price not yet known (no ``total``): use the default purchase currency; lines must match it.
            first_line_currency = next((item.get("currency") for item in attrs.get("items", ()) if item.get("currency")), None)
            attrs["currency"] = first_line_currency or default_currency()
        currency = attrs.get("currency")
        for index, item in enumerate(attrs.get("items", ())):
            if item.pop("currency", currency) != currency:
                raise serializers.ValidationError({f"items[{index}].unit_price": f"Use the purchase currency, {currency}."})
        return attrs

    @extend_schema_field(_MONEY_SCHEMA)
    def get_lines_total(self, obj) -> dict[str, str]:
        """Sum of quantity × estimated unit price; uses the list's prefetched lines (no extra query)."""
        return {"amount": format(obj.items_total, ".2f"), "currency": obj.currency}

    def get_item_count(self, obj) -> int:
        if hasattr(obj, "item_count"):
            return obj.item_count
        if hasattr(obj, "_prefetched_objects_cache") and "items" in obj._prefetched_objects_cache:
            return len(obj.items.all())
        return obj.items.count()


@extend_schema_serializer(
    component_name="PurchaseItemResourceCreate",
    description="Allocate a physical or license resource to a purchase item using its stable resource_kind.",
)
class PurchaseItemResourceCreateSerializer(AppModelSerializer):
    resource_kind = serializers.ChoiceField(
        choices=tuple(RESOURCE_KIND_MODELS),
        required=True,
        write_only=True,
        help_text="Stable resource kind (bench, equipment, license, or station).",
    )
    resource_id = serializers.IntegerField(min_value=1)
    acquisition_price = MoneyField(
        amount="acquisition_price", currency="purchase_item.purchase.currency", min_value=0, write_only=True
    )

    class Meta:
        model = PurchaseItemResource
        fields = ("resource_kind", "resource_id", "acquisition_price")

    def validate(self, attrs):
        attrs = super().validate(attrs)
        resource_kind = attrs["resource_kind"]
        model = RESOURCE_KIND_MODELS[resource_kind]
        if ("labs", model) not in PURCHASE_RESOURCE_MODELS:
            raise serializers.ValidationError({"resource_kind": "Unsupported resource kind."})
        kind_content_type = ContentType.objects.filter(app_label="labs", model=model).first()
        if kind_content_type is None:
            raise serializers.ValidationError({"resource_kind": "Resource kind is unavailable."})
        attrs["resource_type_id"] = kind_content_type.pk
        return attrs


class PurchaseItemResourceSerializer(AppModelSerializer):
    purchase_item = serializers.SerializerMethodField(read_only=True)
    resource = serializers.SerializerMethodField(read_only=True)
    resource_kind = serializers.SerializerMethodField(read_only=True)
    acquisition_price = serializers.SerializerMethodField(read_only=True)

    class Meta:
        model = PurchaseItemResource
        fields = (
            "id",
            "purchase_item",
            "resource",
            "resource_kind",
            "acquisition_price",
            "created_at",
        )
        read_only_fields = fields

    def get_purchase_item(self, obj) -> dict[str, int | str]:
        return {"id": obj.purchase_item_id, "name": obj.purchase_item.description}

    def get_resource(self, obj) -> dict[str, int | str] | None:
        resource = obj.resource
        if resource is None:
            return None
        return {"id": resource.pk, "name": getattr(resource, "name", str(resource))}

    @extend_schema_field(ChoiceSerializer)
    def get_resource_kind(self, obj) -> dict[str, str] | None:
        return to_choice(obj.resource_type.model)

    @extend_schema_field(_MONEY_SCHEMA)
    def get_acquisition_price(self, obj) -> dict[str, str]:
        purchase = obj.purchase_item.purchase
        return {"amount": format(obj.acquisition_price, "f"), "currency": purchase.currency}


class PurchaseTransactionWriteSerializer(serializers.ModelSerializer):
    """Write payload (RW-1). The purchase is taken from the URL, never from the body."""

    total = MoneyField(currency="purchase.currency", help_text="In the purchase's currency.")

    class Meta:
        model = PurchaseTransaction
        fields = ("transaction_type", "total", "settled_at", "reference", "notes")
        extra_kwargs = {
            "transaction_type": {"required": True},
            "settled_at": {"required": True},
        }


class PurchaseTransactionSerializer(AppModelSerializer):
    """Read shape; ``transaction_type`` is ``{value, label}`` (ENU-1)."""

    purchase = serializers.SerializerMethodField(read_only=True)
    transaction_type = choice_field(PurchaseTransaction._meta.get_field("transaction_type").choices)
    total = MoneyField(currency="purchase.currency", read_only=True)

    class Meta:
        model = PurchaseTransaction
        fields = (
            "id",
            "purchase",
            "transaction_type",
            "total",
            "settled_at",
            "reference",
            "notes",
            "created_at",
        )
        read_only_fields = fields

    def get_purchase(self, obj) -> dict[str, int | str]:
        return {"id": obj.purchase_id, "name": obj.purchase.purchase_order_number or str(obj.purchase_id)}


# --- Receiving, evidence documents, lifecycle and audit -----------------------------------------------------


def _user_ref(user) -> dict[str, int | str] | None:
    if user is None:
        return None
    return {"id": user.pk, "name": getattr(user, "display_name", "") or user.get_username()}


_USER_REF_SCHEMA = {
    "type": "object",
    "nullable": True,
    "properties": {"id": {"type": "integer"}, "name": {"type": "string"}},
    "required": ["id", "name"],
}
_REF_SCHEMA = {
    "type": "object",
    "nullable": True,
    "properties": {"id": {"type": "integer"}, "name": {"type": "string"}},
    "required": ["id", "name"],
}


class PurchaseStatusTransitionInputSerializer(serializers.Serializer):
    to_status = serializers.ChoiceField(choices=("submitted", "ordered", "draft", "cancelled"))
    reason = serializers.CharField(
        max_length=2_000,
        required=False,
        allow_blank=True,
        default="",
        help_text="Required to return a request to draft or to cancel it.",
    )
    company_request_number = serializers.CharField(
        max_length=100, required=False, allow_blank=True, help_text="Request / ticket number in the company system."
    )
    purchase_order_number = serializers.CharField(
        max_length=100, required=False, allow_blank=True, help_text="PO number the company issued to the vendor."
    )
    supplier = serializers.CharField(
        max_length=255, required=False, allow_blank=True, help_text="Vendor the company bought from."
    )


class PurchaseReferencesInputSerializer(serializers.Serializer):
    company_request_number = serializers.CharField(max_length=100, required=False, allow_blank=True)
    purchase_order_number = serializers.CharField(max_length=100, required=False, allow_blank=True)
    supplier = serializers.CharField(max_length=255, required=False, allow_blank=True)
    reason = serializers.CharField(
        max_length=2_000,
        required=False,
        allow_blank=True,
        default="",
        help_text="Required when an already recorded reference is corrected.",
    )


class PurchaseVoidInputSerializer(serializers.Serializer):
    reason = serializers.CharField(min_length=5, max_length=2_000)


class PurchaseDocumentUploadSerializer(serializers.Serializer):
    file = serializers.FileField(help_text="PDF, image, Office or text document; at most 25 MB.")
    document_type = serializers.ChoiceField(choices=PurchaseDocument._meta.get_field("document_type").choices)
    reference_number = serializers.CharField(max_length=100, required=False, allow_blank=True, default="")
    document_date = serializers.DateField(required=False, allow_null=True, default=None)
    description = serializers.CharField(max_length=500, required=False, allow_blank=True, default="")
    receipt_id = serializers.IntegerField(
        min_value=1,
        required=False,
        allow_null=True,
        default=None,
        help_text="Attach to an active goods receipt, e.g. the signed receipt record scanned after printing.",
    )


class PurchaseDocumentSerializer(serializers.ModelSerializer):
    document_type = choice_field(PurchaseDocument._meta.get_field("document_type").choices)
    receipt = serializers.SerializerMethodField()
    uploaded_by = serializers.SerializerMethodField()
    voided_by = serializers.SerializerMethodField()
    is_voided = serializers.BooleanField(read_only=True)
    download_url = serializers.SerializerMethodField()

    class Meta:
        model = PurchaseDocument
        fields = (
            "id", "document_type", "reference_number", "document_date", "description", "original_filename",
            "content_type", "size", "sha256", "receipt", "uploaded_by", "uploaded_at", "is_voided", "voided_at",
            "voided_by", "void_reason", "download_url",
        )
        read_only_fields = fields

    @extend_schema_field(_REF_SCHEMA)
    def get_receipt(self, obj) -> dict[str, int | str] | None:
        if obj.receipt_id is None:
            return None
        return {"id": obj.receipt_id, "name": obj.receipt.receipt_number}

    @extend_schema_field(_USER_REF_SCHEMA)
    def get_uploaded_by(self, obj) -> dict[str, int | str] | None:
        return _user_ref(obj.uploaded_by)

    @extend_schema_field(_USER_REF_SCHEMA)
    def get_voided_by(self, obj) -> dict[str, int | str] | None:
        return _user_ref(obj.voided_by)

    def get_download_url(self, obj) -> str:
        return f"/api/labs/purchases/{obj.purchase_id}/documents/{obj.pk}/download"


class PurchaseReceiptLineInputSerializer(serializers.Serializer):
    item_id = serializers.IntegerField(min_value=1)
    quantity_accepted = serializers.IntegerField(min_value=0, max_value=1_000_000)
    quantity_rejected = serializers.IntegerField(min_value=0, max_value=1_000_000, required=False, default=0)
    serial_numbers = serializers.ListField(
        child=serializers.CharField(max_length=100), required=False, default=list, max_length=1_000
    )
    condition_notes = serializers.CharField(max_length=2_000, required=False, allow_blank=True, default="")
    discrepancy = serializers.ChoiceField(
        choices=PurchaseReceiptLine._meta.get_field("discrepancy").choices,
        required=False,
        default="none",
        help_text="How the delivered goods differ from the ordered line; the ordered line itself is not changed.",
    )
    received_description = serializers.CharField(
        max_length=255,
        required=False,
        allow_blank=True,
        default="",
        help_text="What actually arrived (brand, model, specification). Required with a deviation unless notes say it.",
    )


class PurchaseReceiptInputSerializer(serializers.Serializer):
    received_at = serializers.DateTimeField()
    received_by_name = serializers.CharField(max_length=255, required=False, allow_blank=True, default="")
    carrier = serializers.CharField(max_length=255, required=False, allow_blank=True, default="")
    delivery_note_number = serializers.CharField(max_length=100, required=False, allow_blank=True, default="")
    notes = serializers.CharField(max_length=2_000, required=False, allow_blank=True, default="")
    lines = PurchaseReceiptLineInputSerializer(many=True, min_length=1, max_length=500)
    document_ids = serializers.ListField(
        child=serializers.IntegerField(min_value=1),
        min_length=1,
        max_length=50,
        help_text="Documents uploaded to this purchase beforehand; at least one must prove delivery.",
    )


@embedded_resource
class PurchaseReceiptLineSerializer(serializers.ModelSerializer):
    item = serializers.SerializerMethodField()
    discrepancy = choice_field(PurchaseReceiptLine._meta.get_field("discrepancy").choices)

    class Meta:
        model = PurchaseReceiptLine
        fields = (
            "id", "item", "quantity_accepted", "quantity_rejected", "serial_numbers", "condition_notes",
            "discrepancy", "received_description",
        )
        read_only_fields = fields

    @extend_schema_field(_REF_SCHEMA)
    def get_item(self, obj) -> dict[str, int | str]:
        return {"id": obj.purchase_item_id, "name": obj.purchase_item.description}


class PurchaseReceiptSerializer(serializers.ModelSerializer):
    receipt_number = serializers.CharField(read_only=True)
    recorded_by = serializers.SerializerMethodField()
    voided_by = serializers.SerializerMethodField()
    is_voided = serializers.BooleanField(read_only=True)
    lines = PurchaseReceiptLineSerializer(many=True, read_only=True)
    document_ids = serializers.SerializerMethodField()
    record_fingerprint = serializers.SerializerMethodField()
    signed_record_count = serializers.SerializerMethodField()
    record_url = serializers.SerializerMethodField()

    class Meta:
        model = PurchaseReceipt
        fields = (
            "id", "receipt_number", "sequence", "received_at", "received_by_name", "carrier",
            "delivery_note_number", "notes", "recorded_by", "recorded_at", "is_voided", "voided_at", "voided_by",
            "void_reason", "lines", "document_ids", "record_fingerprint", "signed_record_count", "record_url",
        )
        read_only_fields = fields

    @extend_schema_field(_USER_REF_SCHEMA)
    def get_recorded_by(self, obj) -> dict[str, int | str] | None:
        return _user_ref(obj.recorded_by)

    @extend_schema_field(_USER_REF_SCHEMA)
    def get_voided_by(self, obj) -> dict[str, int | str] | None:
        return _user_ref(obj.voided_by)

    def get_document_ids(self, obj) -> list[int]:
        return [document.pk for document in obj.documents.all()]

    def get_record_fingerprint(self, obj) -> str:
        """SHA-256 of the printed receipt record; printed on every page of the PDF."""
        return public.receipt_fingerprint(obj)

    def get_signed_record_count(self, obj) -> int:
        return public.signed_record_count(obj)

    def get_record_url(self, obj) -> str:
        return f"/api/labs/purchases/{obj.purchase_id}/receipts/{obj.pk}/record"


class PurchaseLinePriceInputSerializer(serializers.Serializer):
    item_id = serializers.IntegerField(min_value=1)
    unit_price = MoneyField(amount="unit_price", currency="currency", min_value=0)


class PurchasePriceRevisionInputSerializer(serializers.Serializer):
    reason = serializers.CharField(min_length=5, max_length=2_000)
    total = MoneyField(amount="total_amount", currency="currency", min_value=0, required=False)
    lines = PurchaseLinePriceInputSerializer(many=True, required=False, max_length=500)


class PurchaseAuditEventSerializer(serializers.ModelSerializer):
    action = choice_field(PurchaseAuditEvent._meta.get_field("action").choices)
    actor = serializers.SerializerMethodField()
    before = serializers.JSONField(read_only=True, allow_null=True)
    after = serializers.JSONField(read_only=True, allow_null=True)

    class Meta:
        model = PurchaseAuditEvent
        fields = (
            "id", "action", "entity_type", "entity_id", "item_id", "actor", "actor_ref", "request_id", "reason",
            "before", "after", "occurred_at", "prev_hash", "event_hash",
        )
        read_only_fields = fields

    @extend_schema_field(_USER_REF_SCHEMA)
    def get_actor(self, obj) -> dict[str, int | str] | None:
        return _user_ref(obj.actor)


class PurchaseAuditIntegritySerializer(serializers.Serializer):
    is_valid = serializers.BooleanField(source="valid", read_only=True)
    event_count = serializers.IntegerField(read_only=True)
    hashed_event_count = serializers.IntegerField(read_only=True)
    legacy_event_count = serializers.IntegerField(read_only=True)
    first_broken_event_id = serializers.IntegerField(read_only=True, allow_null=True)
    head_hash = serializers.CharField(read_only=True)
