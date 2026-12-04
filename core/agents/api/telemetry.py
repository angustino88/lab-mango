"""Signed gateway endpoints: configuration, discovery and readings (docs/proposals/environment-telemetry.md §7.1)."""

import hashlib
import json
from typing import Any
from uuid import UUID

from django.core.cache import cache
from django.utils.cache import patch_vary_headers
from drf_api_contracts import OperationContract, ResponseContract
from drf_spectacular.utils import OpenApiParameter, OpenApiResponse
from rest_framework import serializers
from rest_framework.response import Response

from core.agents.api.authentication import IsAuthenticatedAgent
from core.agents.api.observation_authentication import ObservationSignatureAuthentication
from core.common.api.command_views import CommandAPIView
from core.common.api.strict_json import StrictObjectJSONParser
from core.common.domain.errors import BadRequest, Conflict
from core.labs.features.telemetry.public import (
    DiscoveredDevice,
    IngestOperation,
    IngestReading,
    gateway_config,
    ingest_samples,
    record_discoveries,
)


class TelemetryReadingSerializer(serializers.Serializer):
    channel_id = serializers.IntegerField(min_value=1)
    value = serializers.DecimalField(max_digits=14, decimal_places=4, required=False, allow_null=True, default=None)
    status = serializers.ChoiceField(choices=("ok", "no_response", "error"), required=False, default="ok")
    profile_version = serializers.CharField(max_length=64, required=False, allow_blank=True, default="")

    def validate(self, attrs):
        if attrs["status"] == "ok" and attrs["value"] is None:
            raise serializers.ValidationError({"value": "A reading with status ok needs a value."})
        if attrs["status"] != "ok" and attrs["value"] is not None:
            raise serializers.ValidationError({"value": "Send no value when the channel did not answer."})
        return attrs


class TelemetrySampleSerializer(serializers.Serializer):
    device_uid = serializers.CharField(max_length=64)
    sample_id = serializers.UUIDField(help_text="One per source poll cycle; persisted before the first send.")
    observed_at = serializers.DateTimeField()
    config_version = serializers.IntegerField(min_value=0, required=False)
    readings = TelemetryReadingSerializer(many=True, allow_empty=False)

    def validate_readings(self, value):
        if len(value) > 200:
            raise serializers.ValidationError("Send at most 200 readings per operation.")
        return value


class TelemetryOperationSerializer(serializers.Serializer):
    def get_fields(self):
        # "data" is the bulk envelope key (BLK-1); declared here because it shadows Serializer.data.
        fields = super().get_fields()
        fields["data"] = TelemetrySampleSerializer()
        return fields


class TelemetryBulkSerializer(serializers.Serializer):
    mode = serializers.ChoiceField(choices=("partial",))
    operations = TelemetryOperationSerializer(many=True, allow_empty=False)

    def validate_operations(self, value):
        if len(value) > 500:
            raise serializers.ValidationError("Send at most 500 operations per batch.")
        return value


class TelemetryOperationErrorSerializer(serializers.Serializer):
    code = serializers.CharField()
    reading = serializers.IntegerField(required=False, help_text="Index of the rejected reading in the operation.")


class TelemetryOperationResultSerializer(serializers.Serializer):
    # Plain code for gateway software (proposal §7.1), not an operator-facing {value, label} choice.
    status = serializers.CharField(help_text="accepted, duplicate, partially_accepted or rejected.")

    def get_fields(self):
        # Declared here because "errors" shadows Serializer.errors.
        fields = super().get_fields()
        fields["errors"] = TelemetryOperationErrorSerializer(many=True)
        return fields


class TelemetryIngestResultSerializer(serializers.Serializer):
    results = TelemetryOperationResultSerializer(many=True)
    config_version = serializers.IntegerField(help_text="Re-pull the configuration when this is newer.")


MAX_INGEST_BYTES = 262144
REPLAY_FOR_S = 24 * 3600


def _idempotency_key(raw: str | None) -> str | None:
    if raw is None:
        return None
    try:
        if len(raw) > 64:
            raise ValueError
        key = UUID(raw)
        if str(key) != raw.lower():
            raise ValueError
    except TypeError, ValueError:
        raise BadRequest("Idempotency-Key must be a UUID.", code="invalid_idempotency_key") from None
    return str(key)


