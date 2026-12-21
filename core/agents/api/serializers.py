"""Request and response serializers for agent HTTP endpoints."""

import math

from drf_spectacular.utils import extend_schema_field
from rest_framework import serializers

from core.agents.models import AgentIdentity
from core.agents.queries import AgentHealth, GrantStatus, agent_health, grant_status
from core.common.api.summary_serializers import ChoiceSerializer, UserReferenceSerializer, choice_field, to_choice
from core.common.api.wire_names import relation_object
from core.labs.features.base.serializers import NamedReferenceSerializer
from core.labs.features.bench_bookings.public import AGENT_LOGIN_REFUSAL_REASONS
from core.labs.models import ComputingActivityStatus, SessionAccessType
from core.labs.models.activity.computing_activity import REPORTABLE_ACTIVITY_STATUSES


class AgentIdentitySerializer(serializers.ModelSerializer):
    equipment = serializers.SerializerMethodField()  # REL-3, REL-4
    state = choice_field(AgentIdentity._meta.get_field("state").choices)
    key_algorithm = choice_field(AgentIdentity._meta.get_field("key_algorithm").choices, allow_null=True)
    key_storage = choice_field(AgentIdentity._meta.get_field("key_storage").choices, allow_null=True)
    health = serializers.SerializerMethodField(
        help_text=(
            "Liveness of an active agent from last_seen_at: online, delayed or offline (also offline before "
            "the first heartbeat). Null while pending and once revoked or decommissioned; read state then."
        )
    )
    created_at = serializers.DateTimeField(source="created", read_only=True)
    updated_at = serializers.DateTimeField(source="modified", read_only=True)

    class Meta:
        model = AgentIdentity
        fields = [
            "id",
            "agent_uid",
            "equipment",
            "state",
            "health",
            "key_algorithm",
            "key_storage",
            "fingerprint",
            "agent_version",
            "last_seen_at",
            "enrolled_at",
            "created_at",
            "updated_at",
        ]
        read_only_fields = fields

    @extend_schema_field(NamedReferenceSerializer(allow_null=True))
    def get_equipment(self, obj) -> dict | None:
        return relation_object(obj.equipment)

    @extend_schema_field(ChoiceSerializer(allow_null=True))
    def get_health(self, obj) -> dict | None:
        return to_choice(agent_health(obj), AgentHealth.choices)


class AgentDetailResponseSerializer(serializers.Serializer):
    data = AgentIdentitySerializer()


class AgentCommandVerifyKeySerializer(serializers.Serializer):
    key_id = serializers.CharField()
    public_key = serializers.CharField(help_text="base64url DER SubjectPublicKeyInfo, Ed25519.")


class AgentEnrollmentDataSerializer(AgentIdentitySerializer):
    command_verify_keys = AgentCommandVerifyKeySerializer(
        many=True,
        read_only=True,
        help_text="Keys that sign this backend's commands; pin them. Empty when remote commands are not configured.",
    )

    class Meta(AgentIdentitySerializer.Meta):
        fields = [*AgentIdentitySerializer.Meta.fields, "command_verify_keys"]


class AgentEnrollmentResponseSerializer(serializers.Serializer):
    data = AgentEnrollmentDataSerializer()


class PaginationMetaSerializer(serializers.Serializer):
    count = serializers.IntegerField()
    page = serializers.IntegerField()
    page_size = serializers.IntegerField()
    next = serializers.URLField(allow_null=True)
    previous = serializers.URLField(allow_null=True)


class AgentListMetaSerializer(serializers.Serializer):
    pagination = PaginationMetaSerializer()


class AgentListResponseSerializer(serializers.Serializer):
    data = serializers.ListField(child=AgentIdentitySerializer())
    meta = AgentListMetaSerializer()


class AgentListQuerySerializer(serializers.Serializer):
    """Optional narrowing of ``GET /api/agents``; values are comma-separated lists."""

    equipment = serializers.CharField(required=False)
    equipment_uid = serializers.UUIDField(required=False)
    state = serializers.CharField(required=False)

    def validate_equipment(self, value: str) -> list[int]:
        parts = [part.strip() for part in value.split(",") if part.strip()]
        if not parts or len(parts) > 100 or not all(part.isdigit() and int(part) > 0 for part in parts):
            raise serializers.ValidationError("Provide 1 to 100 comma-separated positive equipment IDs.")
        return [int(part) for part in parts]

    def validate_state(self, value: str) -> list[str]:
        parts = [part.strip() for part in value.split(",") if part.strip()]
        if not parts or any(part not in AgentIdentity.State.values for part in parts):
            raise serializers.ValidationError(
                f"Provide comma-separated states from: {', '.join(AgentIdentity.State.values)}."
            )
        return parts


