"""Payload shapes for agent commands: operator requests and responses, agent envelopes and reports."""

from rest_framework import serializers

from core.agents.models import AgentCommandAction, AgentCommandStatus
from core.common.api.filtering import CSVField, PositiveIDField
from core.common.api.pagination import PageNumberQuerySerializer
from core.common.api.summary_serializers import RelationSerializer, UserReferenceSerializer, choice_field

from ..application import REPORTABLE_STATUSES
from ..contracts import (
    DEFAULT_COMMAND_TIMEOUT_SECONDS,
    DEFAULT_DELAY_SECONDS,
    DEFAULT_LOG_LINES,
    DEFAULT_SHELL,
    DEFAULT_TTL_SECONDS,
    MAX_COMMAND_LINE,
    MAX_COMMAND_TIMEOUT_SECONDS,
    MAX_DELAY_SECONDS,
    MAX_LOG_LINES,
    MAX_NOTIFY_MESSAGE,
    MAX_REASON,
    MAX_RESULT_DETAIL,
    MAX_TTL_SECONDS,
    MIN_COMMAND_TIMEOUT_SECONDS,
    MIN_DELAY_SECONDS,
    MIN_LOG_LINES,
    MIN_TTL_SECONDS,
    SHELLS,
)


class AgentCommandParamsSerializer(serializers.Serializer):
    """Parameters of the typed actions. Each action takes only its own; any other is refused with 400."""

    delay_seconds = serializers.IntegerField(
        min_value=MIN_DELAY_SECONDS,
        max_value=MAX_DELAY_SECONDS,
        required=False,
        help_text=(
            f"restart, shutdown, logoff: seconds between the Windows warning and the action "
            f"(default {DEFAULT_DELAY_SECONDS})."
        ),
    )
    notify_message = serializers.CharField(
        max_length=MAX_NOTIFY_MESSAGE,
        allow_blank=True,
        required=False,
        help_text="restart, shutdown, logoff: shown to the signed-in user in the warning.",
    )
    lines = serializers.IntegerField(
        min_value=MIN_LOG_LINES,
        max_value=MAX_LOG_LINES,
        required=False,
        help_text=f"collect_logs: how many of the last lines of the agent log (default {DEFAULT_LOG_LINES}).",
    )
    shell = serializers.ChoiceField(
        choices=SHELLS,
        required=False,
        help_text=f"run_command: cmd.exe or Windows PowerShell (default {DEFAULT_SHELL}).",
    )
    command_line = serializers.CharField(
        max_length=MAX_COMMAND_LINE,
        trim_whitespace=False,
        required=False,
        help_text="run_command: the command line, run once as the agent service (SYSTEM). Required for run_command.",
    )
    timeout_seconds = serializers.IntegerField(
        min_value=MIN_COMMAND_TIMEOUT_SECONDS,
        max_value=MAX_COMMAND_TIMEOUT_SECONDS,
        required=False,
        help_text=(
            f"run_command: the agent stops the command and everything it started after this many seconds "
            f"(default {DEFAULT_COMMAND_TIMEOUT_SECONDS})."
        ),
    )

    package_name = serializers.CharField(
        max_length=100,
        required=False,
        help_text="install_software, remove_software: the package's name in the repository. Required for both.",
    )
    version = serializers.CharField(
        max_length=64,
        required=False,
        help_text=(
            "install_software: the version the computer should have. Installs, upgrades or downgrades to it. Required "
            "for install_software."
        ),
    )

    class Meta:
        ref_name = "AgentCommandParams"


class AgentCommandCreateSerializer(serializers.Serializer):
    action = serializers.ChoiceField(
        choices=AgentCommandAction.choices,
        help_text=(
            "restart, shutdown, logoff, lock, install_software and remove_software affect the signed-in user and are "
            "refused during an in-progress booking unless is_booking_override is sent with a reason. shutdown and run_command always need a "
            "reason. collect_logs, list_processes and run_command return a result. run_command runs any command "
            "line as the agent service (SYSTEM). install_software and remove_software use only packages of the "
            "configured repository and need a computer whose agent has reported that it is ready."
        ),
    )
    params = AgentCommandParamsSerializer(required=False)
    ttl_seconds = serializers.IntegerField(
        min_value=MIN_TTL_SECONDS,
        max_value=MAX_TTL_SECONDS,
        default=DEFAULT_TTL_SECONDS,
        help_text="How long the command waits for the agent; after that it expires and never runs.",
    )
    is_booking_override = serializers.BooleanField(
        source="override_active_session",
        default=False,
        help_text="Run even though a booking is in progress on this computer. Needs a reason.",
    )
    reason = serializers.CharField(max_length=MAX_REASON, allow_blank=True, default="")

    def validate(self, attrs):
        if attrs.get("override_active_session") and not attrs.get("reason", "").strip():
            raise serializers.ValidationError({"reason": "Required when is_booking_override is true."})
        return attrs