class AgentTelemetrySamplesAPIView(CommandAPIView):
    """Readings from a gateway's sources. Each operation is one source's poll cycle; readings are judged one
    by one and attributed through the channel's binding, never through ids in the body. Replays are safe:
    an already stored `sample_id` reports `duplicate`.

    With an `Idempotency-Key`, a retry of the same batch within 24 h gets the first response again
    (`Idempotency-Replayed: true`); the key reused with a different body is `409`. Race guard: two
    concurrent first sends of one key both run, and `sample_id` deduplication keeps that harmless.
    """

    authentication_classes = [ObservationSignatureAuthentication]
    permission_classes: Any = [IsAuthenticatedAgent]
    parser_classes = [StrictObjectJSONParser]
    schema_tags = ("Agents",)
    post_contract = OperationContract(
        parameters=[
            OpenApiParameter(
                "Idempotency-Key",
                str,
                OpenApiParameter.HEADER,
                required=False,
                description="UUID per batch; reuse it on retry with the same body to get the first response.",
            )
        ],
        request=TelemetryBulkSerializer,
        success=ResponseContract.success("AgentTelemetryIngest", TelemetryIngestResultSerializer),
        bad_request=ResponseContract.problem(400),
        unauthorized=ResponseContract.problem(401),
        forbidden=ResponseContract.problem(403),
        conflict=ResponseContract.problem(409),
        payload_too_large=ResponseContract.problem(413),
        validation_failed=ResponseContract.problem(422),
        rate_limited=ResponseContract.problem(429),
    )

    def finalize_response(self, request, response, *args, **kwargs):
        response = super().finalize_response(request, response, *args, **kwargs)
        response["Cache-Control"] = "no-store"
        patch_vary_headers(response, ("Accept", "Accept-Language"))
        return response

    def handle_post(self, request):
        if request.query_params:
            raise BadRequest("This endpoint accepts no query parameters.", code="invalid_query")
        # The signature check already read the raw bytes; refuse oversized batches before decoding them.
        if len(request.body) > MAX_INGEST_BYTES:
            return self.respond_problem(
                "payload_too_large", code="payload_too_large", detail="A batch may be at most 256 KiB."
            )
        key = _idempotency_key(request.headers.get("Idempotency-Key"))
        equipment_id = request.user.identity.equipment_id
        cache_key = f"telemetry:ingest:{equipment_id}:{key}" if key else None
        digest = hashlib.sha256(request.body).hexdigest()
        if cache_key is not None:
            stored = cache.get(cache_key)
            if stored is not None:
                if stored["digest"] != digest:
                    raise Conflict(
                        "This Idempotency-Key was already used for a different batch.",
                        code="idempotency_key_reused",
                    )
                response = Response(stored["data"], status=200)
                response["Idempotency-Replayed"] = "true"
                return response
        serializer, error = self.validate_request()
        if error is not None:
            return error
        assert serializer is not None
        operations = [
            IngestOperation(
                device_uid=item["data"]["device_uid"],
                sample_id=item["data"]["sample_id"],
                observed_at=item["data"]["observed_at"],
                config_version=item["data"].get("config_version"),
                readings=tuple(
                    IngestReading(
                        channel_id=reading["channel_id"],
                        value=reading["value"],
                        status=reading["status"],
                        profile_version=reading["profile_version"],
                    )
                    for reading in item["data"]["readings"]
                ),
            )
            for item in serializer.validated_data["operations"]
        ]
        response = self._execute(lambda: ingest_samples(gateway_equipment_id=equipment_id, operations=operations))
        if cache_key is not None and response.status_code == 200:
            cache.set(cache_key, {"digest": digest, "data": response.data}, REPLAY_FOR_S)
        return response


# ---- configuration -------------------------------------------------------------------------------


class GatewayConfigChannelSerializer(serializers.Serializer):
    channel_id = serializers.IntegerField()
    metric = serializers.CharField(help_text="Metric key, e.g. power_w.")
    address = serializers.DictField(required=False, help_text="Protocol-specific, e.g. {unit_id} for Modbus.")
    profile = serializers.CharField(required=False, help_text="Device profile reference `<key>@<version>`.")


class GatewayConfigSourceSerializer(serializers.Serializer):
    device_uid = serializers.CharField()
    kind = serializers.CharField(help_text="Source kind, e.g. modbus_tcp.")
    settings = serializers.DictField(help_text="Kind-specific connection settings.")
    channels = GatewayConfigChannelSerializer(many=True)


class GatewayConfigScopeSerializer(serializers.Serializer):
    id = serializers.IntegerField()
    name = serializers.CharField()
    type = serializers.CharField(help_text="room, station or equipment.")


class GatewayConfigProfileSerializer(serializers.Serializer):
    protocol = serializers.CharField()
    read_map = serializers.DictField()


class GatewayConfigScanSerializer(serializers.Serializer):
    device_uid = serializers.CharField()
    kind = serializers.CharField(help_text="Source kind, e.g. modbus_tcp.")
    address = serializers.CharField(help_text="Where to reach it (host or last seen address).")


class GatewayConfigSerializer(serializers.Serializer):
    config_version = serializers.IntegerField(help_text="Report it with every sample operation.")
    scope = GatewayConfigScopeSerializer()
    poll_interval_s = serializers.IntegerField()
    push_interval_s = serializers.IntegerField()
    sources = GatewayConfigSourceSerializer(many=True)
    profiles = serializers.DictField(child=GatewayConfigProfileSerializer(), help_text="Keyed by profile reference.")
    scans = GatewayConfigScanSerializer(
        many=True, help_text="Sources to probe; answer through discovery with `probe`."
    )