class EnrollmentGrantSerializer(serializers.Serializer):
    """Metadata of one enrollment grant; the clear grant is shown only once, when issued."""

    id = serializers.IntegerField()
    status = serializers.SerializerMethodField()
    expires_at = serializers.DateTimeField()
    used_at = serializers.DateTimeField(allow_null=True)
    revoked_at = serializers.DateTimeField(allow_null=True)
    created_at = serializers.DateTimeField(source="created")
    created_by = UserReferenceSerializer(source="creator", allow_null=True)

    @extend_schema_field(ChoiceSerializer())
    def get_status(self, obj) -> dict | None:
        return to_choice(grant_status(obj), GrantStatus.choices)


class EnrollmentGrantListResponseSerializer(serializers.Serializer):
    data = serializers.ListField(child=EnrollmentGrantSerializer())
    meta = AgentListMetaSerializer()


class EnrollmentGrantResponseSerializer(serializers.Serializer):
    data = EnrollmentGrantSerializer()


class CreateAgentGrantRequestSerializer(serializers.Serializer):
    equipment_uid = serializers.UUIDField(required=True)
    ttl_minutes = serializers.IntegerField(required=False, default=15, min_value=1, max_value=60)


class EnrollmentGrantIssuedSerializer(serializers.Serializer):
    agent_uid = serializers.UUIDField()
    equipment_uid = serializers.UUIDField()
    grant = serializers.CharField()
    expires_at = serializers.DateTimeField()


class EnrollmentGrantIssuedResponseSerializer(serializers.Serializer):
    data = EnrollmentGrantIssuedSerializer()


class CreateGrantForAgentRequestSerializer(serializers.Serializer):
    ttl_minutes = serializers.IntegerField(required=False, default=15, min_value=1, max_value=60)


class EnrollAgentRequestSerializer(serializers.Serializer):
    grant = serializers.CharField(required=True)
    public_key = serializers.CharField(required=True)
    key_storage = serializers.ChoiceField(choices=AgentIdentity.KeyStorage.choices, required=True)
    fingerprint = serializers.CharField(max_length=128, required=False, default="", allow_blank=True)
    agent_version = serializers.CharField(max_length=64, required=True)
    proof = serializers.CharField(required=True)


class AgentHeartbeatRequestSerializer(serializers.Serializer):
    agent_version = serializers.CharField(
        max_length=64,
        required=False,
        allow_blank=True,
        help_text="Current running agent version; updates AgentIdentity.agent_version when non-empty.",
    )


class AgentHeartbeatResponseDataSerializer(serializers.Serializer):
    status = serializers.CharField()
    last_seen_at = serializers.DateTimeField()
    pending_commands = serializers.IntegerField(
        min_value=0,
        help_text="Signed commands waiting for this agent; when above 0, claim them at the commands_claim endpoint.",
    )


class AgentHeartbeatResponseSerializer(serializers.Serializer):
    data = AgentHeartbeatResponseDataSerializer()


class AgentActivityReportSerializer(serializers.Serializer):
    """Live activity the agent observes on its own computer. Timestamps and counters are server-managed."""

    status = serializers.ChoiceField(
        choices=REPORTABLE_ACTIVITY_STATUSES,
        required=False,
        help_text=(
            "What the computer observes: offline, free, active or inactive. Maintenance is a Downtime window, "
            "not an agent report; maintaining is refused and is shown from the Downtime of the computer or its bench."
        ),
    )
    remote_user = serializers.CharField(max_length=255, required=False, allow_blank=True)
    remote_user_display_name = serializers.CharField(max_length=255, required=False, allow_blank=True)
    remote_computer = serializers.CharField(max_length=255, required=False, allow_blank=True)
    remote_ip = serializers.IPAddressField(required=False, allow_null=True)
    booking_code = serializers.CharField(max_length=255, required=False, allow_blank=True)


