"""Shared serializers for current Labs resource models."""

from collections.abc import Mapping
from decimal import Decimal
from typing import Any

from django.contrib.auth import get_user_model
from drf_spectacular.utils import extend_schema_field
from rest_framework import serializers

from core.common.api import AppModelSerializer
from core.common.api.api_views import RESOURCE_FIELD_IMMUTABLE
from core.common.api.summary_serializers import ChoiceSerializer, UserReferenceSerializer, to_choice
from core.labs.models.auditing.resource_audit import ResourceAudit
from core.labs.models.resource.base.downtime import DowntimeBookingAccess, DowntimeReason
from core.labs.models.resource.base.resource import Department
from core.labs.models.resource.base.service_record import ResourceServiceRecord
from core.labs.models.resource.base.status import ResourceAvailability, ResourceCondition, ResourceLifecycleStatus

User = get_user_model()


class DepartmentSerializer(AppModelSerializer):
    is_active = serializers.BooleanField(source="active", read_only=True)

    class Meta:
        model = Department
        fields = ("id", "name", "description", "is_active")
        ref_name = "LabsDepartment"


class ResourceServiceRecordSerializer(AppModelSerializer):
    kind = serializers.SerializerMethodField()
    result = serializers.SerializerMethodField()
    performed_by = UserReferenceSerializer(read_only=True, allow_null=True)
    certificate_url = serializers.FileField(source="certificate", read_only=True, allow_null=True)

    class Meta:
        model = ResourceServiceRecord
        fields = (
            "id",
            "kind",
            "performed_at",
            "next_due_at",
            "performed_by",
            "vendor",
            "result",
            "certificate_no",
            "certificate_url",
            "notes",
            "created_at",
        )
        ref_name = "LabsResourceServiceRecord"

    @extend_schema_field(ChoiceSerializer)
    def get_kind(self, obj) -> dict[str, str] | None:
        return to_choice(obj.kind, ResourceServiceRecord.Kind.choices)

    @extend_schema_field(ChoiceSerializer)
    def get_result(self, obj) -> dict[str, str] | None:
        return to_choice(obj.result, ResourceServiceRecord.Result.choices)


class ResourceAuditSerializer(AppModelSerializer):
    auditor = UserReferenceSerializer(read_only=True)

    class Meta:
        model = ResourceAudit
        fields = ("id", "auditor", "result", "remarks", "audited_at")
        ref_name = "LabsResourceAudit"


class NamedReferenceSerializer(serializers.Serializer):
    """Compact `{id, name}` object representation of a related entity."""

    id = serializers.IntegerField(read_only=True)
    name = serializers.CharField(read_only=True)

    class Meta:
        ref_name = "LabsNamedReference"


class UIDNamedReferenceSerializer(serializers.Serializer):
    """Compact `{id, uid, name}` object representation when target defines a UUID."""

    id = serializers.IntegerField(read_only=True)
    uid = serializers.UUIDField(read_only=True)
    name = serializers.CharField(read_only=True)

    class Meta:
        ref_name = "LabsUIDNamedReference"


class ChoiceReferenceSerializer(serializers.Serializer):
    """Standard `{value, label}` representation for enum and lifecycle choices."""

    value = serializers.CharField(read_only=True)
    label = serializers.CharField(read_only=True)

    class Meta:
        ref_name = "LabsChoiceReference"


class MoneySerializer(serializers.Serializer):
    """Standard `{amount, currency}` representation for monetary values."""

    amount = serializers.CharField(read_only=True)
    currency = serializers.CharField(read_only=True)

    class Meta:
        ref_name = "LabsMoney"


class CoordinatesSerializer(serializers.Serializer):
    """A WGS 84 position as `{latitude, longitude}` numbers (request TYP-13, response FMT-10)."""

    latitude = serializers.FloatField(min_value=-90, max_value=90)
    longitude = serializers.FloatField(min_value=-180, max_value=180)

    class Meta:
        ref_name = "LabsCoordinates"

    def validate(self, attrs):
        # A PATCH makes nested keys optional too, but a position is one value: never half of one.
        missing = {axis: ["This field is required."] for axis in ("latitude", "longitude") if axis not in attrs}
        if missing:
            raise serializers.ValidationError(missing, code="required")
        return attrs


class Coordinate3DSerializer(serializers.Serializer):
    """Standard `{x, y, z}` representation for 3D coordinates."""

    x = serializers.FloatField(read_only=True)
    y = serializers.FloatField(read_only=True)
    z = serializers.FloatField(read_only=True)

    class Meta:
        ref_name = "LabsCoordinate3D"


