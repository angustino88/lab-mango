from django.contrib.contenttypes.models import ContentType
from django.utils import timezone
from drf_spectacular.utils import extend_schema_field, extend_schema_serializer
from rest_framework import serializers

from core.common.api import AppModelSerializer
from core.common.api.filtering import QueryDateTimeField
from core.common.api.money import MoneyField
from core.common.api.pagination import PageNumberQuerySerializer
from core.common.api.summary_serializers import (
    ChoiceSerializer,
    UserReferenceSerializer,
    choice_field,
    embedded_resource,
    to_choice,
    user_reference,
)
from core.common.api.temporal_query import TemporalBoundField, TemporalRangeQueryMixin
from core.labs.features.base.blank_as_null import BlankAsNullMixin
from core.labs.features.base.serializers import NamedReferenceSerializer
from core.labs.features.currencies.public import get_default_currency
from core.labs.features.procurement import public
from core.labs.models import (
    RECEIPT_EVIDENCE_TYPES,
    GoodsReceipt,
    GoodsReceiptLine,
    LineCloseReason,
    Requisition,
    RequisitionAuditEvent,
    RequisitionCollaboratorRole,
    RequisitionDocument,
    RequisitionItem,
    RequisitionItemResource,
    RequisitionPriority,
    RequisitionTransaction,
    SourcingChannel,
)
from core.labs.models.procurement.requisition import REQUISITION_RESOURCE_MODELS

RESOURCE_KIND_MODELS = {
    model: model
    for model in ("bench", "equipment", "license", "station")
    if ("labs", model) in REQUISITION_RESOURCE_MODELS
}


_MONEY_SCHEMA = {
    "type": "object",
    "properties": {
        "amount": {"type": "string", "pattern": r"^-?[0-9]+(\.[0-9]+)?$"},
        "currency": {"type": "string", "description": "Requisition currency code."},
    },
    "required": ["amount", "currency"],
    "additionalProperties": False,
}


class RequisitionItemSerializer(AppModelSerializer):
    unit_price = MoneyField(
        amount="unit_price", currency="requisition.currency", min_value=0, write_only=True, required=False
    )
    purpose = serializers.CharField(max_length=2_000, required=False, allow_blank=False, allow_null=True)
    priority_id = serializers.IntegerField(min_value=1, required=False, allow_null=True, write_only=True)
    unit = serializers.CharField(max_length=32, required=False, allow_blank=False, allow_null=True)

    class Meta:
        model = RequisitionItem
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
    if priority_id is not None and not RequisitionPriority.objects.filter(pk=priority_id, is_active=True).exists():
        raise serializers.ValidationError({"priority_id": "Select an active requisition priority."})
    return attrs


class RequisitionItemReadSerializer(BlankAsNullMixin, AppModelSerializer):
    requisition = serializers.SerializerMethodField()
    unit_price = MoneyField(amount="unit_price", currency="requisition.currency", read_only=True)
    # A draft line may still lack a purpose (required before commit) and unit is optional, so both are nullable.
    purpose = serializers.CharField(read_only=True, allow_null=True)
    unit = serializers.CharField(read_only=True, allow_null=True)
    line_value = serializers.SerializerMethodField()
    priority = serializers.SerializerMethodField()
    quantity_accepted = serializers.SerializerMethodField()
    quantity_rejected = serializers.SerializerMethodField()
    allocated_count = serializers.SerializerMethodField()
    quantity_closed = serializers.IntegerField(read_only=True, help_text="Units closed as never coming.")
    # ENU-1 (audit E-12): why the closed units will not come; null while nothing is closed.
    close_reason = choice_field(LineCloseReason.choices, allow_null=True)
    replaces_id = serializers.IntegerField(
        read_only=True, allow_null=True, help_text="The line of this requisition that this line replaces."
    )
    replaced_by = serializers.SerializerMethodField()
    quantity_outstanding = serializers.SerializerMethodField()

    class Meta:
        model = RequisitionItem
        fields = (
            "id",
            "requisition",
            "description",
            "quantity",
            "unit",
            "unit_price",
            "line_value",
            "priority",
            "purpose",
            "notes",
            "quantity_accepted",
            "quantity_rejected",
            "quantity_closed",
            "close_reason",
            "replaces_id",
            "replaced_by",
            "quantity_outstanding",
            "allocated_count",
            "version",
            "created_at",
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

    def get_replaced_by(self, obj) -> list[int]:
        """Ids of the lines added to replace this one (out of stock, no vendor, discontinued)."""
        ids = getattr(obj, "replaced_by_ids", None)
        return list(ids) if ids is not None else []

    def get_quantity_outstanding(self, obj) -> int:
        """Units still expected: ordered, less accepted, less closed."""
        return max(obj.quantity - obj.quantity_closed - self._progress(obj, "quantity_accepted"), 0)

    @extend_schema_field(serializers.DictField(child=serializers.JSONField()))
    def get_requisition(self, obj) -> dict[str, int | str]:
        return {"id": obj.requisition_id, "name": obj.requisition.purchase_order_number or str(obj.requisition_id)}

    @extend_schema_field(_MONEY_SCHEMA)
    def get_line_value(self, obj) -> dict[str, str]:
        return {"amount": format(obj.quantity * obj.unit_price, ".2f"), "currency": obj.requisition.currency}

    @extend_schema_field(NamedReferenceSerializer(allow_null=True))
    def get_priority(self, obj) -> dict[str, int | str] | None:
        """A reference is ``{id, name}`` (REL-3, audit E-13); the code is on the priority options list."""
        if obj.priority is None:
            return None
        return {"id": obj.priority_id, "name": obj.priority.name}


class RequisitionPriorityOptionSerializer(serializers.Serializer):
    id = serializers.IntegerField(read_only=True)
    code = serializers.CharField(read_only=True)
    name = serializers.CharField(read_only=True)


class RequisitionPriorityQuerySerializer(serializers.Serializer):
    include_inactive = serializers.ChoiceField(choices=("true", "false"), required=False, default="false")


def _source_name_field(**kwargs):
    return serializers.CharField(
        **kwargs,
        max_length=255,
        required=False,
        allow_blank=True,
        help_text="Internal transfer only: a team or person outside Lab Mango the goods come from.",
    )


def _source_unit_id_field(what: str, **kwargs):
    return serializers.IntegerField(
        **kwargs,
        min_value=1,
        required=False,
        allow_null=True,
        help_text=f"Internal transfer only: the {what} the goods come from (an active one from requisitions/source-units).",
    )


class RequisitionDraftHeaderInputSerializer(serializers.Serializer):
    supplier = serializers.CharField(max_length=255, required=False, allow_blank=True)
    source_department_id = _source_unit_id_field("department")
    source_group_id = _source_unit_id_field("group (of that department)")
    source_user_id = _source_unit_id_field("Lab Mango user")
    source_name = _source_name_field()
    needed_by_date = serializers.DateField(required=False, allow_null=True)
    sourcing_channel = serializers.ChoiceField(choices=SourcingChannel.choices, required=False)
    loan_return_date = serializers.DateField(required=False, allow_null=True)
    request_date = serializers.DateField(required=False)
    purchase_order_number = serializers.CharField(max_length=100, required=False, allow_blank=True)
    total = MoneyField(amount="total_amount", currency="currency", min_value=0, required=False)
    notes = serializers.CharField(max_length=2000, required=False, allow_blank=True, allow_null=False)


class DraftLineInputSerializer(serializers.Serializer):
    description = serializers.CharField(max_length=255, allow_blank=False)
    quantity = serializers.IntegerField(min_value=1, max_value=1_000_000)
    unit_price = MoneyField(amount="unit_price", currency="requisition.currency", min_value=0)
    notes = serializers.CharField(max_length=2_000, required=False, allow_blank=True)
    purpose = serializers.CharField(max_length=2_000, required=False, allow_blank=False, allow_null=True)
    priority_id = serializers.IntegerField(min_value=1, required=False, allow_null=True)
    unit = serializers.CharField(max_length=32, required=False, allow_blank=False, allow_null=True)

    def validate(self, attrs):
        return _validate_priority_ids(attrs)


class DraftLinePatchInputSerializer(serializers.Serializer):
    description = serializers.CharField(max_length=255, required=False, allow_blank=False)
    quantity = serializers.IntegerField(min_value=1, max_value=1_000_000, required=False)
    unit_price = MoneyField(amount="unit_price", currency="requisition.currency", min_value=0, required=False)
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
# Order in which allowed transitions are listed; labels come from the requisition's channel policy.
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
    closed_quantity = serializers.IntegerField(read_only=True, help_text="Units closed as never coming.")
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
        "closed_quantity": summary.closed_quantity,
        "outstanding_quantity": summary.outstanding_quantity,
        "allocated_quantity": summary.allocated_quantity,
        "active_receipt_count": summary.active_receipt_count,
        "voided_receipt_count": summary.voided_receipt_count,
        "active_document_count": summary.active_document_count,
        "pricing_status": to_choice(summary.pricing_status, PRICING_STATUS_CHOICES),
    }