class AgentActivityDataSerializer(serializers.Serializer):
    status = choice_field(ComputingActivityStatus.choices)
    remote_user = serializers.CharField(allow_blank=True)
    remote_user_display_name = serializers.CharField(allow_blank=True)
    remote_computer = serializers.CharField(allow_blank=True)
    remote_ip = serializers.IPAddressField(allow_null=True)
    booking_code = serializers.CharField(allow_blank=True)
    offline_at = serializers.DateTimeField(allow_null=True)
    inactive_at = serializers.DateTimeField(allow_null=True)
    last_agent_report_at = serializers.DateTimeField(allow_null=True)


class AgentActivityResponseSerializer(serializers.Serializer):
    data = AgentActivityDataSerializer()  # type: ignore[assignment]


class AgentInfoResponseDataSerializer(serializers.Serializer):
    backend_key = serializers.CharField(help_text="Logical name of this workspace backend (routing-sync backend_id).")
    server_time = serializers.CharField()
    capabilities = serializers.ListField(child=serializers.CharField())
    endpoints = serializers.DictField(
        child=serializers.CharField(),
        help_text="Paths of the agent routes this backend serves, keyed by capability.",
    )


class AgentInfoResponseSerializer(serializers.Serializer):
    data = AgentInfoResponseDataSerializer()


class AgentSessionLogReportSerializer(serializers.Serializer):
    """One completed remote session, pushed once after logout. The computer is the signing agent's."""

    event_key = serializers.UUIDField(
        source="event_id", help_text="Agent-generated id of this session; repeat it on retry."
    )
    login_at = serializers.DateTimeField(source="login_time")
    logout_at = serializers.DateTimeField(source="logout_time")
    active_duration_seconds = serializers.FloatField(min_value=0)
    remote_user = serializers.CharField(max_length=255)
    remote_ip = serializers.IPAddressField(required=False, allow_null=True)
    remote_host = serializers.CharField(max_length=255, required=False, allow_blank=True, allow_null=True)
    booking_code = serializers.CharField(
        max_length=64,
        required=False,
        allow_blank=True,
        allow_null=True,
        help_text="Empty for a temp login (no booking).",
    )
    agent_version = serializers.CharField(max_length=64, required=False, allow_blank=True)

    def validate_active_duration_seconds(self, value: float) -> float:
        if not math.isfinite(value):
            raise serializers.ValidationError("Enter a finite number of seconds.")
        return value


class AgentSessionLogDataSerializer(serializers.Serializer):
    id = serializers.IntegerField()
    event_key = serializers.UUIDField(source="event_id")
    login_at = serializers.DateTimeField(source="login_time")
    logout_at = serializers.DateTimeField(source="logout_time")
    booking_code = serializers.CharField(allow_null=True)
    # access_type: booked (a verified booking for this computer's bench), ad_hoc (no booking code),
    # unverified_booking (a code that did not verify); null only for sessions stored before access types.
    access_type = choice_field(SessionAccessType.choices, allow_null=True)


class AgentSessionLogResponseSerializer(serializers.Serializer):
    data = AgentSessionLogDataSerializer()


class AgentBookingValidationRequestSerializer(serializers.Serializer):
    booking_code = serializers.CharField(max_length=64)


class AgentBookingRefusalSerializer(serializers.Serializer):
    code = serializers.ChoiceField(
        choices=AGENT_LOGIN_REFUSAL_REASONS,
        help_text=(
            "Why the code cannot be used now. not_found, computer_not_placed and wrong_computer say "
            "nothing about the booking; the others describe a booking on this computer's bench."
        ),
    )
    message = serializers.CharField(help_text="Readable English text the agent may show the user.")
    starts_at = serializers.DateTimeField(
        required=False, help_text="Booking start; present only for a booking on this computer's bench."
    )
    ends_at = serializers.DateTimeField(
        required=False, help_text="Booking end; present only for a booking on this computer's bench."
    )


class AgentBookingValidationDataSerializer(serializers.Serializer):
    is_eligible = serializers.BooleanField()
    refusal = AgentBookingRefusalSerializer(required=False, help_text="Present only when not eligible.")
    booking_code = serializers.CharField(required=False, help_text="Present only when eligible.")
    starts_at = serializers.DateTimeField(required=False, help_text="Present only when eligible.")
    ends_at = serializers.DateTimeField(required=False, help_text="Present only when eligible.")
    booked_for = serializers.CharField(
        required=False,
        allow_null=True,
        help_text="Username the booking is for; present only when eligible.",
    )


