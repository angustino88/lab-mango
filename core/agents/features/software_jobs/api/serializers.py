"""Payload shapes of software batches and their jobs."""

from rest_framework import serializers

from core.agents.features.commands.public import MAX_REASON
from core.agents.models import AgentCommandStatus, SoftwareJobAction
from core.common.api.filtering import CSVField, PositiveIDField
from core.common.api.pagination import PageNumberQuerySerializer
from core.common.api.search import SearchQueryMixin
from core.common.api.summary_serializers import (
    RelationSerializer,
    UserReferenceSerializer,
    choice_field,
    embedded_resource,
)

from ..contracts import MAX_CHANGES, MAX_COMPUTERS, MAX_JOBS
from ..queries import DeploymentOrigin, DeploymentState, SoftwareJobState, SoftwareJobWaitReason


class SoftwareChangeSerializer(serializers.Serializer):
    action = serializers.ChoiceField(choices=SoftwareJobAction.choices)
    package_name = serializers.CharField(max_length=100)
    version = serializers.CharField(
        max_length=64,
        required=False,
        help_text="install_software: the version the computers should have. Refused for remove_software.",
    )

    class Meta:
        ref_name = "SoftwareChange"


class SoftwareBatchCreateSerializer(serializers.Serializer):
    agent_ids = serializers.ListField(
        child=serializers.IntegerField(min_value=1),
        min_length=1,
        max_length=MAX_COMPUTERS,
        help_text="Agents of the computers.",
    )
    changes = serializers.ListField(
        child=SoftwareChangeSerializer(),
        min_length=1,
        max_length=MAX_CHANGES,
        help_text=(
            f"Done on every computer, one after the other in this order. At most {MAX_JOBS} jobs (computers times "
            "packages)."
        ),
    )
    is_booking_override = serializers.BooleanField(
        source="override_active_session",
        default=False,
        help_text=(
            "Also change computers with a booking that is in progress when this is requested. Needs a reason. "
            "Other computers in use are changed after their booking."
        ),
    )
    reason = serializers.CharField(max_length=MAX_REASON, allow_blank=True, default="")

    class Meta:
        ref_name = "SoftwareBatchCreate"


class SoftwareBatchQuerySerializer(SearchQueryMixin, PageNumberQuerySerializer):
    search_target = "search"

    states = CSVField(
        serializers.ChoiceField(choices=DeploymentState.choices),
        max_items=len(DeploymentState),
        required=False,
        help_text="Comma-separated: `running`, `waiting`, `failed`, `cancelled`, `succeeded`.",
    )
    origin = serializers.ChoiceField(choices=DeploymentOrigin.choices, required=False, help_text="Who asked for it.")


class DeploymentCountsSerializer(serializers.Serializer):
    running = serializers.IntegerField(read_only=True)
    waiting = serializers.IntegerField(read_only=True)
    failed = serializers.IntegerField(read_only=True)
    cancelled = serializers.IntegerField(read_only=True)
    succeeded = serializers.IntegerField(read_only=True)

    class Meta:
        ref_name = "DeploymentCounts"


@embedded_resource
class BatchChangeSerializer(serializers.Serializer):
    action = choice_field(SoftwareJobAction.choices)
    package_name = serializers.CharField(read_only=True)
    title = serializers.CharField(read_only=True)
    version = serializers.CharField(read_only=True, help_text="Empty for a removal.")

    class Meta:
        ref_name = "BatchChange"


class SoftwareBatchSerializer(serializers.Serializer):
    id = serializers.UUIDField(read_only=True)
    is_booking_override = serializers.BooleanField(source="override_active_session", read_only=True)
    reason = serializers.CharField(read_only=True)
    created_by = UserReferenceSerializer(read_only=True)
    created_at = serializers.DateTimeField(read_only=True)
    rule_id = serializers.UUIDField(read_only=True, allow_null=True, help_text="The rule that asked for it.")
    state = choice_field(DeploymentState.choices)
    changes = BatchChangeSerializer(many=True, read_only=True)
    computer_count = serializers.IntegerField(read_only=True)
    computer_counts = DeploymentCountsSerializer(read_only=True, help_text="Computers in each state.")
    equipment = RelationSerializer(
        read_only=True, allow_null=True, help_text="The computer, when it is for one computer only."
    )
    can_retry = serializers.BooleanField(
        read_only=True, help_text="Whether something failed that nobody has asked for again."
    )

    class Meta:
        ref_name = "SoftwareBatch"