def person_payload(user) -> dict[str, int | str] | None:
    """A person on a requisition as the standard user relation ``{id, username, display_name}`` (REL-3)."""
    return user_reference(user) if user is not None else None


ACCESS_ROLE_CHOICES = (
    ("owner", "Owner"),
    ("editor", "Editor"),
    ("viewer", "Viewer"),
    ("receiver", "Storekeeper"),
    ("approver", "Approver"),
    ("auditor", "Auditor"),
    ("none", "No access"),
)


class RequisitionAccessSerializer(serializers.Serializer):
    """What the caller may do with this requisition (requisitions are private to the people listed in ``role``)."""

    role = serializers.SerializerMethodField(
        help_text=(
            "owner: created it; editor/viewer: shared with them; receiver: a storekeeper (sent requisitions); "
            "approver: asked to approve it; auditor: reads every requisition; none: no access."
        )
    )
    can_edit_draft = serializers.BooleanField(
        read_only=True, help_text="May change the header and lines and send or cancel it while it is a draft."
    )
    can_manage_collaborators = serializers.BooleanField(read_only=True)
    can_read = serializers.BooleanField(read_only=True)
    can_act = serializers.BooleanField(
        read_only=True,
        help_text="May send it, record references, prices, amendments, closures, allocations and payments.",
    )
    can_receive = serializers.BooleanField(
        read_only=True, help_text="May record goods receipts, delivery evidence and loan returns."
    )

    @extend_schema_field(ChoiceSerializer)
    def get_role(self, obj) -> dict[str, str] | None:
        return to_choice(obj.role, ACCESS_ROLE_CHOICES)


APPROVAL_STATUS_CHOICES = (
    ("not_requested", "Not requested"),
    ("pending", "Awaiting approval"),
    ("approved", "Approved"),
    ("rejected", "Rejected"),
    ("stale", "Draft changed since the request"),
)


class RequisitionApprovalSummarySerializer(serializers.Serializer):
    """Approval of the requisition before it is committed (segregation of duties)."""

    status = ChoiceSerializer(read_only=True)
    is_required = serializers.BooleanField(read_only=True, help_text="Committing needs an approved current version.")
    can_request = serializers.BooleanField(read_only=True)
    can_decide = serializers.BooleanField(read_only=True)
    requested_by = UserReferenceSerializer(read_only=True, allow_null=True)
    requested_at = serializers.DateTimeField(read_only=True, allow_null=True)
    approvers = UserReferenceSerializer(
        many=True, read_only=True, help_text="People asked to approve; only they may decide."
    )
    note = serializers.CharField(read_only=True)
    decided_by = UserReferenceSerializer(read_only=True, allow_null=True)
    decided_at = serializers.DateTimeField(read_only=True, allow_null=True)
    reason = serializers.CharField(read_only=True)


def approval_payload(requisition, user) -> dict[str, object]:
    state = public.approval_state(requisition)
    latest = state.latest
    pending = latest if latest is not None and latest.is_pending else None
    access = public.requisition_access(requisition, user)
    is_draft = requisition.status == "draft"
    return {
        "status": to_choice(state.status, APPROVAL_STATUS_CHOICES),
        "is_required": state.is_required,
        # A pending request can be asked again, e.g. of other approvers.
        "can_request": is_draft and access.can_edit_draft and state.status != "approved",
        "can_decide": bool(
            is_draft and state.status == "pending" and public.can_decide_approval(requisition, user, pending=pending)
        ),
        "requested_by": person_payload(latest.requested_by) if latest else None,
        "requested_at": latest.requested_at if latest else None,
        "approvers": [person_payload(user) for user in latest.approvers.all()] if latest else [],
        "note": latest.note if latest else "",
        "decided_by": person_payload(latest.decided_by) if latest else None,
        "decided_at": latest.decided_at if latest else None,
        "reason": latest.reason if latest else "",
    }


class OrganisationUnitRefSerializer(serializers.Serializer):
    """REL-3 relation to a labs department or group."""

    id = serializers.IntegerField(read_only=True)
    name = serializers.CharField(read_only=True)


class SourcePeopleQuerySerializer(serializers.Serializer):
    q = serializers.CharField(
        min_length=2, max_length=100, help_text="Name or username, at least 2 characters (email is not searched)."
    )


class SourceUnitOptionSerializer(serializers.Serializer):
    """An active department an internal transfer can come from, with its active groups."""

    id = serializers.IntegerField(read_only=True)
    name = serializers.CharField(read_only=True)
    groups = serializers.SerializerMethodField()

    @extend_schema_field(OrganisationUnitRefSerializer(many=True))
    def get_groups(self, obj) -> list[dict[str, object]]:
        return [{"id": pk, "name": name} for pk, name in obj.groups]


def unit_ref(unit) -> dict[str, object] | None:
    return {"id": unit.pk, "name": unit.name} if unit is not None else None


class SourceUnitFieldsMixin(serializers.Serializer):
    """Where an internal transfer comes from: a department (and group), a user, or a typed-in name (one kind).

    All empty for other channels.
    """

    source_department = serializers.SerializerMethodField()
    source_group = serializers.SerializerMethodField()
    source_user = serializers.SerializerMethodField()
    source_name = serializers.CharField(
        read_only=True, help_text="A team or person outside Lab Mango, typed in (empty otherwise)."
    )

    @extend_schema_field(UserReferenceSerializer(allow_null=True))
    def get_source_user(self, obj) -> dict[str, int | str] | None:
        return person_payload(obj.source_user)

    @extend_schema_field(OrganisationUnitRefSerializer(allow_null=True))
    def get_source_department(self, obj) -> dict[str, object] | None:
        return unit_ref(obj.source_department)

    @extend_schema_field(OrganisationUnitRefSerializer(allow_null=True))
    def get_source_group(self, obj) -> dict[str, object] | None:
        return unit_ref(obj.source_group)