class AgentBookingValidationResponseSerializer(serializers.Serializer):
    data = AgentBookingValidationDataSerializer()


class AgentBookingCheckInDataSerializer(serializers.Serializer):
    is_checked_in = serializers.BooleanField(help_text="True when the booking is now in progress for this login.")
    refusal = AgentBookingRefusalSerializer(required=False, help_text="Present only when not checked in.")
    booking_code = serializers.CharField(required=False, help_text="Present only when checked in.")
    starts_at = serializers.DateTimeField(required=False, help_text="Present only when checked in.")
    ends_at = serializers.DateTimeField(required=False, help_text="Present only when checked in.")
    booked_for = serializers.CharField(
        required=False,
        allow_null=True,
        help_text="Username the booking is for; present only when checked in.",
    )


class AgentBookingCheckInResponseSerializer(serializers.Serializer):
    data = AgentBookingCheckInDataSerializer()


class AgentBookingCompleteDataSerializer(serializers.Serializer):
    is_completed = serializers.BooleanField(help_text="True when the booking is now completed.")
    booking_code = serializers.CharField(required=False, help_text="Present only when completed.")
    starts_at = serializers.DateTimeField(required=False, help_text="Present only when completed.")
    ends_at = serializers.DateTimeField(
        required=False, help_text="The booked end time, unchanged; present only when completed."
    )


class AgentBookingCompleteResponseSerializer(serializers.Serializer):
    data = AgentBookingCompleteDataSerializer()


class AgentBookingExtendRequestSerializer(serializers.Serializer):
    booking_code = serializers.CharField(max_length=64)
    ends_at = serializers.DateTimeField(help_text="The new end time. Seconds are dropped.")


class AgentBookingExtendDataSerializer(serializers.Serializer):
    is_extended = serializers.BooleanField(help_text="True when the booking now ends at ends_at.")
    booking_code = serializers.CharField(required=False, help_text="Present only when extended.")
    starts_at = serializers.DateTimeField(required=False, help_text="Present only when extended.")
    ends_at = serializers.DateTimeField(required=False, help_text="The new end; present only when extended.")


class AgentBookingExtendResponseSerializer(serializers.Serializer):
    data = AgentBookingExtendDataSerializer()




EXTENSION_REFUSAL_CODES = (
    "already_ended",
    "not_later",
    "too_short",
    "needs_approval",
    "bench_not_in_service",
    "bench_not_free",
    "bench_unavailable",
)


@extend_schema_field(
    {
        # DOC-4: a refusal names why and the bound; a validation failure names only the field and message.
        "anyOf": [
            {
                "type": "object",
                "required": ["field", "code", "message", "limit_at"],
                "properties": {
                    "field": {"type": "string"},
                    "code": {"type": "string", "enum": list(EXTENSION_REFUSAL_CODES)},
                    "message": {"type": "string"},
                    "limit_at": {"type": "string", "format": "date-time", "nullable": True},
                },
            },
            {
                "type": "object",
                "required": ["message"],
                "properties": {"field": {"type": "string"}, "message": {"type": "string"}},
            },
        ]
    }
)
class _ExtendErrorDetailField(serializers.DictField):
    """One ``details`` item of an extension refusal or of a validation failure."""


class AgentBookingExtendErrorBodySerializer(serializers.Serializer):
    code = serializers.CharField()
    message = serializers.CharField()
    details = serializers.ListField(child=_ExtendErrorDetailField())
    request_id = serializers.CharField()


class AgentBookingExtendErrorSerializer(serializers.Serializer):
    error = AgentBookingExtendErrorBodySerializer()


class AgentUserAccessRequestSerializer(serializers.Serializer):
    username = serializers.CharField(max_length=150, help_text="Username of the person signing in on this computer.")


class AgentUserAccessDataSerializer(serializers.Serializer):
    username = serializers.CharField(help_text="The account's username as stored, or the requested one if unknown.")
    is_known = serializers.BooleanField(help_text="False when no account has this username.")
    is_active = serializers.BooleanField(help_text="False for an unknown or deactivated account.")
    is_lab_operator = serializers.BooleanField(
        help_text="True when the person holds lab operations authority (lab coordinator or administrator)."
    )


class AgentUserAccessResponseSerializer(serializers.Serializer):
    data = AgentUserAccessDataSerializer()


