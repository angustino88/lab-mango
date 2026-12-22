"""Serializers for templates, approvals, the repair workflow, the agent workspace and reports."""

from typing import Any

from drf_spectacular.utils import extend_schema_field
from rest_framework import serializers

from core.common.api.summary_serializers import (
    RelationSerializer,
    UserReferenceSerializer,
    choice_field,
    embedded_resource,
)
from core.service_desk.contracts import (
    RESOLUTION_CODE_CHOICES,
    TICKET_TYPE_CHOICES,
    ApprovalStatus,
    OutageStatus,
    RequestFieldType,
    ResourceType,
)
from core.service_desk.features.tickets.application.outages import OUTAGE_RESOURCE_TYPES
from core.service_desk.features.tickets.application.policies import can_decide_approval, can_view_internal_notes
from core.service_desk.features.tickets.application.viewer_scope import redact_resource_snapshot
from core.service_desk.features.tickets.application.workspace import MAX_BULK_OPERATIONS, BulkResult
from core.service_desk.models.approval import TicketApproval
from core.service_desk.models.checklist import TicketChecklistItem
from core.service_desk.models.outage import TicketResourceOutage
from core.service_desk.models.request_template import RequestTemplate
from core.service_desk.models.saved_view import TicketSavedView

OUTAGE_NOTE_FIELDS = ("reason", "repair_notes", "verification_notes")
#: Labs service kinds a verification can be recorded as (`ResourceServiceRecord.Kind`).
SERVICE_KIND_CHOICES = [
    ("calibration", "Calibration"),
    ("inspection", "Inspection"),
    ("maintenance", "Maintenance"),
    ("safety_test", "Safety test"),
]


class ResourceRelationSerializer(serializers.Serializer):
    """REL-13 polymorphic relation; ``id`` is the resource's own identifier."""

    id = serializers.CharField(read_only=True)
    name = serializers.CharField(read_only=True)
    type = serializers.ChoiceField(choices=ResourceType.choices(), read_only=True)


# --- embedded in the ticket detail -------------------------------------------


class FormAnswerSerializer(serializers.Serializer):
    """One question of the request template and its answer, as they were when the ticket was filed."""

    key = serializers.CharField(read_only=True)
    label = serializers.CharField(read_only=True)
    value = serializers.SerializerMethodField(help_text="Answer as display text; empty when not answered.")

    def get_value(self, row: dict[str, Any]) -> str:
        value = row.get("value")
        if isinstance(value, bool):
            return "Yes" if value else "No"
        return "" if value is None else str(value)


@embedded_resource
class TicketChecklistItemSerializer(serializers.ModelSerializer):
    is_done = serializers.SerializerMethodField()
    done_by = UserReferenceSerializer(read_only=True, allow_null=True)

    class Meta:
        model = TicketChecklistItem
        fields = ("id", "position", "text", "is_done", "done_at", "done_by")

    def get_is_done(self, obj: TicketChecklistItem) -> bool:
        return obj.done_at is not None


@embedded_resource
class TicketApprovalSerializer(serializers.ModelSerializer):
    status = choice_field(ApprovalStatus.choices())
    approvers = UserReferenceSerializer(many=True, read_only=True)
    decided_by = UserReferenceSerializer(read_only=True, allow_null=True)
    can_decide = serializers.SerializerMethodField(help_text="The caller may approve or reject this request now.")

    class Meta:
        model = TicketApproval
        fields = ("id", "status", "approvers", "requested_at", "decided_at", "decided_by", "comment", "can_decide")

    def get_can_decide(self, obj: TicketApproval) -> bool:
        request = self.context.get("request")
        return bool(
            request and obj.status == ApprovalStatus.PENDING.value and can_decide_approval(request.user, obj.ticket)
        )


