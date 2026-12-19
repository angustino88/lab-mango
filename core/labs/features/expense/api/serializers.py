from datetime import timedelta

from drf_spectacular.utils import extend_schema_field
from rest_framework import serializers

from core.common.api import AppModelSerializer
from core.common.api.money import MoneyField
from core.common.api.pagination import PageNumberQuerySerializer
from core.common.api.summary_serializers import ChoiceSerializer, choice_field, embedded_resource, to_choice
from core.common.api.temporal_query import TemporalBoundField, TemporalRangeQueryMixin
from core.labs.features.base.blank_as_null import BlankAsNullMixin
from core.labs.features.base.serializers import NamedReferenceSerializer
from core.labs.features.currencies.public import get_default_currency
from core.labs.models import Expense, ExpensePayment, PaymentTransactionType

EXPENSE_TYPE_CHOICES = Expense._meta.get_field("expense_type").choices
BILLING_PERIOD_CHOICES = Expense._meta.get_field("billing_period").choices
RESOURCE_KIND_CHOICES = [
    ("room", "Room"),
    ("station", "Station"),
    ("bench", "Bench"),
    ("equipment", "Equipment"),
    ("license", "License"),
]
PAYMENT_STATUS_CHOICES = [
    ("paid", "Paid"),
    ("partially_paid", "Partially paid"),
    ("overdue", "Overdue"),
    ("unpaid", "Unpaid"),
]


class RoomExpenseListQuerySerializer(PageNumberQuerySerializer):
    expense_type = serializers.ChoiceField(choices=EXPENSE_TYPE_CHOICES, required=False)
    billing_period = serializers.ChoiceField(choices=BILLING_PERIOD_CHOICES, required=False)


class ExpenseListQuerySerializer(RoomExpenseListQuerySerializer):
    resource_kind = serializers.ChoiceField(choices=RESOURCE_KIND_CHOICES, required=False)
    resource_id = serializers.IntegerField(min_value=1, required=False)

    def validate(self, attrs):
        attrs = super().validate(attrs)
        if attrs.get("resource_id") is not None and attrs.get("resource_kind") is None:
            raise serializers.ValidationError(
                {"resource_kind": "resource_kind is required when filtering by resource_id."}
            )
        return attrs


class ExpenseWriteSerializer(serializers.ModelSerializer):
    """Write shape for room-scoped expenses (RW-1). The room is taken from the URL, never the body."""

    expense_type = serializers.ChoiceField(choices=EXPENSE_TYPE_CHOICES)
    billing_period = serializers.ChoiceField(choices=BILLING_PERIOD_CHOICES, required=False)
    start_date = serializers.DateField(source="valid_from")
    end_date = serializers.DateField(source="valid_until", required=False, allow_null=True)
    cost = MoneyField(min_value=0, help_text="What the expense costs (FMT-2, FMT-7).")

    class Meta:
        model = Expense
        fields = (
            "name", "expense_type", "supplier", "reference", "cost",
            "billing_period", "start_date", "end_date", "notes",
        )


class ExpenseCreateSerializer(ExpenseWriteSerializer):
    """Write shape for resource-scoped expenses across room, station, bench, equipment, or license."""

    resource_kind = serializers.ChoiceField(
        choices=RESOURCE_KIND_CHOICES,
        required=True,
        help_text="Target resource kind (room, station, bench, equipment, or license).",
    )
    resource_id = serializers.IntegerField(
        min_value=1,
        required=True,
        help_text="Primary key of the target resource.",
    )

    class Meta(ExpenseWriteSerializer.Meta):
        fields = ("resource_kind", "resource_id") + ExpenseWriteSerializer.Meta.fields


class ExpenseResourceReferenceSerializer(serializers.Serializer):
    """The resource an expense belongs to: ``{id, name, type}`` (REL-13)."""

    id = serializers.IntegerField()
    name = serializers.CharField()
    type = serializers.ChoiceField(choices=[value for value, _ in RESOURCE_KIND_CHOICES])