# ------------------------------------------------------------------ computing state snapshot


class _FiniteFloatField(serializers.FloatField):
    def to_internal_value(self, data):
        value = super().to_internal_value(data)
        if not math.isfinite(value):
            raise serializers.ValidationError("Enter a finite number.")
        return value


class _StrictAgentObjectSerializer(serializers.Serializer):
    """Reject unknown keys on nested agent state/quota objects."""

    def to_internal_value(self, data):
        if isinstance(data, dict):
            unknown = set(data) - set(self.fields)
            if unknown:
                raise serializers.ValidationError({key: "Unknown or read-only field." for key in sorted(unknown)})
        return super().to_internal_value(data)


class AgentDiskUsageItemSerializer(_StrictAgentObjectSerializer):
    name = serializers.CharField(max_length=128)
    mountpoint = serializers.CharField(max_length=255, required=False, allow_blank=True, allow_null=True)
    capacity_gb = _FiniteFloatField(min_value=0)
    used_gb = _FiniteFloatField(min_value=0)
    free_gb = _FiniteFloatField(min_value=0)
    percent = _FiniteFloatField(min_value=0, max_value=100)


class AgentGpuInfoSerializer(_StrictAgentObjectSerializer):
    name = serializers.CharField(max_length=255, required=False, allow_blank=True, allow_null=True)
    driver_version = serializers.CharField(max_length=128, required=False, allow_blank=True, allow_null=True)
    video_processor = serializers.CharField(max_length=255, required=False, allow_blank=True, allow_null=True)
    memory_mb = serializers.IntegerField(min_value=0, required=False, allow_null=True)


class AgentMemoryInfoSerializer(_StrictAgentObjectSerializer):
    capacity_gb = _FiniteFloatField(min_value=0)
    available_gb = _FiniteFloatField(min_value=0)
    used_gb = _FiniteFloatField(min_value=0)
    percent = _FiniteFloatField(min_value=0, max_value=100)


class AgentNetworkInfoSerializer(_StrictAgentObjectSerializer):
    hostname = serializers.CharField(max_length=255, required=False, allow_blank=True, allow_null=True)
    ip_address = serializers.IPAddressField(required=False, allow_null=True)
    mac_address = serializers.CharField(max_length=64, required=False, allow_blank=True, allow_null=True)


class AgentBatteryInfoSerializer(_StrictAgentObjectSerializer):
    percent = _FiniteFloatField(min_value=0, max_value=100)
    plugged_in = serializers.BooleanField(required=False, allow_null=True)
    secs_left = serializers.IntegerField(required=False, allow_null=True)


class AgentSystemInfoSerializer(_StrictAgentObjectSerializer):
    """Typed allowlist of hardware and OS facts reported by the agent into ``ComputingProfile.system_info``."""

    os_name = serializers.CharField(max_length=255, required=False, allow_blank=True, allow_null=True)
    os_version = serializers.CharField(max_length=128, required=False, allow_blank=True, allow_null=True)
    os_build = serializers.CharField(max_length=128, required=False, allow_blank=True, allow_null=True)
    os_manufacturer = serializers.CharField(max_length=255, required=False, allow_blank=True, allow_null=True)
    architecture = serializers.CharField(max_length=64, required=False, allow_blank=True, allow_null=True)
    hostname = serializers.CharField(max_length=255, required=False, allow_blank=True, allow_null=True)
    ip_address = serializers.IPAddressField(required=False, allow_null=True)
    mac_address = serializers.CharField(max_length=64, required=False, allow_blank=True, allow_null=True)
    boot_time = serializers.CharField(max_length=64, required=False, allow_blank=True, allow_null=True)
    system_name = serializers.CharField(max_length=255, required=False, allow_blank=True, allow_null=True)
    system_manufacturer = serializers.CharField(max_length=255, required=False, allow_blank=True, allow_null=True)
    system_model = serializers.CharField(max_length=255, required=False, allow_blank=True, allow_null=True)
    system_type = serializers.CharField(max_length=128, required=False, allow_blank=True, allow_null=True)
    system_sku = serializers.CharField(max_length=128, required=False, allow_blank=True, allow_null=True)
    processor_name = serializers.CharField(max_length=255, required=False, allow_blank=True, allow_null=True)
    processor_speed_mhz = serializers.IntegerField(min_value=0, required=False, allow_null=True)
    processor_cores = serializers.IntegerField(min_value=0, required=False, allow_null=True)
    processor_logical = serializers.IntegerField(min_value=0, required=False, allow_null=True)
    bios_version = serializers.CharField(max_length=128, required=False, allow_blank=True, allow_null=True)
    bios_release_date = serializers.CharField(max_length=64, required=False, allow_blank=True, allow_null=True)
    baseboard_manufacturer = serializers.CharField(max_length=255, required=False, allow_blank=True, allow_null=True)
    baseboard_product = serializers.CharField(max_length=255, required=False, allow_blank=True, allow_null=True)
    baseboard_version = serializers.CharField(max_length=128, required=False, allow_blank=True, allow_null=True)
    platform_role = serializers.CharField(max_length=64, required=False, allow_blank=True, allow_null=True)
    secure_boot_state = serializers.BooleanField(required=False, allow_null=True)
    memory = AgentMemoryInfoSerializer(required=False, allow_null=True)
    gpus = serializers.ListField(child=AgentGpuInfoSerializer(), max_length=16, required=False)
    network = AgentNetworkInfoSerializer(required=False, allow_null=True)
    battery = AgentBatteryInfoSerializer(required=False, allow_null=True)
    agent_version = serializers.CharField(max_length=64, required=False, allow_blank=True, allow_null=True)
    last_updated = serializers.CharField(max_length=64, required=False, allow_blank=True, allow_null=True)