class SoftwareJobQuerySerializer(PageNumberQuerySerializer):
    state = serializers.ChoiceField(choices=SoftwareJobState.choices, required=False)
    batch_id = serializers.UUIDField(required=False)
    agent_id = PositiveIDField(required=False)


@embedded_resource
class SoftwareJobCommandSerializer(serializers.Serializer):
    """The agent command a started job became. Its detail has the installer's output."""

    id = serializers.UUIDField(read_only=True)
    status = choice_field(AgentCommandStatus.choices)
    expires_at = serializers.DateTimeField(read_only=True)
    acked_at = serializers.DateTimeField(read_only=True, allow_null=True)
    completed_at = serializers.DateTimeField(read_only=True, allow_null=True)
    result_code = serializers.CharField(read_only=True)
    result_detail = serializers.CharField(read_only=True)

    class Meta:
        ref_name = "SoftwareJobCommand"


class BatchComputerQuerySerializer(PageNumberQuerySerializer):
    state = serializers.ChoiceField(choices=DeploymentState.choices, required=False)


class SoftwareJobSerializer(serializers.Serializer):
    id = serializers.UUIDField(read_only=True)
    batch_id = serializers.UUIDField(read_only=True)
    agent_id = serializers.IntegerField(read_only=True)
    equipment = RelationSerializer(source="agent.equipment", read_only=True)
    action = choice_field(SoftwareJobAction.choices)
    package_name = serializers.CharField(read_only=True)
    version = serializers.CharField(read_only=True, help_text="Empty for a removal.")
    state = choice_field(SoftwareJobState.choices)
    waits_for = choice_field(SoftwareJobWaitReason.choices, allow_null=True)
    can_cancel = serializers.SerializerMethodField(help_text="Whether the computer has not begun this job.")
    result_code = serializers.CharField(read_only=True, help_text="Why the job never started.")
    result_detail = serializers.CharField(read_only=True)
    has_result = serializers.BooleanField(
        source="is_result_stored", read_only=True, help_text="Whether the command's detail carries a `result`."
    )
    created_by = UserReferenceSerializer(source="batch.created_by", read_only=True)
    cancelled_by = UserReferenceSerializer(read_only=True, allow_null=True)
    created_at = serializers.DateTimeField(read_only=True)
    completed_at = serializers.DateTimeField(
        read_only=True, allow_null=True, help_text="When a job that never started was given up."
    )
    command = SoftwareJobCommandSerializer(read_only=True, allow_null=True)

    def get_can_cancel(self, job) -> bool:
        if job.command is None or job.state == SoftwareJobState.WAITING:
            return job.state == SoftwareJobState.WAITING
        return job.command.status in (AgentCommandStatus.QUEUED, AgentCommandStatus.DISPATCHED)

    class Meta:
        ref_name = "SoftwareJob"


@embedded_resource
class BatchComputerJobSerializer(SoftwareJobSerializer):
    class Meta:
        ref_name = "BatchComputerJob"


class BatchComputerSerializer(serializers.Serializer):
    agent_id = serializers.IntegerField(source="agent.pk", read_only=True)
    equipment = RelationSerializer(source="agent.equipment", read_only=True)
    state = choice_field(DeploymentState.choices)
    waits_for = choice_field(SoftwareJobWaitReason.choices, allow_null=True)
    booking_ends_at = serializers.DateTimeField(
        read_only=True, allow_null=True, help_text="End of the booking in progress on this computer, if there is one."
    )
    completed_at = serializers.DateTimeField(
        read_only=True, allow_null=True, help_text="When its last job ended; null while one is open."
    )
    jobs = BatchComputerJobSerializer(many=True, read_only=True, help_text="In running order.")

    class Meta:
        ref_name = "BatchComputer"