def _resource_label(obj: Expense) -> str:
    resource = obj.resource
    if resource is not None:
        name = getattr(resource, "name", "") or getattr(resource, "sku", "")
        if name:
            return str(name)
    kind = obj.resource_type.model if obj.resource_type else "resource"
    return f"{kind.capitalize()} #{obj.resource_id}"


class ExpenseSerializer(BlankAsNullMixin, AppModelSerializer):
    """Read shape for expenses."""

    expense_type = choice_field(EXPENSE_TYPE_CHOICES)
    billing_period = choice_field(BILLING_PERIOD_CHOICES)
    start_date = serializers.DateField(source="valid_from", read_only=True)
    end_date = serializers.DateField(source="valid_until", read_only=True, allow_null=True)
    resource = serializers.SerializerMethodField(read_only=True)
    room = serializers.SerializerMethodField(read_only=True)
    cost = MoneyField(read_only=True)

    class Meta:
        model = Expense
        fields = (
            "id", "resource", "room", "name", "expense_type", "supplier", "reference", "cost",
            "billing_period", "start_date", "end_date", "notes",
            "created_at", "updated_at",
        )
        read_only_fields = fields

    @extend_schema_field(ExpenseResourceReferenceSerializer)
    def get_resource(self, obj: Expense) -> dict[str, int | str]:
        """One polymorphic reference with its kind as ``type`` (REL-13, audit E-14)."""
        return {"id": obj.resource_id, "name": _resource_label(obj), "type": obj.resource_type.model}

    @extend_schema_field(NamedReferenceSerializer(allow_null=True))
    def get_room(self, obj: Expense) -> dict[str, int | str] | None:
        if obj.resource_type and obj.resource_type.model == "room":
            return {"id": obj.resource_id, "name": _resource_label(obj)}
        return None


class ExpensePaymentWriteSerializer(serializers.ModelSerializer):
    """Write shape for payments (RW-1). The expense is taken from the URL, never the body."""

    transaction_type = serializers.ChoiceField(choices=PaymentTransactionType.choices, required=False)
    paid_date = serializers.DateField(source="paid_at")
    total = MoneyField(currency="expense.currency", min_value=0, help_text="In the expense's currency.")

    class Meta:
        model = ExpensePayment
        fields = ("transaction_type", "total", "paid_date", "reference", "notes")


class ExpensePaymentSerializer(BlankAsNullMixin, AppModelSerializer):
    """Read shape for payments; ``paid_date`` is a calendar date (NAM-3)."""

    transaction_type = choice_field(PaymentTransactionType.choices)
    paid_date = serializers.DateField(source="paid_at", read_only=True)
    total = MoneyField(currency="expense.currency", read_only=True)

    class Meta:
        model = ExpensePayment
        fields = (
            "id", "transaction_type", "total", "paid_date", "reference", "notes",
            "created_at", "updated_at",
        )
        read_only_fields = fields