@embedded_resource
class TicketOutageSerializer(serializers.ModelSerializer):
    resource = serializers.SerializerMethodField()
    status = choice_field(OutageStatus.choices())
    started_by = UserReferenceSerializer(read_only=True, allow_null=True)
    repaired_by = UserReferenceSerializer(read_only=True, allow_null=True)
    verified_by = UserReferenceSerializer(read_only=True, allow_null=True)
    is_open = serializers.SerializerMethodField(help_text="The resource is still out of service.")

    class Meta:
        model = TicketResourceOutage
        fields = (
            "id",
            "resource",
            "status",
            "is_open",
            "reason",
            "started_at",
            "started_by",
            "repaired_at",
            "repaired_by",
            "repair_notes",
            "verified_at",
            "verified_by",
            "verification_notes",
            "ended_at",
        )

    def to_representation(self, instance: TicketResourceOutage) -> dict[str, Any]:
        data = super().to_representation(instance)
        request = self.context.get("request")
        if not (request and can_view_internal_notes(request.user)):
            data.update(dict.fromkeys(OUTAGE_NOTE_FIELDS, ""))  # staff notes; the state and times stay visible
        return data

    def get_is_open(self, obj: TicketResourceOutage) -> bool:
        return obj.ended_at is None

    @extend_schema_field(ResourceRelationSerializer)
    def get_resource(self, obj: TicketResourceOutage) -> dict[str, Any]:
        names = self.context.get("resource_snapshots", {})
        request = self.context.get("request")
        snapshot = redact_resource_snapshot(
            request.user if request else None,
            obj.resource_type,
            obj.resource_id,
            names.get((obj.resource_type, obj.resource_id)),
        )
        name = snapshot.get("name") or f"{obj.resource_type} #{obj.resource_id}"
        return {"id": obj.resource_id, "name": name, "type": obj.resource_type}


# --- requests ----------------------------------------------------------------


class ApprovalDecisionRequestSerializer(serializers.Serializer):
    comment = serializers.CharField(required=False, allow_blank=True, default="", max_length=2000)


class ChecklistItemUpdateRequestSerializer(serializers.Serializer):
    is_done = serializers.BooleanField()


class StartOutageRequestSerializer(serializers.Serializer):
    resource_type = serializers.ChoiceField(
        choices=[choice for choice in ResourceType.choices() if choice[0] in OUTAGE_RESOURCE_TYPES]
    )
    resource_id = serializers.RegexField(
        r"^[1-9][0-9]{0,17}$", max_length=18, help_text="A resource linked to the ticket."
    )
    reason = serializers.CharField(max_length=1000)
    cancel_conflicting_bookings = serializers.BooleanField(
        required=False,
        default=False,
        help_text="Cancel bookings that overlap the outage. Without it they are refused with 409.",
    )


class RecordRepairRequestSerializer(serializers.Serializer):
    notes = serializers.CharField(max_length=1000)


class VerifyRepairRequestSerializer(serializers.Serializer):
    is_passed = serializers.BooleanField()
    notes = serializers.CharField(required=False, allow_blank=True, default="", max_length=1000)
    service_kind = serializers.ChoiceField(
        choices=SERVICE_KIND_CHOICES,
        required=False,
        default="inspection",
        help_text="Kind of the service record written when the check passed.",
    )
    next_due_at = serializers.DateTimeField(
        required=False,
        allow_null=True,
        help_text="Next service of this kind; the current due date is kept when omitted.",
    )
    certificate_no = serializers.CharField(required=False, allow_blank=True, default="", max_length=100)


class CancelOutageRequestSerializer(serializers.Serializer):
    reason = serializers.CharField(max_length=1000)


# --- request templates -------------------------------------------------------


@embedded_resource
class RequestQuestionSerializer(serializers.Serializer):
    key = serializers.CharField(read_only=True)
    label = serializers.CharField(read_only=True)
    type = choice_field(RequestFieldType.choices())
    is_required = serializers.BooleanField(read_only=True)
    help_text = serializers.SerializerMethodField()
    options = serializers.ListField(child=serializers.CharField(), read_only=True)

    def get_help_text(self, row: dict[str, Any]) -> str:
        return row.get("help_text", "")


