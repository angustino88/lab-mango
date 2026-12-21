"""Payload shapes for agent commands: operator requests and responses, agent envelopes and reports."""

from rest_framework import serializers

from core.agents.models import AgentCommandAction, AgentCommandStatus
from core.common.api.summary_serializers import UserReferenceSerializer, choice_field

from ..application import REPORTABLE_STATUSES
from ..contracts import (
    DEFAULT_DELAY_SECONDS,
    DEFAULT_TTL_SECONDS,
    MAX_DELAY_SECONDS,
    MAX_NOTIFY_MESSAGE,
    MAX_RESULT_DETAIL,
    MAX_TTL_SECONDS,
    MIN_DELAY_SECONDS,
    MIN_TTL_SECONDS,
)


class RestartParamsSerializer(serializers.Serializer):
    delay_seconds = serializers.IntegerField(
        min_value=MIN_DELAY_SECONDS,
        max_value=MAX_DELAY_SECONDS,
        default=DEFAULT_DELAY_SECONDS,
        help_text="Seconds between the Windows restart warning and the restart.",
    )
    notify_message = serializers.CharField(
        max_length=MAX_NOTIFY_MESSAGE,
        allow_blank=True,
        default="",
        help_text="Shown to the signed-in user in the restart warning.",
    )

    class Meta:
        ref_name = "AgentRestartParams"


class AgentCommandCreateSerializer(serializers.Serializer):
    action = serializers.ChoiceField(choices=AgentCommandAction.choices)
    params = RestartParamsSerializer(required=False)
    ttl_seconds = serializers.IntegerField(
        min_value=MIN_TTL_SECONDS,
        max_value=MAX_TTL_SECONDS,
        default=DEFAULT_TTL_SECONDS,
        help_text="How long the command waits for the agent; after that it expires and never runs.",
    )
    is_booking_override = serializers.BooleanField(
        source="override_active_session",
        default=False,
        help_text="Restart even though a booking is in progress on this computer. Needs a reason.",
    )
    reason = serializers.CharField(max_length=500, allow_blank=True, default="")

    def validate(self, attrs):
        if attrs.get("override_active_session") and not attrs.get("reason", "").strip():
            raise serializers.ValidationError({"reason": "Required when is_booking_override is true."})
        return attrs


class AgentCommandSerializer(serializers.Serializer):
    id = serializers.UUIDField(read_only=True)
    action = choice_field(AgentCommandAction.choices)
    status = choice_field(AgentCommandStatus.choices)
    params = serializers.DictField(read_only=True)
    is_booking_override = serializers.BooleanField(source="override_active_session", read_only=True)
    reason = serializers.CharField(read_only=True)
    created_by = UserReferenceSerializer(read_only=True)
    cancelled_by = UserReferenceSerializer(read_only=True, allow_null=True)
    created_at = serializers.DateTimeField(read_only=True)
    expires_at = serializers.DateTimeField(read_only=True)
    dispatched_at = serializers.DateTimeField(read_only=True, allow_null=True)
    acked_at = serializers.DateTimeField(read_only=True, allow_null=True)
    completed_at = serializers.DateTimeField(read_only=True, allow_null=True)
    result_code = serializers.CharField(read_only=True)
    result_detail = serializers.CharField(read_only=True)

    class Meta:
        ref_name = "AgentCommand"


class AgentCommandEnvelopeSerializer(serializers.Serializer):
    """The signed envelope exactly as stored; the agent verifies ``sig`` over the documented message."""

    v = serializers.IntegerField(read_only=True)
    backend_key = serializers.CharField(read_only=True)
    agent_uid = serializers.CharField(read_only=True)
    command_id = serializers.CharField(read_only=True)
    action = serializers.CharField(read_only=True)
    params = serializers.DictField(read_only=True)
    issued_at = serializers.DateTimeField(read_only=True, help_text="Signed as written: UTC, whole seconds, `Z`.")
    expires_at = serializers.DateTimeField(read_only=True, help_text="Signed as written: UTC, whole seconds, `Z`.")
    key_id = serializers.CharField(read_only=True)
    sig = serializers.CharField(read_only=True)

    class Meta:
        ref_name = "AgentCommandEnvelope"


class AgentCommandReportSerializer(serializers.Serializer):
    status = serializers.ChoiceField(choices=REPORTABLE_STATUSES)
    boot_time = serializers.DateTimeField(
        required=False, allow_null=True, help_text="When the computer last booted; required for reboot_pending."
    )
    result_code = serializers.CharField(max_length=64, allow_blank=True, default="")
    detail = serializers.CharField(max_length=MAX_RESULT_DETAIL, allow_blank=True, default="")

    class Meta:
        ref_name = "AgentCommandReport"


class AgentCommandReportResultSerializer(serializers.Serializer):
    command_id = serializers.UUIDField(source="pk", read_only=True)
    status = choice_field(AgentCommandStatus.choices)

    class Meta:
        ref_name = "AgentCommandReportResult"


class AgentCommandKeySerializer(serializers.Serializer):
    key_id = serializers.CharField(read_only=True)
    public_key = serializers.CharField(read_only=True, help_text="base64url DER SubjectPublicKeyInfo, Ed25519.")

    class Meta:
        ref_name = "AgentCommandKey"