class AgentComputingProfileReportSerializer(serializers.Serializer):
    """Bounded computing profile snapshot reported by the agent (``PATCH /agent/equipment/computing-profile``).

    Operational ``hostname``, ``rdp_file`` and ``technical_user`` stay manually managed and are refused here.
    """

    ip_address = serializers.IPAddressField(required=False, allow_null=True)
    os_name = serializers.CharField(max_length=255, required=False, allow_blank=True)
    disk_usage = serializers.ListField(child=AgentDiskUsageItemSerializer(), max_length=64, required=False)
    system_info = AgentSystemInfoSerializer(required=False)


class AgentComputingProfileDataSerializer(serializers.Serializer):
    ip_address = serializers.IPAddressField(allow_null=True)
    os_name = serializers.CharField(allow_blank=True)
    disk_usage = serializers.JSONField()
    system_info = serializers.JSONField()
    updated_at = serializers.DateTimeField(source="modified")


class AgentComputingProfileResponseSerializer(serializers.Serializer):
    def get_fields(self):
        fields = super().get_fields()
        fields["data"] = AgentComputingProfileDataSerializer()
        return fields


# ------------------------------------------------------------------ storage quotas


class AgentStorageQuotaItemSerializer(_StrictAgentObjectSerializer):
    account_identifier = serializers.CharField(max_length=255)
    account_display_name = serializers.CharField(max_length=255, required=False, allow_blank=True, default="")
    used_gibibytes = serializers.DecimalField(max_digits=14, decimal_places=3, min_value=0)
    quota_gibibytes = serializers.DecimalField(max_digits=14, decimal_places=3, min_value=0)
    source_account_identifier = serializers.CharField(max_length=255, required=False, allow_blank=True, default="")


class AgentStorageQuotaReportSerializer(serializers.Serializer):
    """Batch of per-user shared-drive storage measurements captured at ``measured_at``."""

    measured_at = serializers.DateTimeField()
    measurements = serializers.ListField(
        child=AgentStorageQuotaItemSerializer(),
        max_length=500,
        allow_empty=True,
    )

    def validate_measurements(self, value):
        seen: set[str] = set()
        for item in value:
            key = item["account_identifier"].strip().lower()
            if not key:
                raise serializers.ValidationError("Account identifier must not be blank.")
            if key in seen:
                raise serializers.ValidationError("Duplicate account_identifier in measurements.")
            seen.add(key)
            item["account_identifier"] = key
        return value


class AgentStorageQuotaDataSerializer(serializers.Serializer):
    recorded = serializers.IntegerField(min_value=0)
    duplicates = serializers.IntegerField(min_value=0)
    measured_at = serializers.DateTimeField()


class AgentStorageQuotaResponseSerializer(serializers.Serializer):
    def get_fields(self):
        fields = super().get_fields()
        fields["data"] = AgentStorageQuotaDataSerializer()
        return fields
