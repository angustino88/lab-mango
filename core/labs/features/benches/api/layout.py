"""Shared physical arrangement of the devices on one bench."""

from drf_api_contracts import OperationContract, ResponseContract
from rest_framework import serializers
from rest_framework.response import Response

from core.common.api.permissions import HasAPIKeyAccess, api_key_writes_enabled
from core.common.api.summary_serializers import choice_field
from core.common.cache import compute_strong_etag, etag_matches
from core.common.domain.errors import InvalidQuery, ValidationFailed
from core.labs.features.base import CommandAPIView, operation
from core.labs.features.base.access import BENCH_LAYOUT_ACCESS
from core.labs.features.equipment.contracts import SaveBenchLayoutInput
from core.labs.features.equipment.public import DIMENSIONS_SOURCE_CHOICES, get_bench_layout, save_bench_layout
from core.users.public import LabsPermission, has_permission


class BenchLayoutPositionSerializer(serializers.Serializer):
    x_mm = serializers.IntegerField(min_value=0, max_value=10000)
    y_mm = serializers.IntegerField(min_value=0, max_value=10000)
    # A bench has up to 5 tiers; a rack bench has one per compartment of the rack's model (at most 32).
    level = serializers.IntegerField(min_value=0, max_value=31)
    rotation_deg = serializers.IntegerField(min_value=0, max_value=359)


class BenchLayoutPlacementSerializer(serializers.Serializer):
    equipment_id = serializers.IntegerField(min_value=1)
    assignment_id = serializers.IntegerField(min_value=1)
    position = BenchLayoutPositionSerializer(allow_null=True)


class BenchLayoutWriteSerializer(serializers.Serializer):
    version = serializers.IntegerField(min_value=0)
    revision = serializers.CharField(min_length=1, max_length=64)
    items: serializers.ListSerializer = serializers.ListSerializer(
        child=BenchLayoutPlacementSerializer(), max_length=200
    )


class BenchLayoutFootprintSerializer(serializers.Serializer):
    width = serializers.FloatField()
    depth = serializers.FloatField()


class BenchLayoutItemSerializer(BenchLayoutPlacementSerializer):
    category = serializers.CharField(allow_null=True)
    footprint_mm = BenchLayoutFootprintSerializer()
    height_mm = serializers.FloatField(allow_null=True)
    # Recorded: the equipment's own width/length; typical for category; or the generic 160 x 100 mm fallback.
    dimensions_source = choice_field(DIMENSIONS_SOURCE_CHOICES)
    is_out_of_bounds = serializers.BooleanField()


class BenchLayoutSurfaceSerializer(serializers.Serializer):
    level = serializers.IntegerField()
    name = serializers.CharField()
    width_mm = serializers.IntegerField()
    depth_mm = serializers.IntegerField()
    origin_x_mm = serializers.IntegerField()
    origin_y_mm = serializers.IntegerField()
    height_mm = serializers.IntegerField()

    def get_fields(self):
        fields = super().get_fields()
        fields["source"] = serializers.CharField()
        # Set when the tier is a storage compartment of the bench's rack (source "storage_compartment").
        fields["compartment_id"] = serializers.CharField(allow_null=True)
        # The one equipment category the tier takes (a monitor carriage holds "Display"); null takes anything.
        fields["holds"] = serializers.CharField(allow_null=True)
        # How tall a device on the tier may be (a compartment's inside height); null when nothing above limits it.
        # A taller device is flagged (warning height_exceeded), except on a tier that holds one category.
        fields["clear_height_mm"] = serializers.IntegerField(allow_null=True)
        # The 3D model a device on this tier is drawn as (a monitor hung on a carriage, with no stand); null when
        # devices show their own model.
        fields["mount_visual_model_id"] = serializers.IntegerField(allow_null=True)
        return fields


class BenchLayoutWarningSerializer(serializers.Serializer):
    code = serializers.CharField()
    equipment_ids = serializers.ListField(child=serializers.IntegerField())


class BenchLayoutActorSerializer(serializers.Serializer):
    id = serializers.IntegerField()
    name = serializers.CharField()


class BenchLayoutSerializer(serializers.Serializer):
    bench_id = serializers.IntegerField()
    version = serializers.IntegerField()
    revision = serializers.CharField()
    surfaces = BenchLayoutSurfaceSerializer(many=True)
    items = BenchLayoutItemSerializer(many=True)
    warnings = BenchLayoutWarningSerializer(many=True)
    updated_at = serializers.DateTimeField(allow_null=True)
    updated_by = BenchLayoutActorSerializer(allow_null=True)
    can_edit = serializers.BooleanField()


class BenchLayoutAPIView(CommandAPIView):
    permission_classes = BENCH_LAYOUT_ACCESS
    schema_tags = ("Benches",)
    get_contract = OperationContract(
        success=ResponseContract.success("BenchLayoutRead", BenchLayoutSerializer),
        bad_request=ResponseContract.bad_request(),
        forbidden=ResponseContract.forbidden(),
        not_found=ResponseContract.not_found(),
        validation_error=ResponseContract.problem(422),
    )
    put_contract = operation(
        "BenchLayoutSave", BenchLayoutSerializer, request=BenchLayoutWriteSerializer, forbidden=True
    )

    def _layout_response(self, layout):
        layout["can_edit"] = has_permission(self.request.user, LabsPermission.LAB_OPERATIONS_MANAGE) or (
            api_key_writes_enabled() and HasAPIKeyAccess().has_permission(self.request, self)
        )
        response = self.respond(layout)
        etag = compute_strong_etag(response.data)
        if self.request.method == "GET" and etag_matches(self.request.headers.get("If-None-Match"), etag):
            response = Response(status=304)
        response["ETag"] = etag
        response["Cache-Control"] = "private, no-cache"
        return response

    def handle_get(self, request, bench_id):
        if request.query_params:
            raise InvalidQuery("This endpoint accepts no query parameters.")
        return self._layout_response(get_bench_layout(bench_id=bench_id))

    def handle_put(self, request, bench_id):
        if request.query_params:
            raise InvalidQuery("This endpoint accepts no query parameters.")
        if (
            isinstance(request.data, dict)
            and isinstance(request.data.get("items"), list)
            and len(request.data["items"]) > 200
        ):
            raise ValidationFailed("At most 200 devices may be submitted.", code="max_items")
        serializer, error = self.validate_request()
        if error is not None:
            return error
        assert serializer is not None
        data = serializer.validated_data
        command = SaveBenchLayoutInput(bench_id, data["version"], data["revision"], tuple(data["items"]))
        return self._layout_response(save_bench_layout(command, actor=self.acting_user))