class AgentCommandSummarySerializer(serializers.Serializer):
    """A command in the list: everything but its ``result``, which only the detail returns."""

    id = serializers.UUIDField(read_only=True)
    action = choice_field(AgentCommandAction.choices)
    status = choice_field(AgentCommandStatus.choices)
    params = serializers.DictField(source="requested_params", read_only=True)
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
    has_result = serializers.SerializerMethodField(help_text="Whether the command's detail carries a `result`.")

    def get_has_result(self, command) -> bool:
        stored = getattr(command, "is_result_stored", None)  # annotated by the list, which does not read the result
        return command.result is not None if stored is None else stored

    class Meta:
        ref_name = "AgentCommandSummary"


class CommandQuerySerializer(PageNumberQuerySerializer):
    """Filters of the list over all agents."""

    action = CSVField(
        serializers.ChoiceField(choices=AgentCommandAction.choices),
        required=False,
        help_text="Comma-separated actions, for example install_software,remove_software.",
    )
    status = CSVField(
        serializers.ChoiceField(choices=AgentCommandStatus.choices),
        required=False,
        help_text="Comma-separated statuses.",
    )
    agent_id = PositiveIDField(required=False)


class CommandOverviewSerializer(AgentCommandSummarySerializer):
    """A command in the list over all agents, with its computer."""

    agent_id = serializers.IntegerField(read_only=True)
    equipment = RelationSerializer(source="agent.equipment", read_only=True)

    class Meta:
        ref_name = "AgentCommandOverview"


class PackageFileAddressSerializer(serializers.Serializer):
    name = serializers.CharField(read_only=True)
    version = serializers.CharField(read_only=True)
    url = serializers.CharField(
        read_only=True, help_text="Always below feed_url. Empty when the repository no longer lists the file there."
    )

    class Meta:
        ref_name = "PackageFileAddress"


class PackageAccessSerializer(serializers.Serializer):
    """What the agent needs to download the files of one installation. Holds a credential; never cached."""

    feed_url = serializers.CharField(read_only=True)
    authorization = serializers.CharField(
        read_only=True, help_text="Value of the Authorization header. Send it only to the host of feed_url."
    )
    files = PackageFileAddressSerializer(many=True, read_only=True)

    class Meta:
        ref_name = "PackageAccess"


class AgentCommandSerializer(AgentCommandSummarySerializer):
    result = serializers.DictField(
        read_only=True,
        allow_null=True,
        help_text=(
            "What a succeeded read action returned: collect_logs {lines, is_truncated}, list_processes "
            "{processes: [{pid, name, user, cpu_percent, memory_mb, started_at}], is_truncated}, run_command "
            "{exit_code, stdout, stderr, duration_ms, is_truncated, is_timed_out} (also on failed, when it timed "
            "out), install_software and remove_software {exit_code, output, duration_ms, is_reboot_required, "
            "is_truncated, is_timed_out} (also on failed). Null otherwise."
        ),
    )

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
        required=False,
        allow_null=True,
        help_text="When the computer last booted; required for reboot_pending, and for succeeded of a restart.",
    )
    result_code = serializers.CharField(max_length=64, allow_blank=True, default="")
    detail = serializers.CharField(max_length=MAX_RESULT_DETAIL, allow_blank=True, default="")
    result = serializers.DictField(
        required=False,
        allow_null=True,
        default=None,
        help_text=(
            "Required with succeeded for collect_logs, list_processes, run_command, install_software and "
            "remove_software; allowed with failed for the last three; refused otherwise."
        ),
    )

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