class FinancialReportQuerySerializer(TemporalRangeQueryMixin, serializers.Serializer):
    """Filters of the financial report and of its rows (audit E-08, E-23).

    Every filter value is checked: an unknown expense type, billing period, status or currency is a 400, not an
    empty report. The start-date window follows ADR 003: ``start_date_after`` is the first start date kept and
    ``start_date_before`` the first one left out. ``from_date`` and ``to_date`` (both inclusive) still work for one
    release and are read as that window.
    """

    temporal_range_fields = ("start_date_after", "start_date_before")

    room_id = serializers.IntegerField(min_value=1, required=False)
    resource_kind = serializers.ChoiceField(choices=RESOURCE_KIND_CHOICES, required=False)
    resource_id = serializers.IntegerField(min_value=1, required=False)
    expense_type = serializers.ChoiceField(choices=EXPENSE_TYPE_CHOICES, required=False)
    billing_period = serializers.ChoiceField(choices=BILLING_PERIOD_CHOICES, required=False)
    status = serializers.ChoiceField(choices=PAYMENT_STATUS_CHOICES, required=False, help_text="Payment status.")
    start_date_after = TemporalBoundField(
        mode="date", required=False, help_text="First start date kept (YYYY-MM-DD)."
    )
    start_date_before = TemporalBoundField(
        mode="date",
        required=False,
        help_text=(
            "First start date left out (YYYY-MM-DD). To include December 2026, send "
            "start_date_after=2026-12-01 and start_date_before=2027-01-01."
        ),
    )
    from_date = serializers.DateField(
        required=False, help_text="Deprecated, use start_date_after. Still read for one release."
    )
    to_date = serializers.DateField(
        required=False,
        help_text="Deprecated, use start_date_before with the next day. Inclusive; still read for one release.",
    )
    currency = serializers.RegexField(
        r"^[A-Z]{3}\Z",
        required=False,
        default=get_default_currency,
        help_text="ISO 4217 code in upper case; defaults to the default currency.",
        error_messages={"invalid": 'Enter an ISO 4217 currency code in uppercase, for example "EUR".'},
    )

    def validate(self, attrs):
        # The old inclusive names map onto the ADR 003 window before its order is checked.
        for old, new, shift in (("from_date", "start_date_after", 0), ("to_date", "start_date_before", 1)):
            value = attrs.pop(old, None)
            if value is None:
                continue
            if attrs.get(new) is not None:
                raise serializers.ValidationError({old: f"Send {new} or {old}, not both."}, code="invalid")
            attrs[new] = value + timedelta(days=shift)
        attrs = super().validate(attrs)
        if attrs.get("resource_id") is not None and attrs.get("resource_kind") is None:
            raise serializers.ValidationError(
                {"resource_kind": "resource_kind is required when filtering by resource_id."}
            )
        if attrs.get("room_id") is not None and attrs.get("resource_kind") not in (None, "room"):
            raise serializers.ValidationError(
                {"resource_kind": "Cannot combine room_id with a non-room resource_kind."}
            )
        return attrs


def _report_currency(row, field) -> str:
    """Every amount of a financial report is in the report's currency."""
    return field.root.instance["currency"]


def _report_money(source: str) -> MoneyField:
    return MoneyField(amount=source, currency=_report_currency, read_only=True)


class FinancialReportSummarySerializer(serializers.Serializer):
    budgeted = _report_money("total_budgeted")
    paid = _report_money("total_paid")
    pending = _report_money("total_pending")
    refunded = _report_money("total_refunded")
    expense_count = serializers.IntegerField()
    payment_count = serializers.IntegerField()


class FinancialReportTypeBreakdownSerializer(serializers.Serializer):
    expense_type = serializers.SerializerMethodField()
    count = serializers.IntegerField()
    cost = _report_money("amount")
    paid = _report_money("paid_amount")
    pending = _report_money("pending_amount")


class FinancialReportRoomBreakdownSerializer(serializers.Serializer):
    room = serializers.SerializerMethodField()  # REL-14
    count = serializers.IntegerField()
    cost = _report_money("amount")
    paid = _report_money("paid_amount")
    pending = _report_money("pending_amount")


class FinancialReportStatusBreakdownSerializer(serializers.Serializer):
    status = serializers.SerializerMethodField()
    count = serializers.IntegerField()
    cost = _report_money("amount")


class FinancialReportPeriodBreakdownSerializer(serializers.Serializer):
    billing_period = serializers.SerializerMethodField()
    count = serializers.IntegerField()
    cost = _report_money("amount")
    paid = _report_money("paid_amount")


class FinancialReportItemsQuerySerializer(FinancialReportQuerySerializer, PageNumberQuerySerializer):
    """The report's filters plus a page (audit E-08)."""