class AgentTelemetryConfigAPIView(CommandAPIView):
    """What this gateway polls: sources inside its scope, their channels and the profiles to decode them.
    Strong ETag over the document; send it back in `If-None-Match` to get 304 while nothing changed. Re-pull
    every 60 s and whenever an ingest response carries a newer `config_version`."""

    authentication_classes = [ObservationSignatureAuthentication]
    permission_classes: Any = [IsAuthenticatedAgent]
    parser_classes = [StrictObjectJSONParser]
    schema_tags = ("Agents",)
    get_contract = OperationContract(
        success=ResponseContract.success("AgentTelemetryConfig", GatewayConfigSerializer),
        not_modified=ResponseContract.documented(304, OpenApiResponse(response=None, description="Unchanged")),
        bad_request=ResponseContract.problem(400),
        unauthorized=ResponseContract.problem(401),
        forbidden=ResponseContract.problem(403),
        conflict=ResponseContract.problem(409),
        rate_limited=ResponseContract.problem(429),
    )

    def finalize_response(self, request, response, *args, **kwargs):
        response = super().finalize_response(request, response, *args, **kwargs)
        response["Cache-Control"] = "no-store" if response.status_code >= 400 else "private, no-cache"
        patch_vary_headers(response, ("Accept", "Accept-Language"))
        return response

    def handle_get(self, request):
        if request.body:
            raise BadRequest("GET does not accept a body.", code="unexpected_body")
        if request.query_params:
            raise BadRequest("This endpoint accepts no query parameters.", code="invalid_query")
        equipment_id = request.user.identity.equipment_id
        response = self._execute(lambda: gateway_config(equipment_id))
        if response.status_code != 200:
            return response
        etag = '"' + hashlib.sha256(json.dumps(response.data, sort_keys=True, default=str).encode()).hexdigest() + '"'
        supplied = request.headers.get("If-None-Match", "")
        if any(candidate.strip().removeprefix("W/") in {etag, "*"} for candidate in supplied.split(",")):
            response = Response(status=304)
        response["ETag"] = etag
        return response


# ---- discovery -----------------------------------------------------------------------------------


class DiscoveredDeviceSerializer(serializers.Serializer):
    kind = serializers.CharField(max_length=32, help_text="Source kind, e.g. modbus_tcp.")
    device_uid = serializers.CharField(max_length=64, help_text="MAC address or serial number.")
    address = serializers.CharField(max_length=255, required=False, allow_blank=True, default="")
    manufacturer = serializers.CharField(max_length=120, required=False, allow_blank=True, default="")
    model = serializers.CharField(max_length=120, required=False, allow_blank=True, default="")
    probe = serializers.DictField(
        required=False,
        allow_null=True,
        default=None,
        help_text="Scan findings, only when the configuration listed the device in `scans` "
        "(Modbus: {unit_ids: [...]}); at most 8 KiB.",
    )


class DiscoveryReportSerializer(serializers.Serializer):
    devices = DiscoveredDeviceSerializer(many=True, allow_empty=False)

    def validate_devices(self, value):
        if len(value) > 200:
            raise serializers.ValidationError("Report at most 200 devices at once.")
        return value


class DiscoveryResultSerializer(serializers.Serializer):
    device_uid = serializers.CharField()
    status = serializers.CharField(help_text="discovered, refreshed, known (already claimed) or rejected.")

    def get_fields(self):
        fields = super().get_fields()
        fields["errors"] = TelemetryOperationErrorSerializer(many=True)
        return fields


class DiscoveryReportResultSerializer(serializers.Serializer):
    results = DiscoveryResultSerializer(many=True)


class AgentTelemetryDiscoveriesAPIView(CommandAPIView):
    """Devices this gateway found on its network. Unknown ones become `discovered` sources for staff to claim;
    claimed ones are never changed or reassigned. Idempotent."""

    authentication_classes = [ObservationSignatureAuthentication]
    permission_classes: Any = [IsAuthenticatedAgent]
    parser_classes = [StrictObjectJSONParser]
    schema_tags = ("Agents",)
    post_contract = OperationContract(
        request=DiscoveryReportSerializer,
        success=ResponseContract.success("AgentTelemetryDiscoveries", DiscoveryReportResultSerializer),
        bad_request=ResponseContract.problem(400),
        unauthorized=ResponseContract.problem(401),
        forbidden=ResponseContract.problem(403),
        conflict=ResponseContract.problem(409),
        validation_failed=ResponseContract.problem(422),
        rate_limited=ResponseContract.problem(429),
    )

    def finalize_response(self, request, response, *args, **kwargs):
        response = super().finalize_response(request, response, *args, **kwargs)
        response["Cache-Control"] = "no-store"
        patch_vary_headers(response, ("Accept", "Accept-Language"))
        return response

    def handle_post(self, request):
        if request.query_params:
            raise BadRequest("This endpoint accepts no query parameters.", code="invalid_query")
        serializer, error = self.validate_request()
        if error is not None:
            return error
        assert serializer is not None
        devices = [DiscoveredDevice(**item) for item in serializer.validated_data["devices"]]
        equipment_id = request.user.identity.equipment_id
        return self._execute(
            lambda: {
                "results": [
                    {"device_uid": result.device_uid, "status": result.status, "errors": result.errors}
                    for result in record_discoveries(gateway_equipment_id=equipment_id, devices=devices)
                ]
            }
        )