class RequisitionDetailSerializer(SourceUnitFieldsMixin, serializers.ModelSerializer):
    requisition_number = serializers.CharField(read_only=True)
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
    owner = serializers.SerializerMethodField()
    access = serializers.SerializerMethodField()
    collaborator_count = serializers.SerializerMethodField()
    is_overdue = serializers.SerializerMethodField()
    approval = serializers.SerializerMethodField()
    can_close_remaining = serializers.SerializerMethodField()
    can_replace_lines = serializers.SerializerMethodField()
    can_record_return = serializers.SerializerMethodField()
    can_amend_order = serializers.SerializerMethodField()

    class Meta:
        model = Requisition
        fields = (
            "id",
            "requisition_number",
            "supplier",
            "purchase_order_number",
            "company_request_number",
            "request_date",
            "needed_by_date",
            "submitted_at",
            "total",
            "status",
            "notes",
            "version",
            "item_count",
            "lines_total",
            "unpriced_line_count",
            "receiving",
            "allowed_transitions",
            "channel",
            "lifecycle",
            "counterparty_label",
            "commit_evidence",
            "loan_return_date",
            "source_department",
            "source_group",
            "source_user",
            "source_name",
            "owner",
            "access",
            "collaborator_count",
            "is_overdue",
            "amendment_number",
            "returned_at",
            "approval",
            "can_close_remaining",
            "can_replace_lines",
            "can_record_return",
            "can_amend_order",
            "created_at",
            "updated_at",
        )
        read_only_fields = fields

    def _user(self):
        request = self.context.get("request")
        user = getattr(request, "user", None)
        return user if getattr(user, "is_authenticated", False) else None

    def get_is_overdue(self, obj) -> bool:
        """Still awaiting goods after the needed-by date, or a loan kept past its return date."""
        return public.is_requisition_overdue(obj)

    @extend_schema_field(RequisitionApprovalSummarySerializer)
    def get_approval(self, obj) -> dict[str, object]:
        return RequisitionApprovalSummarySerializer(approval_payload(obj, self._user())).data

    def _access(self, obj):
        cached = getattr(obj, "_caller_access", None)
        if cached is None:
            cached = public.requisition_access(obj, self._user())
            obj._caller_access = cached
        return cached

    def get_can_close_remaining(self, obj) -> bool:
        """Units are still expected: some or all lines can be closed as never coming (with the supplier's notice).

        Closing every line of a requisition that received nothing is refused (cancel it instead).
        """
        cached = getattr(obj, "_can_close_remaining", None)
        if cached is None:
            cached = (
                obj.status in public.AWAITING_STATUSES
                and self._access(obj).can_act
                and public.get_receiving_summary(obj).outstanding_quantity > 0
            )
            obj._can_close_remaining = cached
        return cached

    def get_can_replace_lines(self, obj) -> bool:
        """A line still expecting units can be replaced (out of stock, no vendor, discontinued)."""
        return self.get_can_close_remaining(obj)

    def get_can_record_return(self, obj) -> bool:
        return (
            public.channel_policy(obj.sourcing_channel).is_returnable
            and obj.status == "received"
            and self._access(obj).can_receive
        )

    def get_can_amend_order(self, obj) -> bool:
        return obj.status in public.AMENDABLE_STATUSES and self._access(obj).can_act

    @extend_schema_field(UserReferenceSerializer(allow_null=True))
    def get_owner(self, obj) -> dict[str, int | str] | None:
        """The creator who owns it; null when it has no active owner (an auditor may share it with a new owner)."""
        return person_payload(public.draft_owner(obj))

    @extend_schema_field(RequisitionAccessSerializer)
    def get_access(self, obj) -> dict[str, object]:
        request = self.context.get("request")
        user = getattr(request, "user", None)
        access = public.requisition_access(obj, user if getattr(user, "is_authenticated", False) else None)
        obj._caller_access = access
        return RequisitionAccessSerializer(access).data

    def get_collaborator_count(self, obj) -> int:
        return obj.collaborators.count()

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
        order = ["draft", "submitted", "ordered", "received", "returned"]
        stages = [status for status in order if status in policy.status_labels]
        return [to_choice(status, policy.status_labels.items()) for status in stages]

    def get_counterparty_label(self, obj) -> str:
        """What ``supplier`` means in this channel: vendor, donor, source unit or lender."""
        return public.channel_policy(obj.sourcing_channel).counterparty_label

    @extend_schema_field(ChoiceSerializer(many=True))
    def get_commit_evidence(self, obj) -> list[dict[str, str] | None]:
        """Document types of which one must be attached before the request leaves draft (empty: none)."""
        types = public.channel_policy(obj.sourcing_channel).commit_evidence
        return [
            to_choice(value, RequisitionDocument._meta.get_field("document_type").choices) for value in sorted(types)
        ]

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


class RequisitionDraftHeaderOutputSerializer(SourceUnitFieldsMixin, serializers.ModelSerializer):
    requisition_number = serializers.CharField(read_only=True)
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
        model = Requisition
        fields = (
            "id",
            "requisition_number",
            "supplier",
            "purchase_order_number",
            "company_request_number",
            "request_date",
            "needed_by_date",
            "total",
            "status",
            "channel",
            "loan_return_date",
            "source_department",
            "source_group",
            "source_user",
            "source_name",
            "notes",
            "version",
        )
        read_only_fields = fields


class RequisitionItemDetailSerializer(RequisitionItemReadSerializer):
    version = serializers.IntegerField(read_only=True)

    class Meta(RequisitionItemReadSerializer.Meta):
        fields = (*RequisitionItemReadSerializer.Meta.fields, "version")
        read_only_fields = fields