class AvailabilitySourceSerializer(serializers.Serializer):
    """REL-13 polymorphic relation to the resource that blocks."""

    id = serializers.IntegerField(read_only=True)
    name = serializers.CharField(read_only=True)
    type = serializers.ChoiceField(choices=("bench", "station", "room"), read_only=True)

    class Meta:
        ref_name = "LabsAvailabilitySource"


class AvailabilitySerializer(serializers.Serializer):
    """Computed ``availability``: problems pass down from room to station to bench (never stored)."""

    status = serializers.SerializerMethodField()
    blocked_by = AvailabilitySourceSerializer(read_only=True, allow_null=True, help_text="The resource that blocks.")
    condition = serializers.SerializerMethodField()
    reason = serializers.SerializerMethodField(help_text="Lifecycle status, or the downtime reason, of blocked_by.")
    booking_access = serializers.SerializerMethodField(
        help_text=(
            "Who may still book while unavailable: lab_operators (coordinators and administrators, every "
            "blocker is downtime open to lab operators) or closed. Empty when available."
        )
    )

    class Meta:
        ref_name = "LabsAvailability"

    @extend_schema_field(ChoiceSerializer)
    def get_status(self, obj) -> dict[str, str] | None:
        return to_choice(obj["value"], ResourceAvailability.choices)

    @extend_schema_field(ChoiceSerializer(allow_null=True))
    def get_condition(self, obj) -> dict[str, str] | None:
        return to_choice(obj["condition"], ResourceCondition.choices)

    @extend_schema_field(ChoiceSerializer(allow_null=True))
    def get_reason(self, obj) -> dict[str, str] | None:
        return to_choice(obj["reason"], [*ResourceLifecycleStatus.choices, *DowntimeReason.choices])

    @extend_schema_field(ChoiceSerializer(allow_null=True))
    def get_booking_access(self, obj) -> dict[str, str] | None:
        return to_choice(obj.get("booking_access"), DowntimeBookingAccess.choices)


def to_choice_reference(value: str | None, choices=None) -> dict[str, str] | None:
    if value is None:
        return None
    choice_dict = dict(choices) if choices else {}
    label = str(choice_dict.get(value, value.replace("_", " ").title()))
    return {"value": str(value), "label": label}


def to_money(amount: Any, currency: Any) -> dict[str, Any] | None:
    if amount is None or currency is None:
        return None
    decimal_amount = amount if isinstance(amount, Decimal) else Decimal(str(amount))
    return {"amount": format(decimal_amount, "f"), "currency": currency}


def _normalized(value):
    return value.strip() if isinstance(value, str) else value


class ResourceWriteSerializerMixin:
    """Reject unsupported keys and return a stable error when SKU is supplied on update."""

    immutable_update_fields = ("sku",)

    def to_internal_value(self, data):
        unknown = set()
        if isinstance(data, Mapping):
            immutable = set(data) & set(self.immutable_update_fields)
            is_update = self.instance is not None or self.context.get("resource_update", False)
            if is_update and self.instance is not None:
                # An unchanged identifier (forms send the whole record back) is accepted and ignored.
                immutable = {
                    name
                    for name in immutable
                    if _normalized(data[name]) != _normalized(getattr(self.instance, name, None))
                }
            if is_update and immutable:
                names = ", ".join(sorted(immutable))
                raise serializers.ValidationError(
                    {
                        "code": [RESOURCE_FIELD_IMMUTABLE],
                        "detail": [f"{names} cannot be changed after resource creation."],
                    }
                )
            if is_update:
                data = {key: value for key, value in data.items() if key not in self.immutable_update_fields}
            unknown = set(data) - set(self.fields)
        if unknown:
            raise serializers.ValidationError({field: "Unknown or read-only field." for field in sorted(unknown)})
        return super().to_internal_value(data)


__all__ = (
    "AvailabilitySerializer",
    "AppModelSerializer",
    "ChoiceReferenceSerializer",
    "Coordinate3DSerializer",
    "DepartmentSerializer",
    "MoneySerializer",
    "NamedReferenceSerializer",
    "ResourceAuditSerializer",
    "ResourceServiceRecordSerializer",
    "ResourceWriteSerializerMixin",
    "UIDNamedReferenceSerializer",
    "to_choice_reference",
    "to_money",
)