class RequestTemplateSerializer(serializers.ModelSerializer):
    ticket_type = choice_field(TICKET_TYPE_CHOICES)
    category = RelationSerializer(read_only=True, allow_null=True)
    questions = RequestQuestionSerializer(source="fields", many=True, read_only=True)
    is_approval_required = serializers.BooleanField(read_only=True)

    class Meta:
        model = RequestTemplate
        fields = (
            "id",
            "name",
            "code",
            "description",
            "ticket_type",
            "category",
            "questions",
            "is_approval_required",
        )


# --- agent workspace ---------------------------------------------------------


class PresenceRequestSerializer(serializers.Serializer):
    is_replying = serializers.BooleanField(required=False, default=False)


class PresenceViewerSerializer(serializers.Serializer):
    user = UserReferenceSerializer(read_only=True)
    is_replying = serializers.BooleanField(read_only=True)
    seen_at = serializers.DateTimeField(read_only=True)


class TicketPresenceSerializer(serializers.Serializer):
    viewers = PresenceViewerSerializer(many=True, read_only=True, help_text="Other agents on the ticket right now.")


class SavedViewSerializer(serializers.ModelSerializer):
    class Meta:
        model = TicketSavedView
        fields = ("id", "name", "query", "created_at")


class SavedViewCreateRequestSerializer(serializers.Serializer):
    name = serializers.CharField(max_length=60)
    query = serializers.CharField(
        max_length=1000, allow_blank=True, help_text="Query string of the queue page, without the leading '?'."
    )


class BulkTicketDataSerializer(serializers.Serializer):
    """Fields of the chosen action. ``update``: priority, category, team. ``assign``: assignee. ``transition``: rest."""

    priority_id = serializers.IntegerField(required=False)
    category_id = serializers.IntegerField(required=False)
    team_id = serializers.IntegerField(required=False, allow_null=True)
    assignee_id = serializers.IntegerField(required=False, allow_null=True)
    to_status_id = serializers.IntegerField(required=False)
    reason = serializers.CharField(required=False, allow_blank=True, max_length=1000)
    resolution_summary = serializers.CharField(required=False, allow_blank=True, max_length=10000)
    resolution_code = serializers.ChoiceField(choices=RESOLUTION_CODE_CHOICES, required=False)


_BULK_FIELDS = {
    "update": ({"priority_id", "category_id", "team_id"}, None),
    "assign": ({"assignee_id"}, "assignee_id"),
    "transition": ({"to_status_id", "reason", "resolution_summary", "resolution_code"}, "to_status_id"),
}


class BulkTicketOperationSerializer(serializers.Serializer):
    action = serializers.ChoiceField(choices=[(name, name.capitalize()) for name in _BULK_FIELDS])
    id = serializers.IntegerField(min_value=1)
    data = BulkTicketDataSerializer()

    def validate(self, attrs: dict[str, Any]) -> dict[str, Any]:
        allowed, required = _BULK_FIELDS[attrs["action"]]
        sent = set(attrs["data"])
        errors = {
            field: serializers.ErrorDetail(f"Not used by '{attrs['action']}'.", code="unknown_field")
            for field in sorted(sent - allowed)
        }
        if required and required not in sent:
            errors[required] = serializers.ErrorDetail("This field is required.", code="required")
        if not sent and not required:
            raise serializers.ValidationError(
                {"data": serializers.ErrorDetail("Send at least one field to change.", code="required")}
            )
        if errors:
            raise serializers.ValidationError({"data": errors})
        return attrs