class RequisitionSerializer(SourceUnitFieldsMixin, AppModelSerializer):
    requisition_number = serializers.CharField(read_only=True)
    items = RequisitionItemSerializer(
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
    source_department_id = _source_unit_id_field("department", write_only=True)
    source_group_id = _source_unit_id_field("group (of that department)", write_only=True)
    source_user_id = _source_unit_id_field("Lab Mango user", write_only=True)
    source_name = _source_name_field()
    lines_total = serializers.SerializerMethodField(read_only=True)
    total = MoneyField(
        amount="total_amount",
        currency="currency",
        min_value=0,
        required=False,
        help_text="Agreed total. Omit (or send 0.00) when the price is not yet known; revise it later.",
    )
    item_count = serializers.SerializerMethodField(read_only=True)
    is_overdue = serializers.SerializerMethodField(read_only=True)

    class Meta:
        model = Requisition
        fields = (
            "id",
            "requisition_number",
            "supplier",
            "purchase_order_number",
            "company_request_number",
            "request_date",
            "needed_by_date",
            "sourcing_channel",
            "channel",
            "loan_return_date",
            "source_department_id",
            "source_group_id",
            "source_user_id",
            "source_department",
            "source_group",
            "source_user",
            "source_name",
            "status",
            "total",
            "item_count",
            "lines_total",
            "is_overdue",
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
        """Each line's unit price is in the requisition's currency (FMT-2); the line inputs carry no currency."""
        if "currency" not in attrs:
            # Price not yet known (no ``total``): use the default requisition currency; lines must match it.
            first_line_currency = next(
                (item.get("currency") for item in attrs.get("items", ()) if item.get("currency")), None
            )
            attrs["currency"] = first_line_currency or get_default_currency()
        currency = attrs.get("currency")
        for index, item in enumerate(attrs.get("items", ())):
            if item.pop("currency", currency) != currency:
                raise serializers.ValidationError(
                    {f"items[{index}].unit_price": f"Use the requisition currency, {currency}."}
                )
        return attrs

    @extend_schema_field(_MONEY_SCHEMA)
    def get_lines_total(self, obj) -> dict[str, str]:
        """Sum of quantity × estimated unit price; uses the list's prefetched lines (no extra query)."""
        return {"amount": format(obj.items_total, ".2f"), "currency": obj.currency}

    def get_is_overdue(self, obj) -> bool:
        """Still awaiting goods after the needed-by date, or a loan kept past its return date."""
        if hasattr(obj, "is_overdue"):
            return bool(obj.is_overdue)
        return public.is_requisition_overdue(obj)

    def get_item_count(self, obj) -> int:
        if hasattr(obj, "item_count"):
            return obj.item_count
        if hasattr(obj, "_prefetched_objects_cache") and "items" in obj._prefetched_objects_cache:
            return len(obj.items.all())
        return obj.items.count()


@extend_schema_serializer(
    component_name="RequisitionItemResourceCreate",
    description="Allocate a physical or license resource to a requisition item using its stable resource_kind.",
)
class RequisitionItemResourceCreateSerializer(AppModelSerializer):
    resource_kind = serializers.ChoiceField(
        choices=tuple(RESOURCE_KIND_MODELS),
        required=True,
        write_only=True,
        help_text="Stable resource kind (bench, equipment, license, or station).",
    )
    resource_id = serializers.IntegerField(min_value=1)
    acquisition_price = MoneyField(
        amount="acquisition_price", currency="requisition_item.requisition.currency", min_value=0, write_only=True
    )

    class Meta:
        model = RequisitionItemResource
        fields = ("resource_kind", "resource_id", "acquisition_price")

    def validate(self, attrs):
        attrs = super().validate(attrs)
        resource_kind = attrs["resource_kind"]
        model = RESOURCE_KIND_MODELS[resource_kind]
        if ("labs", model) not in REQUISITION_RESOURCE_MODELS:
            raise serializers.ValidationError({"resource_kind": "Unsupported resource kind."})
        kind_content_type = ContentType.objects.filter(app_label="labs", model=model).first()
        if kind_content_type is None:
            raise serializers.ValidationError({"resource_kind": "Resource kind is unavailable."})
        attrs["resource_type_id"] = kind_content_type.pk
        return attrs


class PolymorphicReferenceSerializer(serializers.Serializer):
    """A relation to one of several resource kinds: ``{id, name, type}`` (REL-13)."""

    id = serializers.IntegerField()
    name = serializers.CharField()
    type = serializers.ChoiceField(choices=sorted(model for _, model in REQUISITION_RESOURCE_MODELS))


class RequisitionItemResourceSerializer(AppModelSerializer):
    requisition_item = serializers.SerializerMethodField(read_only=True)
    resource = serializers.SerializerMethodField(read_only=True)
    acquisition_price = serializers.SerializerMethodField(read_only=True)

    class Meta:
        model = RequisitionItemResource
        fields = (
            "id",
            "requisition_item",
            "resource",
            "acquisition_price",
            "created_at",
        )
        read_only_fields = fields

    def get_requisition_item(self, obj) -> dict[str, int | str]:
        return {"id": obj.requisition_item_id, "name": obj.requisition_item.description}

    @extend_schema_field(PolymorphicReferenceSerializer(allow_null=True))
    def get_resource(self, obj) -> dict[str, int | str] | None:
        """One polymorphic reference with its kind as ``type`` (REL-13, audit E-14)."""
        resource = obj.resource
        if resource is None:
            return None
        return {"id": resource.pk, "name": getattr(resource, "name", str(resource)), "type": obj.resource_type.model}

    @extend_schema_field(_MONEY_SCHEMA)
    def get_acquisition_price(self, obj) -> dict[str, str]:
        requisition = obj.requisition_item.requisition
        return {"amount": format(obj.acquisition_price, "f"), "currency": requisition.currency}


class RequisitionTransactionWriteSerializer(serializers.ModelSerializer):
    """Write payload (RW-1). The requisition is taken from the URL, never from the body."""

    total = MoneyField(currency="requisition.currency", help_text="In the requisition's currency.")
    settled_at = QueryDateTimeField(help_text="RFC 3339 with a UTC offset; a naive time is refused (audit E-20).")

    class Meta:
        model = RequisitionTransaction
        fields = ("transaction_type", "total", "settled_at", "reference", "notes")
        extra_kwargs = {
            "transaction_type": {"required": True},
        }


class RequisitionTransactionSerializer(BlankAsNullMixin, AppModelSerializer):
    """Read shape; ``transaction_type`` is ``{value, label}`` (ENU-1)."""

    requisition = serializers.SerializerMethodField(read_only=True)
    transaction_type = choice_field(RequisitionTransaction._meta.get_field("transaction_type").choices)
    total = MoneyField(currency="requisition.currency", read_only=True)

    class Meta:
        model = RequisitionTransaction
        fields = (
            "id",
            "requisition",
            "transaction_type",
            "total",
            "settled_at",
            "reference",
            "notes",
            "created_at",
        )
        read_only_fields = fields

    def get_requisition(self, obj) -> dict[str, int | str]:
        return {"id": obj.requisition_id, "name": obj.requisition.purchase_order_number or str(obj.requisition_id)}


# --- Receiving, evidence documents, lifecycle and audit -----------------------------------------------------


_user_ref = person_payload
_USER_REF_SCHEMA = UserReferenceSerializer(allow_null=True)
_REF_SCHEMA = {
    "type": "object",
    "nullable": True,
    "properties": {"id": {"type": "integer"}, "name": {"type": "string"}},
    "required": ["id", "name"],
}


class RequisitionStatusTransitionInputSerializer(serializers.Serializer):
    to_status = serializers.ChoiceField(choices=("submitted", "ordered", "draft", "cancelled"))
    reason = serializers.CharField(
        max_length=2_000,
        required=False,
        allow_blank=True,
        default="",
        help_text="Required to return a request to draft or to cancel it.",
    )
    document_ids = serializers.ListField(
        child=serializers.IntegerField(min_value=1),
        required=False,
        default=list,
        max_length=20,
        help_text="Documents uploaded to this requisition beforehand. Required when the company ordered (its "
        "purchase order, order confirmation or contract) and to return or cancel a sent request (a correction / "
        "cancellation record or the supplier's or company's notice).",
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


class RequisitionReferencesInputSerializer(serializers.Serializer):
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


def _correction_evidence_field() -> serializers.ListField:
    return serializers.ListField(
        child=serializers.IntegerField(min_value=1),
        min_length=1,
        max_length=20,
        help_text="The correction / cancellation record, or the supplier's or company's notice, uploaded to this "
        "requisition beforehand (not linked to a receipt); at least one.",
    )


class RequisitionVoidInputSerializer(serializers.Serializer):
    reason = serializers.CharField(min_length=5, max_length=2_000)
    document_ids = _correction_evidence_field()


class RequisitionCorrectionInputSerializer(serializers.Serializer):
    reason = serializers.CharField(min_length=5, max_length=2_000)
    document_ids = _correction_evidence_field()


class RequisitionDocumentUploadSerializer(serializers.Serializer):
    file = serializers.FileField(help_text="PDF, image, Office or text document; at most 25 MB.")
    document_type = serializers.ChoiceField(choices=RequisitionDocument._meta.get_field("document_type").choices)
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


_DOCUMENT_STATUS_CHOICES = (("active", "Active"), ("voided", "Voided"))


class _ChecksumSerializer(serializers.Serializer):
    # A plain string from the allowlist (UPL-5), as FIL-1 and UPL-4 write it, not an ENU-1 choice.
    algorithm = serializers.CharField(help_text="Digest algorithm; always `sha256`.")
    value = serializers.CharField()


_CHECKSUM_SCHEMA = _ChecksumSerializer()


class RequisitionDocumentSerializer(BlankAsNullMixin, serializers.ModelSerializer):
    document_type = choice_field(RequisitionDocument._meta.get_field("document_type").choices)
    receipt = serializers.SerializerMethodField()
    uploaded_by = serializers.SerializerMethodField()
    voided_by = serializers.SerializerMethodField()
    # FIL-1 (audit E-17): a file is name, content_type, size_bytes, checksum, status and download_url.
    name = serializers.CharField(source="original_filename", read_only=True)
    size_bytes = serializers.IntegerField(source="size", read_only=True)
    checksum = serializers.SerializerMethodField()
    status = serializers.SerializerMethodField()
    download_url = serializers.SerializerMethodField()

    class Meta:
        model = RequisitionDocument
        fields = (
            "id",
            "document_type",
            "reference_number",
            "document_date",
            "description",
            "name",
            "content_type",
            "size_bytes",
            "checksum",
            "status",
            "receipt",
            "uploaded_by",
            "uploaded_at",
            "voided_at",
            "voided_by",
            "void_reason",
            "download_url",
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

    @extend_schema_field(_CHECKSUM_SCHEMA)
    def get_checksum(self, obj) -> dict[str, str]:
        return {"algorithm": "sha256", "value": obj.sha256}

    @extend_schema_field(ChoiceSerializer)
    def get_status(self, obj) -> dict[str, str] | None:
        return to_choice("voided" if obj.is_voided else "active", _DOCUMENT_STATUS_CHOICES)

    def get_download_url(self, obj) -> str:
        return f"/api/labs/requisitions/{obj.requisition_id}/documents/{obj.pk}/download"


class GoodsReceiptLineInputSerializer(serializers.Serializer):
    item_id = serializers.IntegerField(min_value=1)
    quantity_accepted = serializers.IntegerField(min_value=0, max_value=1_000_000)
    quantity_rejected = serializers.IntegerField(min_value=0, max_value=1_000_000, required=False, default=0)
    serial_numbers = serializers.ListField(
        child=serializers.CharField(max_length=100), required=False, default=list, max_length=1_000
    )
    condition_notes = serializers.CharField(max_length=2_000, required=False, allow_blank=True, default="")
    discrepancy = serializers.ChoiceField(
        choices=GoodsReceiptLine._meta.get_field("discrepancy").choices,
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


class GoodsReceiptInputSerializer(serializers.Serializer):
    received_at = QueryDateTimeField(help_text="RFC 3339 with a UTC offset; a naive time is refused.")
    received_by_name = serializers.CharField(max_length=255, required=False, allow_blank=True, default="")
    carrier = serializers.CharField(max_length=255, required=False, allow_blank=True, default="")
    delivery_note_number = serializers.CharField(max_length=100, required=False, allow_blank=True, default="")
    notes = serializers.CharField(max_length=2_000, required=False, allow_blank=True, default="")
    lines = GoodsReceiptLineInputSerializer(many=True, min_length=1, max_length=500)
    document_ids = serializers.ListField(
        child=serializers.IntegerField(min_value=1),
        min_length=1,
        max_length=50,
        help_text="Documents uploaded to this requisition beforehand; at least one must prove delivery.",
    )


@embedded_resource
class GoodsReceiptLineSerializer(BlankAsNullMixin, serializers.ModelSerializer):
    item = serializers.SerializerMethodField()
    discrepancy = choice_field(GoodsReceiptLine._meta.get_field("discrepancy").choices)

    class Meta:
        model = GoodsReceiptLine
        fields = (
            "id",
            "item",
            "quantity_accepted",
            "quantity_rejected",
            "serial_numbers",
            "condition_notes",
            "discrepancy",
            "received_description",
        )
        read_only_fields = fields

    @extend_schema_field(_REF_SCHEMA)
    def get_item(self, obj) -> dict[str, int | str]:
        return {"id": obj.requisition_item_id, "name": obj.requisition_item.description}


class GoodsReceiptSerializer(BlankAsNullMixin, serializers.ModelSerializer):
    receipt_number = serializers.CharField(read_only=True)
    recorded_by = serializers.SerializerMethodField()
    voided_by = serializers.SerializerMethodField()
    is_voided = serializers.BooleanField(read_only=True)
    lines = GoodsReceiptLineSerializer(many=True, read_only=True)
    document_ids = serializers.SerializerMethodField()
    record_fingerprint = serializers.SerializerMethodField()
    signed_record_count = serializers.SerializerMethodField()
    record_url = serializers.SerializerMethodField()

    class Meta:
        model = GoodsReceipt
        fields: tuple[str, ...] = (
            "id",
            "receipt_number",
            "sequence",
            "received_at",
            "received_by_name",
            "carrier",
            "delivery_note_number",
            "notes",
            "recorded_by",
            "recorded_at",
            "is_voided",
            "voided_at",
            "voided_by",
            "void_reason",
            "lines",
            "document_ids",
            "record_fingerprint",
            "signed_record_count",
            "record_url",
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
        return f"/api/labs/requisitions/{obj.requisition_id}/receipts/{obj.pk}/record"


class RequisitionRelationSerializer(serializers.Serializer):
    """REL-3 relation to a requisition; ``name`` is its number and supplier ("RQN-000042 · Acme")."""

    id = serializers.IntegerField(read_only=True)
    name = serializers.SerializerMethodField()

    def get_name(self, obj) -> str:
        return f"{obj.requisition_number} · {obj.supplier}" if obj.supplier else obj.requisition_number


class GoodsReceiptRegisterSerializer(GoodsReceiptSerializer):
    """A goods receipt in the cross-requisition register, with the requisition it belongs to."""

    requisition = RequisitionRelationSerializer(read_only=True)
    can_receive = serializers.BooleanField(
        read_only=True,
        help_text="Whether the caller may receive on this requisition (upload the signed record, void the receipt).",
    )

    class Meta(GoodsReceiptSerializer.Meta):
        fields: tuple[str, ...] = (*GoodsReceiptSerializer.Meta.fields, "requisition", "can_receive")
        read_only_fields = fields


def _day_bound(what: str, *, upper: bool = False, note: str = "") -> TemporalBoundField:
    """A calendar-day bound (QRY-5): ``_after`` is the first day kept, ``_before`` the first day left out."""
    if upper:
        text = f"Exclusive upper bound, YYYY-MM-DD: only {what} before this day. {note}".strip()
    else:
        text = f"Inclusive lower bound, YYYY-MM-DD: only {what} on or after this day."
    return TemporalBoundField(mode="date", required=False, help_text=text)


class GoodsReceiptRegisterQuerySerializer(TemporalRangeQueryMixin, serializers.Serializer):
    temporal_range_fields = ("received_at_after", "received_at_before")

    state = serializers.ChoiceField(choices=public.RECEIPT_STATES, required=False)
    q = serializers.CharField(required=False, min_length=1, max_length=200)
    receivable = serializers.ChoiceField(
        choices=["true", "false"], required=False, help_text="`true`: only receipts the caller may receive on."
    )
    received_at_after = TemporalBoundField(
        required=False,
        help_text="Inclusive lower bound on the delivery time: YYYY-MM-DD (midnight in the server time zone) or an "
        "offset-aware RFC 3339 datetime.",
    )
    received_at_before = TemporalBoundField(
        required=False,
        help_text="Exclusive upper bound on the delivery time: YYYY-MM-DD (midnight in the server time zone) or an "
        "offset-aware RFC 3339 datetime. To include 2–8 Dec, send received_at_after=2026-12-02 and "
        "received_at_before=2026-12-09.",
    )


class RequisitionLinePriceInputSerializer(serializers.Serializer):
    item_id = serializers.IntegerField(min_value=1)
    unit_price = MoneyField(amount="unit_price", currency="currency", min_value=0)


def _change_evidence_field(what: str) -> serializers.ListField:
    return serializers.ListField(
        child=serializers.IntegerField(min_value=1),
        min_length=1,
        max_length=20,
        help_text=f"{what}: documents uploaded to this requisition beforehand (supplier or company notice, change "
        "order, confirmation, quotation, invoice, contract or correction record); at least one.",
    )


class RequisitionPriceRevisionInputSerializer(serializers.Serializer):
    reason = serializers.CharField(min_length=5, max_length=2_000)
    total = MoneyField(amount="total_amount", currency="currency", min_value=0, required=False)
    lines = RequisitionLinePriceInputSerializer(many=True, required=False, max_length=500)
    document_ids = _change_evidence_field("The invoice, quotation or confirmation behind the new prices")


class RequisitionAuditEventSerializer(serializers.ModelSerializer):
    action = choice_field(RequisitionAuditEvent._meta.get_field("action").choices)
    actor = serializers.SerializerMethodField()
    before = serializers.JSONField(read_only=True, allow_null=True)
    after = serializers.JSONField(read_only=True, allow_null=True)

    class Meta:
        model = RequisitionAuditEvent
        fields = (
            "id",
            "action",
            "entity_type",
            "entity_id",
            "item_id",
            "actor",
            "actor_ref",
            "request_id",
            "reason",
            "before",
            "after",
            "occurred_at",
            "prev_hash",
            "event_hash",
        )
        read_only_fields = fields

    @extend_schema_field(_USER_REF_SCHEMA)
    def get_actor(self, obj) -> dict[str, int | str] | None:
        return _user_ref(obj.actor)


class RequisitionAuditIntegritySerializer(serializers.Serializer):
    is_valid = serializers.BooleanField(source="valid", read_only=True)
    event_count = serializers.IntegerField(read_only=True)
    first_broken_event_id = serializers.IntegerField(read_only=True, allow_null=True)
    head_hash = serializers.CharField(read_only=True)


# --- Collaboration ---------------------------------------------------------------------------------------------


class RequisitionRegisterScopeQuerySerializer(serializers.Serializer):
    shared_with_me = serializers.ChoiceField(
        choices=["true", "false"],
        required=False,
        help_text="true: only requisitions the caller was invited to collaborate on.",
    )
    q = serializers.CharField(
        required=False,
        min_length=1,
        max_length=200,
        help_text="Number (RQN-000042), supplier, company request or PO number, notes or a line description.",
    )
    source_department = serializers.IntegerField(
        min_value=1, required=False, help_text="Only internal transfers from this department."
    )
    source_group = serializers.IntegerField(
        min_value=1, required=False, help_text="Only internal transfers from this group."
    )
    source_user = serializers.IntegerField(
        min_value=1, required=False, help_text="Only internal transfers from this Lab Mango user."
    )


class RequisitionListQuerySerializer(
    TemporalRangeQueryMixin, PageNumberQuerySerializer, RequisitionRegisterScopeQuerySerializer
):
    # The mixin checks one declared pair; the needed-by pair is checked the same way below.
    temporal_range_fields = ("request_date_after", "request_date_before")
    needed_by_range_fields = ("needed_by_date_after", "needed_by_date_before")

    status = serializers.ChoiceField(choices=Requisition._meta.get_field("status").choices, required=False)
    overdue = serializers.ChoiceField(
        choices=["true", "false"],
        required=False,
        help_text="true: only late requisitions (past needed-by while awaiting goods, or a loan past its return).",
    )
    ordering = serializers.ChoiceField(choices=tuple(public.REQUISITION_ORDERINGS), required=False)
    request_date_after = _day_bound("requisitions requested")
    request_date_before = _day_bound(
        "requisitions requested",
        upper=True,
        note="To include 2–8 Dec, send request_date_after=2026-12-02 and request_date_before=2026-12-09.",
    )
    needed_by_date_after = _day_bound("requisitions needed")
    needed_by_date_before = _day_bound(
        "requisitions needed",
        upper=True,
        note="Requisitions without a needed-by date are left out when either bound is set.",
    )

    def to_internal_value(self, data):
        # DRF skips a blank optional query value; QRY-4 makes it a 400, as the mixin does for its own pair.
        blank = {}
        if hasattr(data, "getlist"):
            blank = {
                key: [serializers.ErrorDetail("This field may not be blank.", code="blank")]
                for key in self.needed_by_range_fields
                if data.getlist(key) == [""]
            }
        try:
            attrs = super().to_internal_value(data)
        except serializers.ValidationError as exc:
            if blank and isinstance(exc.detail, dict):
                raise serializers.ValidationError({**exc.detail, **blank}) from exc
            raise
        if blank:
            raise serializers.ValidationError(blank)
        return attrs

    def validate(self, attrs):
        attrs = super().validate(attrs)
        lower_name, upper_name = self.needed_by_range_fields
        lower, upper = attrs.get(lower_name), attrs.get(upper_name)
        if lower is not None and upper is not None and lower >= upper:
            raise serializers.ValidationError(
                {upper_name: [serializers.ErrorDetail(f"Must be later than {lower_name}.", code="invalid_range")]}
            )
        return attrs


class RequisitionRegisterSummaryQuerySerializer(RequisitionListQuerySerializer):
    """The register's scope and date windows, so the summary counts match a date-filtered list (E-25).

    Status, lateness, ordering and paging are list-only: the summary counts every status for the tabs.
    """

    page = None
    page_size = None
    status = None
    overdue = None
    ordering = None


class RequisitionCollaboratorSerializer(serializers.Serializer):
    user = serializers.SerializerMethodField()
    role = choice_field(RequisitionCollaboratorRole.choices)
    invited_by = serializers.SerializerMethodField()
    created_at = serializers.DateTimeField(read_only=True)
    updated_at = serializers.DateTimeField(read_only=True)

    @extend_schema_field(UserReferenceSerializer)
    def get_user(self, obj) -> dict[str, int | str] | None:
        return person_payload(obj.user)

    @extend_schema_field(UserReferenceSerializer(allow_null=True))
    def get_invited_by(self, obj) -> dict[str, int | str] | None:
        return person_payload(obj.invited_by)


class RequisitionCollaboratorListSerializer(serializers.Serializer):
    owner = UserReferenceSerializer(allow_null=True, read_only=True)
    access = RequisitionAccessSerializer(read_only=True)
    collaborators = RequisitionCollaboratorSerializer(many=True, read_only=True)


class RequisitionCollaboratorInputSerializer(serializers.Serializer):
    role = serializers.ChoiceField(choices=RequisitionCollaboratorRole.choices)


class RequisitionCollaboratorCandidateQuerySerializer(serializers.Serializer):
    q = serializers.CharField(required=False, min_length=1, max_length=200, help_text="Matches username or name.")


class RequisitionApproverCandidateSerializer(serializers.Serializer):
    """Someone the caller may ask to approve the requisition."""

    id = serializers.IntegerField(read_only=True)
    name = serializers.CharField(read_only=True)
    username = serializers.CharField(read_only=True)


class RequisitionCollaboratorCandidateSerializer(serializers.Serializer):
    """An active coordinator or administrator who can be invited."""

    id = serializers.IntegerField(read_only=True)
    name = serializers.CharField(read_only=True)
    username = serializers.CharField(read_only=True)


SHEET_FIELDS = public.SHEET_FIELDS


class RequisitionPresenceInputSerializer(serializers.Serializer):
    editing_item_id = serializers.IntegerField(
        min_value=1, required=False, allow_null=True, help_text="Line whose cell the caller is editing, if any."
    )
    editing_field = serializers.ChoiceField(
        choices=SHEET_FIELDS, required=False, allow_null=True, help_text="Field of that line being edited."
    )
    is_typing = serializers.BooleanField(
        required=False, default=False, help_text="The caller is typing in that cell (otherwise it is only selected)."
    )
    leaving = serializers.BooleanField(
        required=False, default=False, help_text="The caller closed the requisition; drop them at once."
    )


class RequisitionEditingSerializer(serializers.Serializer):
    user = UserReferenceSerializer(read_only=True)
    item_id = serializers.IntegerField(read_only=True)
    field = choice_field(SHEET_FIELDS)
    is_typing = serializers.BooleanField(read_only=True, help_text="Typing in the cell, not only selecting it.")


class RequisitionPresenceSerializer(serializers.Serializer):
    version = serializers.IntegerField(read_only=True, help_text="Current requisition version; refetch when it moves.")
    online = UserReferenceSerializer(many=True, read_only=True, help_text="Seen in the last 30 seconds.")
    editing = RequisitionEditingSerializer(
        many=True, read_only=True, help_text="Line cells that people online have selected or are typing in."
    )


class LineCellChangeSerializer(serializers.Serializer):
    item_id = serializers.IntegerField(read_only=True)
    field = choice_field(SHEET_FIELDS)
    actor = serializers.SerializerMethodField(help_text="Who saved it; null for an API key or a removed account.")
    changed_at = serializers.DateTimeField(read_only=True)
    is_creation = serializers.BooleanField(read_only=True, help_text="Set when the line was added, not edited.")

    @extend_schema_field(_USER_REF_SCHEMA)
    def get_actor(self, obj) -> dict[str, int | str] | None:
        return _user_ref(obj.actor)


class DraftLineChangeInputSerializer(DraftLinePatchInputSerializer):
    item_id = serializers.IntegerField(min_value=1)
    version = serializers.IntegerField(min_value=1, help_text="Line version the change was made from.")


class DraftLineRemovalInputSerializer(serializers.Serializer):
    item_id = serializers.IntegerField(min_value=1)
    version = serializers.IntegerField(min_value=1, help_text="Line version the removal was decided on.")


class DraftLineChangesInputSerializer(serializers.Serializer):
    updates = DraftLineChangeInputSerializer(
        many=True, required=False, default=list, max_length=public.MAX_LINE_CHANGES
    )
    creates = DraftLineInputSerializer(many=True, required=False, default=list, max_length=public.MAX_LINE_CHANGES)
    deletes = DraftLineRemovalInputSerializer(
        many=True, required=False, default=list, max_length=public.MAX_LINE_CHANGES
    )


LINE_CONFLICT_REASONS = (
    ("changed", "Changed by someone else"),
    ("removed", "Removed"),
    ("locked", "Has allocated resources"),
)


@embedded_resource
class RequisitionSheetLineSerializer(RequisitionItemDetailSerializer):
    """A line of this requisition, written by the batch (an owned child, not a reference)."""

    class Meta(RequisitionItemDetailSerializer.Meta):
        ref_name = "RequisitionSheetLine"


class DraftLineConflictSerializer(serializers.Serializer):
    item_id = serializers.IntegerField(read_only=True)
    reason = choice_field(LINE_CONFLICT_REASONS)
    current = RequisitionSheetLineSerializer(read_only=True, allow_null=True, help_text="The line as saved now.")


class DraftLineChangesResultSerializer(serializers.Serializer):
    updated = RequisitionSheetLineSerializer(many=True, read_only=True)
    created = RequisitionSheetLineSerializer(many=True, read_only=True)
    deleted = serializers.ListField(child=serializers.IntegerField(), read_only=True)
    conflicts = DraftLineConflictSerializer(
        many=True, read_only=True, help_text="Lines not written because they moved on; the others were applied."
    )


# --- Register summary, awaiting delivery, finishing orders and approval ----------------------------------------


class CurrencyAmountSerializer(serializers.Serializer):
    amount = serializers.CharField(read_only=True)
    currency = serializers.CharField(read_only=True)


class RequisitionStatusCountSerializer(serializers.Serializer):
    status = ChoiceSerializer(read_only=True)
    count = serializers.IntegerField(read_only=True)


class RequisitionRegisterSummarySerializer(serializers.Serializer):
    """Figures over every requisition in scope (not one page): tab counts and register KPIs."""

    total_count = serializers.IntegerField(read_only=True)
    status_counts = RequisitionStatusCountSerializer(many=True, read_only=True)
    overdue_count = serializers.IntegerField(read_only=True)
    awaiting_delivery_count = serializers.IntegerField(read_only=True)
    supplier_count = serializers.IntegerField(read_only=True)
    line_count = serializers.IntegerField(read_only=True)
    estimated_totals = CurrencyAmountSerializer(
        many=True, read_only=True, help_text="Agreed total, else the sum of the lines; cancelled excluded."
    )


def register_summary_payload(summary) -> dict[str, object]:
    statuses = Requisition._meta.get_field("status").choices
    return {
        "total_count": summary.total_count,
        "status_counts": [
            {"status": to_choice(value, statuses), "count": summary.status_counts.get(value, 0)}
            for value, _label in statuses
        ],
        "overdue_count": summary.overdue_count,
        "awaiting_delivery_count": summary.awaiting_delivery_count,
        "supplier_count": summary.supplier_count,
        "line_count": summary.line_count,
        "estimated_totals": [
            {"amount": format(amount, ".2f"), "currency": currency}
            for currency, amount in sorted(summary.estimated_totals.items())
        ],
    }


class OutstandingLineQuerySerializer(TemporalRangeQueryMixin, serializers.Serializer):
    temporal_range_fields = ("needed_by_date_after", "needed_by_date_before")

    q = serializers.CharField(required=False, min_length=1, max_length=200)
    overdue = serializers.ChoiceField(choices=["true", "false"], required=False)
    requisition_id = serializers.IntegerField(required=False, min_value=1)
    receivable = serializers.ChoiceField(
        choices=["true", "false"], required=False, help_text="`true`: only lines the caller may receive."
    )
    needed_by_date_after = _day_bound("lines whose requisition is needed")
    needed_by_date_before = _day_bound(
        "lines whose requisition is needed",
        upper=True,
        note="Lines of requisitions without a needed-by date are left out when either bound is set.",
    )


class OutstandingLineSerializer(BlankAsNullMixin, serializers.ModelSerializer):
    """A requisition line still expecting units, with what the receive dialog needs (requisition ETag)."""

    requisition = RequisitionRelationSerializer(read_only=True)
    requisition_etag = serializers.SerializerMethodField()
    status = serializers.SerializerMethodField()
    channel = serializers.SerializerMethodField()
    supplier = serializers.CharField(source="requisition.supplier", read_only=True)
    needed_by_date = serializers.DateField(source="requisition.needed_by_date", read_only=True, allow_null=True)
    quantity_accepted = serializers.IntegerField(read_only=True)
    quantity_outstanding = serializers.IntegerField(read_only=True)
    days_late = serializers.SerializerMethodField()
    can_receive = serializers.BooleanField(
        read_only=True,
        help_text="Whether the caller may receive this line: the owner and editors, and storekeepers. Viewers, "
        "approvers and administrators who only audit see the line but cannot receive it.",
    )

    class Meta:
        model = RequisitionItem
        fields = (
            "id",
            "requisition",
            "requisition_etag",
            "status",
            "channel",
            "supplier",
            "needed_by_date",
            "description",
            "unit",
            "quantity",
            "quantity_accepted",
            "quantity_closed",
            "quantity_outstanding",
            "days_late",
            "can_receive",
        )
        read_only_fields = fields

    def get_requisition_etag(self, obj) -> str:
        return public.requisition_etag(obj.requisition)

    @extend_schema_field(ChoiceSerializer)
    def get_status(self, obj) -> dict[str, str] | None:
        return channel_status_choice(obj.requisition)

    @extend_schema_field(ChoiceSerializer)
    def get_channel(self, obj) -> dict[str, str] | None:
        return channel_choice(obj.requisition)

    def get_days_late(self, obj) -> int | None:
        """Days past the requisition's needed-by date; null when not late or no date."""
        needed = obj.requisition.needed_by_date
        if needed is None:
            return None
        late = (timezone.localdate() - needed).days
        return late if late > 0 else None


class RequisitionReasonInputSerializer(serializers.Serializer):
    reason = serializers.CharField(min_length=5, max_length=2_000)


class CloseRemainingInputSerializer(RequisitionReasonInputSerializer):
    reason_code = serializers.ChoiceField(
        choices=LineCloseReason.choices, help_text="Why the units will not come; recorded on every closed line."
    )
    item_ids = serializers.ListField(
        child=serializers.IntegerField(min_value=1),
        required=False,
        default=list,
        max_length=500,
        help_text="Lines to close; empty closes every line that still expects units.",
    )
    document_ids = _change_evidence_field("The supplier's or company's notice")


class DuplicateRequisitionInputSerializer(serializers.Serializer):
    request_date = serializers.DateField(required=False, help_text="The new draft's request date; today when omitted.")


class ReplaceLineInputSerializer(RequisitionReasonInputSerializer):
    reason_code = serializers.ChoiceField(
        choices=[(value, label) for value, label in LineCloseReason.choices if value in public.REPLACE_REASONS],
        help_text="Why the original line cannot be supplied.",
    )
    replacement = DraftLineInputSerializer(help_text="The replacement line (a purpose is required).")
    document_ids = _change_evidence_field("The supplier's or company's notice and/or the replacement's quotation")


class DeliveryPartInputSerializer(serializers.Serializer):
    requisition_id = serializers.IntegerField(min_value=1)
    if_match = serializers.CharField(max_length=100, help_text="The requisition's ETag, as If-Match would carry it.")
    lines = GoodsReceiptLineInputSerializer(many=True, min_length=1, max_length=500)
    document_ids = serializers.ListField(
        child=serializers.IntegerField(min_value=1),
        required=False,
        default=list,
        max_length=50,
        help_text="Further evidence already on this requisition (photos, a packing list); the shared proof of "
        "delivery is added to it.",
    )


class DeliveryInputSerializer(serializers.Serializer):
    received_at = QueryDateTimeField(help_text="RFC 3339 with a UTC offset; a naive time is refused.")
    received_by_name = serializers.CharField(max_length=255, required=False, allow_blank=True, default="")
    carrier = serializers.CharField(max_length=255, required=False, allow_blank=True, default="")
    delivery_note_number = serializers.CharField(max_length=100, required=False, allow_blank=True, default="")
    notes = serializers.CharField(max_length=2_000, required=False, allow_blank=True, default="")
    parts = DeliveryPartInputSerializer(many=True, min_length=1, max_length=public.MAX_DELIVERY_PARTS)


class DeliveryUploadSerializer(serializers.Serializer):
    """Multipart form data: the delivery as JSON text and its proof of delivery, sent once.

    The proof is filed on every requisition of the delivery in the same transaction as the receipts, so a refused
    delivery leaves no document behind.
    """

    delivery = serializers.CharField(
        max_length=200_000,
        help_text="The delivery as JSON text: `received_at`, `parts` (`requisition_id`, `if_match`, `lines`, "
        "optional `document_ids`) and optional `received_by_name`, `carrier`, `delivery_note_number`, `notes`; "
        "the fields of `DeliveryInput`.",
    )
    file = serializers.FileField(help_text="Proof of delivery (PDF, image, Office or text document; at most 25 MB).")
    document_type = serializers.ChoiceField(
        choices=[
            (value, label)
            for value, label in RequisitionDocument._meta.get_field("document_type").choices
            if value in RECEIPT_EVIDENCE_TYPES
        ],
        required=False,
        default="delivery_note",
    )


class LoanReturnInputSerializer(serializers.Serializer):
    returned_at = QueryDateTimeField(help_text="RFC 3339 with a UTC offset; a naive time is refused.")
    document_ids = serializers.ListField(
        child=serializers.IntegerField(min_value=1),
        min_length=1,
        max_length=50,
        help_text="Documents uploaded beforehand; one must be the signed return record.",
    )
    notes = serializers.CharField(max_length=2_000, required=False, allow_blank=True, default="")


class AmendLineInputSerializer(serializers.Serializer):
    item_id = serializers.IntegerField(min_value=1)
    quantity = serializers.IntegerField(min_value=1, max_value=1_000_000)


class AmendOrderInputSerializer(RequisitionReasonInputSerializer):
    lines = AmendLineInputSerializer(many=True, required=False, default=list, max_length=500)
    new_lines = DraftLineInputSerializer(many=True, required=False, default=list, max_length=200)
    document_ids = _change_evidence_field("The change order or supplier notice")


class RequestApprovalInputSerializer(serializers.Serializer):
    approver_ids = serializers.ListField(
        child=serializers.IntegerField(min_value=1),
        min_length=1,
        max_length=5,
        help_text="Who should approve (1-5): holders of requisition approval who neither own nor edit the draft.",
    )
    note = serializers.CharField(max_length=2_000, required=False, allow_blank=True, default="")


class ApprovalDecisionInputSerializer(serializers.Serializer):
    reason = serializers.CharField(
        max_length=2_000, required=False, allow_blank=True, default="", help_text="Required to reject."
    )
