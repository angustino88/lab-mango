"""Downtime request and response payloads; serializers never save models."""

from drf_spectacular.utils import extend_schema_field
from rest_framework import serializers

from core.common.api.summary_serializers import ChoiceSerializer, UserReferenceSerializer, to_choice
from core.common.api.wire_names import relation_name
from core.labs.features.base.serializers import (
    AppModelSerializer,
    ChoiceReferenceSerializer,
    ResourceWriteSerializerMixin,
    to_choice_reference,
)
from core.labs.features.downtime.application.targets import RESOURCE_MODELS
from core.labs.features.downtime.queries import STATES, resource_type_of, state_of
from core.labs.models import DowntimeBookingAccess, DowntimeKind, DowntimeReason, ResourceCondition, ResourceDowntime
from core.labs.models.resource.base.downtime import DOWNTIME_CONDITIONS

DOWNTIME_CONDITION_CHOICES = [(value, ResourceCondition(value).label) for value in DOWNTIME_CONDITIONS]
STATE_CHOICES = [(value, value.capitalize()) for value in STATES]


class DowntimeResourceSerializer(serializers.Serializer):
    """REL-13 polymorphic relation to the room, station, bench or equipment the window covers."""

    id = serializers.IntegerField(read_only=True)
    name = serializers.CharField(read_only=True)
    type = serializers.ChoiceField(choices=tuple(RESOURCE_MODELS), read_only=True)

    class Meta:
        ref_name = "LabsDowntimeResource"


class DowntimeSerializer(AppModelSerializer):
    resource = serializers.SerializerMethodField()
    condition = serializers.SerializerMethodField()
    kind = serializers.SerializerMethodField()
    reason = serializers.SerializerMethodField()
    booking_access = serializers.SerializerMethodField(
        help_text=(
            "Who may still book the covered benches: closed (no one) or lab_operators (Lab Coordinators and "
            "Lab Administrators)."
        )
    )
    state = serializers.SerializerMethodField()
    actor = UserReferenceSerializer(source="creator", read_only=True, allow_null=True)
    ended_by = UserReferenceSerializer(read_only=True, allow_null=True)

    class Meta:
        model = ResourceDowntime
        fields = (
            "id",
            "resource",
            "condition",
            "kind",
            "reason",
            "booking_access",
            "state",
            "starts_at",
            "ends_at",
            "cancelled_at",
            "notes",
            "actor",
            "ended_by",
            "created_at",
            "updated_at",
        )
        read_only_fields = fields

    @extend_schema_field(DowntimeResourceSerializer)
    def get_resource(self, obj) -> dict:
        resource_type = resource_type_of(obj)
        target = obj.resource
        name = relation_name(target) if target is not None else f"Deleted {resource_type}"  # REL-12
        return {"id": int(obj.resource_object_id), "name": name, "type": resource_type}

    @extend_schema_field(ChoiceReferenceSerializer)
    def get_condition(self, obj) -> dict[str, str] | None:
        return to_choice_reference(obj.condition, ResourceCondition.choices)

    @extend_schema_field(ChoiceReferenceSerializer)
    def get_kind(self, obj) -> dict[str, str] | None:
        return to_choice_reference(obj.kind, DowntimeKind.choices)

    @extend_schema_field(ChoiceReferenceSerializer)
    def get_reason(self, obj) -> dict[str, str] | None:
        return to_choice_reference(obj.reason, DowntimeReason.choices)

    @extend_schema_field(ChoiceReferenceSerializer)
    def get_booking_access(self, obj) -> dict[str, str] | None:
        return to_choice_reference(obj.booking_access, DowntimeBookingAccess.choices)

    @extend_schema_field(ChoiceSerializer)
    def get_state(self, obj) -> dict[str, str] | None:
        return to_choice(state_of(obj), STATE_CHOICES)


class DowntimeCreateSerializer(ResourceWriteSerializerMixin, serializers.Serializer):
    resource_type = serializers.ChoiceField(choices=tuple(RESOURCE_MODELS))
    resource_id = serializers.IntegerField(min_value=1)
    condition = serializers.ChoiceField(choices=DOWNTIME_CONDITION_CHOICES)
    reason = serializers.ChoiceField(choices=DowntimeReason.choices, required=False, default=DowntimeReason.OTHER)
    kind = serializers.ChoiceField(
        choices=DowntimeKind.choices,
        required=False,
        allow_null=True,
        default=None,
        help_text="Defaults to planned for a window that starts later, otherwise unplanned.",
    )
    starts_at = serializers.DateTimeField(required=False, allow_null=True, default=None, help_text="Default: now.")
    ends_at = serializers.DateTimeField(
        required=False, allow_null=True, default=None, help_text="Empty while the end is not known."
    )
    notes = serializers.CharField(required=False, allow_blank=True, default="", max_length=2000)
    cancel_conflicting_bookings = serializers.BooleanField(
        required=False,
        default=False,
        help_text="Cancel reserved and in-progress bookings that overlap the window, in the same transaction.",
    )
    booking_access = serializers.ChoiceField(
        choices=DowntimeBookingAccess.choices,
        required=False,
        default=DowntimeBookingAccess.CLOSED,
        help_text=(
            "closed (default): no one can book the covered benches. lab_operators: lab coordinators and "
            "administrators can still book them; their overlapping bookings are kept. Not for equipment."
        ),
    )


class DowntimeChangeBookingAccessSerializer(ResourceWriteSerializerMixin, serializers.Serializer):
    booking_access = serializers.ChoiceField(choices=DowntimeBookingAccess.choices)
    cancel_conflicting_bookings = serializers.BooleanField(
        required=False,
        default=False,
        help_text=(
            "When closing a window, cancel the reserved and in-progress bookings that overlap the rest of it, "
            "in the same transaction."
        ),
    )


class DowntimeListQuerySerializer(serializers.Serializer):
    resource_type = serializers.ChoiceField(choices=tuple(RESOURCE_MODELS), required=False)
    resource_id = serializers.IntegerField(min_value=1, required=False)
    state = serializers.ChoiceField(choices=STATES, required=False)
    booking_access = serializers.ChoiceField(choices=DowntimeBookingAccess.choices, required=False)

    def validate(self, attrs):
        if "resource_id" in attrs and "resource_type" not in attrs:
            raise serializers.ValidationError({"resource_type": "Provide resource_type together with resource_id."})
        return attrs


__all__ = [
    "DowntimeChangeBookingAccessSerializer",
    "DowntimeCreateSerializer",
    "DowntimeListQuerySerializer",
    "DowntimeSerializer",
]