class BulkTicketRequestSerializer(serializers.Serializer):
    mode = serializers.ChoiceField(
        choices=[("atomic", "Atomic"), ("partial", "Partial")],
        required=False,
        default="atomic",
        help_text="atomic: all or nothing. partial: each operation on its own, with a result per operation.",
    )
    operations = BulkTicketOperationSerializer(many=True, min_length=1, max_length=MAX_BULK_OPERATIONS)

    def validate_operations(self, rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
        seen: set[int] = set()
        errors: list[dict[str, Any]] = []
        for row in rows:
            is_repeated = row["id"] in seen
            seen.add(row["id"])
            errors.append(
                {"id": serializers.ErrorDetail("This ticket is already in the request.", code="duplicate_operation")}
                if is_repeated
                else {}
            )
        if any(errors):
            raise serializers.ValidationError(errors)
        return rows


class BulkErrorSerializer(serializers.Serializer):
    code = serializers.CharField(read_only=True)
    message = serializers.CharField(read_only=True)


@embedded_resource
class BulkTicketResultSerializer(serializers.Serializer):
    id = serializers.IntegerField(read_only=True)
    is_applied = serializers.BooleanField(read_only=True)
    error = serializers.SerializerMethodField()

    @extend_schema_field(BulkErrorSerializer(allow_null=True))
    def get_error(self, obj: BulkResult) -> dict[str, str] | None:
        return {"code": obj.error.code, "message": obj.error.message} if obj.error else None


class BulkTicketResponseSerializer(serializers.Serializer):
    applied_count = serializers.IntegerField(read_only=True)
    failed_count = serializers.IntegerField(read_only=True)
    results = BulkTicketResultSerializer(many=True, read_only=True)


# --- report ------------------------------------------------------------------


class ReportQuerySerializer(serializers.Serializer):
    days = serializers.IntegerField(required=False, min_value=7, max_value=365, default=90)
    team_id = serializers.IntegerField(required=False, min_value=1)


class ReportSlaSerializer(serializers.Serializer):
    total = serializers.IntegerField(help_text="Tickets answered or resolved in the window that had a target.")
    met = serializers.IntegerField()
    breached = serializers.IntegerField()
    compliance_percent = serializers.FloatField(allow_null=True, help_text="Null when there is nothing to measure.")


class ReportAgeBucketSerializer(serializers.Serializer):
    code = serializers.CharField()
    label = serializers.CharField()
    count = serializers.IntegerField()


class ReportWeekSerializer(serializers.Serializer):
    week_start_date = serializers.DateField(help_text="Monday of the week.")
    created = serializers.IntegerField()
    resolved = serializers.IntegerField()


class ReportCategorySerializer(serializers.Serializer):
    category = serializers.SerializerMethodField()
    count = serializers.IntegerField()

    @extend_schema_field(RelationSerializer)
    def get_category(self, row: dict[str, Any]) -> dict[str, Any]:
        return {"id": row["category_id"], "name": row["name"]}


class ReportResourceSerializer(serializers.Serializer):
    resource = serializers.SerializerMethodField()
    ticket_count = serializers.IntegerField()
    outage_count = serializers.IntegerField()
    out_of_service_hours = serializers.FloatField()

    @extend_schema_field(ResourceRelationSerializer)
    def get_resource(self, row: dict[str, Any]) -> dict[str, Any]:
        return {"id": row["resource_id"], "name": row["name"], "type": row["resource_type"]}


class ServiceDeskReportSerializer(serializers.Serializer):
    window_days = serializers.IntegerField()
    response_sla = ReportSlaSerializer()
    resolution_sla = ReportSlaSerializer()
    resolved_count = serializers.IntegerField()
    reopened_count = serializers.IntegerField(help_text="Resolved tickets that were reopened at least once.")
    reopen_rate_percent = serializers.FloatField(allow_null=True)
    backlog_count = serializers.IntegerField(help_text="Unfinished tickets now.")
    backlog_age = ReportAgeBucketSerializer(many=True)
    weeks = ReportWeekSerializer(many=True)
    by_category = ReportCategorySerializer(many=True)
    problem_resources = ReportResourceSerializer(
        many=True, help_text="Resources with the most tickets filed in the window."
    )
