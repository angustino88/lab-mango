"""Service record request and response payloads; serializers never save models."""

from django.urls import reverse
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
from core.labs.features.maintenance.application import NOTES_MAX_LENGTH
from core.labs.features.maintenance.queries import (
    DEFAULT_DUE_WITHIN_DAYS,
    DUE_STATES,
    MAX_DUE_WITHIN_DAYS,
    RESOURCE_MODELS,
    due_state_of,
    resource_type_of,
)
from core.labs.models import ResourceServiceRecord

DUE_STATE_CHOICES = [("overdue", "Overdue"), ("due_soon", "Due soon")]


class ServiceRecordResourceSerializer(serializers.Serializer):
    """REL-13 polymorphic relation to the room, station, bench or equipment unit that was serviced."""

    id = serializers.IntegerField(read_only=True)
    name = serializers.CharField(read_only=True)
    type = serializers.ChoiceField(choices=tuple(RESOURCE_MODELS), read_only=True)

    class Meta:
        ref_name = "LabsServiceRecordResource"


class ServiceRecordSerializer(AppModelSerializer):
    resource = serializers.SerializerMethodField()
    kind = serializers.SerializerMethodField()
    result = serializers.SerializerMethodField()
    performed_by = UserReferenceSerializer(read_only=True, allow_null=True)
    due_state = serializers.SerializerMethodField(
        help_text="overdue when next_due_at has passed, due_soon when it is still ahead, null without a due date."
    )
    has_certificate = serializers.SerializerMethodField()
    certificate_download_url = serializers.SerializerMethodField(
        help_text="Authenticated download of the certificate; null when none is attached."
    )

    class Meta:
        model = ResourceServiceRecord
        fields = (
            "id",
            "resource",
            "kind",
            "performed_at",
            "next_due_at",
            "due_state",
            "result",
            "vendor",
            "certificate_no",
            "has_certificate",
            "certificate_download_url",
            "notes",
            "performed_by",
            "created_at",
            "updated_at",
        )
        read_only_fields = fields
        ref_name = "LabsServiceRecord"

    @extend_schema_field(ServiceRecordResourceSerializer)
    def get_resource(self, obj) -> dict:
        resource_type = resource_type_of(obj)
        target = obj.resource
        name = relation_name(target) if target is not None else f"Deleted {resource_type}"  # REL-12
        return {"id": int(obj.resource_object_id), "name": name, "type": resource_type}

    @extend_schema_field(ChoiceReferenceSerializer)
    def get_kind(self, obj) -> dict[str, str] | None:
        return to_choice_reference(obj.kind, ResourceServiceRecord.Kind.choices)

    @extend_schema_field(ChoiceReferenceSerializer)
    def get_result(self, obj) -> dict[str, str] | None:
        return to_choice_reference(obj.result, ResourceServiceRecord.Result.choices)

    @extend_schema_field(ChoiceSerializer(allow_null=True))
    def get_due_state(self, obj) -> dict[str, str] | None:
        return to_choice(due_state_of(obj), DUE_STATE_CHOICES)

    def get_has_certificate(self, obj) -> bool:
        return bool(obj.certificate)

    @extend_schema_field(serializers.CharField(allow_null=True))
    def get_certificate_download_url(self, obj) -> str | None:
        if not obj.certificate:
            return None
        return reverse("api:service-record-certificate", kwargs={"service_record_id": obj.pk})


class ServiceRecordCreateSerializer(ResourceWriteSerializerMixin, serializers.Serializer):
    resource_type = serializers.ChoiceField(choices=tuple(RESOURCE_MODELS))
    resource_id = serializers.IntegerField(min_value=1)
    kind = serializers.ChoiceField(choices=ResourceServiceRecord.Kind.choices)
    performed_at = serializers.DateTimeField(help_text="When the work was done; not in the future.")
    result = serializers.ChoiceField(
        choices=ResourceServiceRecord.Result.choices, required=False, default=ResourceServiceRecord.Result.PASS
    )
    next_due_at = serializers.DateTimeField(
        required=False,
        allow_null=True,
        default=None,
        help_text="When it is due again. Leave empty for equipment calibrated only when needed.",
    )
    vendor = serializers.CharField(required=False, allow_blank=True, default="", max_length=255)
    certificate_no = serializers.CharField(required=False, allow_blank=True, default="", max_length=100)
    notes = serializers.CharField(required=False, allow_blank=True, default="", max_length=NOTES_MAX_LENGTH)


class ServiceRecordCertificateUploadSerializer(serializers.Serializer):
    file = serializers.FileField(help_text="Certificate or report: PDF, PNG or JPEG; at most 10 MB.")


class ServiceRecordListQuerySerializer(serializers.Serializer):
    resource_type = serializers.ChoiceField(choices=tuple(RESOURCE_MODELS), required=False)
    resource_id = serializers.IntegerField(min_value=1, required=False)
    kind = serializers.ChoiceField(choices=ResourceServiceRecord.Kind.choices, required=False)
    result = serializers.ChoiceField(choices=ResourceServiceRecord.Result.choices, required=False)

    def validate(self, attrs):
        if "resource_id" in attrs and "resource_type" not in attrs:
            raise serializers.ValidationError({"resource_type": "Provide resource_type together with resource_id."})
        return attrs


class ServiceRecordDueQuerySerializer(serializers.Serializer):
    within_days = serializers.IntegerField(
        min_value=1,
        max_value=MAX_DUE_WITHIN_DAYS,
        required=False,
        default=DEFAULT_DUE_WITHIN_DAYS,
        help_text="Include records due within this many days (overdue ones are always included).",
    )
    due_state = serializers.ChoiceField(choices=DUE_STATES, required=False)
    kind = serializers.ChoiceField(choices=ResourceServiceRecord.Kind.choices, required=False)
    resource_type = serializers.ChoiceField(choices=tuple(RESOURCE_MODELS), required=False)
    q = serializers.CharField(
        required=False,
        min_length=1,
        max_length=200,
        help_text="Keep resources whose SKU or name contains this text.",
    )


__all__ = [
    "ServiceRecordCertificateUploadSerializer",
    "ServiceRecordCreateSerializer",
    "ServiceRecordDueQuerySerializer",
    "ServiceRecordListQuerySerializer",
    "ServiceRecordSerializer",
]