@embedded_resource
class FinancialReportItemSerializer(BlankAsNullMixin, serializers.Serializer):
    """One expense row of the report (REL-15), from ``list_financial_report_items``."""

    id = serializers.IntegerField()
    name = serializers.CharField()
    expense_type = choice_field(EXPENSE_TYPE_CHOICES)
    cost = MoneyField(read_only=True)
    paid = MoneyField(amount="net_paid", read_only=True)
    pending = MoneyField(amount="pending", read_only=True)
    payment_status = choice_field(PAYMENT_STATUS_CHOICES)
    billing_period = choice_field(BILLING_PERIOD_CHOICES)
    supplier = serializers.CharField(read_only=True)
    reference = serializers.CharField(read_only=True)
    start_date = serializers.DateField(source="valid_from")
    end_date = serializers.DateField(source="valid_until", allow_null=True)
    resource = serializers.SerializerMethodField()
    room = serializers.SerializerMethodField()

    class Meta:
        model = Expense  # BlankAsNullMixin reads which text fields may be blank

    @extend_schema_field(ExpenseResourceReferenceSerializer)
    def get_resource(self, obj: Expense) -> dict[str, int | str]:
        """One polymorphic reference with its kind as ``type`` (REL-13, audit E-14)."""
        return {"id": obj.resource_id, "name": _resource_label(obj), "type": obj.resource_type.model}

    @extend_schema_field(NamedReferenceSerializer(allow_null=True))
    def get_room(self, obj: Expense) -> dict[str, int | str] | None:
        if obj.resource_type.model == "room":
            return {"id": obj.resource_id, "name": _resource_label(obj)}
        return None


def _room(row) -> dict:
    return {"id": row["room_id"], "name": row["room_name"] or f"Room {row['room_id']}"}


def _with_choice_getters(cls, **fields):
    """Add ``get_<field>`` methods rendering dict values as ENU-1 choices."""
    for field_name, (key, choices) in fields.items():

        @extend_schema_field(ChoiceSerializer)
        def getter(self, row, key=key, choices=choices) -> dict[str, str] | None:
            return to_choice(row[key], choices)

        setattr(cls, f"get_{field_name}", getter)
    return cls


@extend_schema_field(NamedReferenceSerializer)
def _get_room(self, row) -> dict:
    return _room(row)


_with_choice_getters(FinancialReportTypeBreakdownSerializer, expense_type=("expense_type", EXPENSE_TYPE_CHOICES))
_with_choice_getters(FinancialReportStatusBreakdownSerializer, status=("status", PAYMENT_STATUS_CHOICES))
_with_choice_getters(FinancialReportPeriodBreakdownSerializer, billing_period=("billing_period", BILLING_PERIOD_CHOICES))
FinancialReportRoomBreakdownSerializer.get_room = _get_room


class FinancialReportResponseSerializer(serializers.Serializer):
    currency = serializers.CharField()
    summary = FinancialReportSummarySerializer()
    by_expense_type = serializers.ListField(child=FinancialReportTypeBreakdownSerializer())
    by_room = serializers.ListField(child=FinancialReportRoomBreakdownSerializer())
    by_status = serializers.ListField(child=FinancialReportStatusBreakdownSerializer())
    by_billing_period = serializers.ListField(child=FinancialReportPeriodBreakdownSerializer())


__all__ = [
    "ExpenseCreateSerializer",
    "ExpenseListQuerySerializer",
    "ExpensePaymentSerializer",
    "ExpensePaymentWriteSerializer",
    "ExpenseSerializer",
    "ExpenseWriteSerializer",
    "FinancialReportItemSerializer",
    "FinancialReportItemsQuerySerializer",
    "FinancialReportPeriodBreakdownSerializer",
    "FinancialReportQuerySerializer",
    "FinancialReportResponseSerializer",
    "FinancialReportRoomBreakdownSerializer",
    "FinancialReportStatusBreakdownSerializer",
    "FinancialReportSummarySerializer",
    "FinancialReportTypeBreakdownSerializer",
    "RoomExpenseListQuerySerializer",
]
