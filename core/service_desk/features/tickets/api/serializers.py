"""Serializers for Service Desk API endpoints."""

from typing import Any

from drf_spectacular.utils import extend_schema_field
from rest_framework import serializers

from core.common.api.options import OptionsQueryMixin
from core.common.api.pagination import PageNumberQuerySerializer
from core.common.api.summary_serializers import (
    ChoiceSerializer,
    RelationSerializer,
    UserReferenceSerializer,
    choice_field,
    embedded_resource,
    to_choice,
)
from core.service_desk.contracts import (
    ASSIGNMENT_STRATEGY_CHOICES,
    IMPACT_CHOICES,
    LINK_INVERSE_LABELS,
    LINK_TYPE_CHOICES,
    RESOLUTION_CODE_CHOICES,
    TICKET_SOURCE_CHOICES,
    TICKET_TYPE_CHOICES,
    URGENCY_CHOICES,
    CommentVisibility,
    ResourceChangeBadge,
    ResourceType,
    ServiceDeskRole,
    SlaState,
    SystemState,
    TicketSource,
)
from core.service_desk.features.tickets.api.workflow_serializers import (
    FormAnswerSerializer,
    TicketApprovalSerializer,
    TicketChecklistItemSerializer,
    TicketOutageSerializer,
)
from core.service_desk.features.tickets.application.adapters import compute_resource_badge, get_adapter
from core.service_desk.features.tickets.application.business_time import configured_calendar
from core.service_desk.features.tickets.application.policies import (
    approval_of,
    can_manage_outages,
    can_view_internal_notes,
    can_view_restricted_attachments,
    is_csat_submission_open,
    is_reopen_transition,
)
from core.service_desk.features.tickets.application.sla import sla_summary
from core.service_desk.features.tickets.application.viewer_scope import (
    activities_for_viewer,
    redact_resource_snapshot,
    visible_ticket_ids,
)
from core.service_desk.models.activity import TicketActivity
from core.service_desk.models.attachment import TicketAttachment
from core.service_desk.models.canned_response import CannedResponse
from core.service_desk.models.category import TicketCategory
from core.service_desk.models.comment import TicketComment
from core.service_desk.models.label import TicketLabel
from core.service_desk.models.priority import TicketPriority
from core.service_desk.models.resource_link import TicketResourceLink
from core.service_desk.models.settings import ServiceDeskSettings
from core.service_desk.models.status import TicketStatus
from core.service_desk.models.team import ServiceDeskTeam
from core.service_desk.models.ticket import Ticket
from core.service_desk.models.ticket_link import TicketLink
from core.service_desk.models.transition import TicketStatusTransition

#: ENU-1 labels for values that only exist as code enums.
ROLE_CHOICES = [(role.value, role.value.capitalize()) for role in ServiceDeskRole]
BADGE_CHOICES = [(badge.value, badge.value.capitalize()) for badge in ResourceChangeBadge if badge.value]
SLA_STATE_CHOICES = [
    (value, "No SLA" if value == SlaState.NONE.value else label) for value, label in SlaState.choices()
]


class ServiceDeskPeopleOptionsQuerySerializer(OptionsQueryMixin):
    is_assignee = serializers.BooleanField(required=False, default=False)


class StatusOptionsQuerySerializer(OptionsQueryMixin):
    """Query parameter validation for ticket status selector."""

    system_state = serializers.ChoiceField(choices=SystemState.choices(), required=False)


class TeamSummarySerializer(serializers.ModelSerializer):
    """REL-3 relation to a team; the code is read from the team catalog."""

    class Meta:
        model = ServiceDeskTeam
        fields = ("id", "name")


class TeamSerializer(serializers.ModelSerializer):
    lead = UserReferenceSerializer(read_only=True, allow_null=True)
    members = UserReferenceSerializer(many=True, read_only=True)
    assignment_strategy = choice_field(ASSIGNMENT_STRATEGY_CHOICES)

    class Meta:
        model = ServiceDeskTeam
        fields = (
            "id",
            "name",
            "code",
            "description",
            "lead",
            "members",
            "assignment_strategy",
            "max_open_tickets_per_member",
            "is_active",
            "created_at",
        )


class LabelSerializer(serializers.ModelSerializer):
    class Meta:
        model = TicketLabel
        fields = ("id", "name", "color_hex")


class CannedResponseSerializer(serializers.ModelSerializer):
    team = TeamSummarySerializer(read_only=True, allow_null=True)

    class Meta:
        model = CannedResponse
        fields: tuple[str, ...] = ("id", "title", "body", "team", "is_active", "created_at", "updated_at")


class CannedResponseListItemSerializer(CannedResponseSerializer):
    """An agent's canned response; ``rendered_body`` is filled only when ``?ticket=`` is sent."""

    rendered_body = serializers.SerializerMethodField(
        help_text="The body with placeholders filled for the ticket in ?ticket=; null without it."
    )

    class Meta(CannedResponseSerializer.Meta):
        fields = (*CannedResponseSerializer.Meta.fields, "rendered_body")

    def get_rendered_body(self, obj: CannedResponse) -> str | None:
        render = self.context.get("render_canned_response")
        return render(obj) if render is not None else None


class CategorySerializer(serializers.ModelSerializer):
    default_team = TeamSummarySerializer(read_only=True, allow_null=True)
    default_assignee = UserReferenceSerializer(
        read_only=True,
        allow_null=True,
        help_text="Delegate who receives new unassigned tickets in this category before the team's strategy applies.",
    )

    class Meta:
        model = TicketCategory
        fields = (
            "id",
            "name",
            "code",
            "description",
            "default_team",
            "default_assignee",
            "sort_order",
            "is_active",
            "created_at",
        )


class PrioritySerializer(serializers.ModelSerializer):
    class Meta:
        model = TicketPriority
        fields = (
            "id",
            "name",
            "code",
            "rank",
            "color_hex",
            "response_target_minutes",
            "resolution_target_minutes",
            "is_default",
            "is_active",
            "created_at",
        )


class StatusSerializer(serializers.ModelSerializer):
    system_state = choice_field(SystemState.choices())
    is_sla_paused = serializers.BooleanField(source="pauses_sla", read_only=True)

    class Meta:
        model = TicketStatus
        fields = (
            "id",
            "name",
            "system_state",
            "color_hex",
            "is_initial",
            "is_final",
            "is_sla_paused",
            "sort_order",
            "is_active",
            "created_at",
        )


class StatusTransitionSerializer(serializers.ModelSerializer):
    from_status = RelationSerializer(read_only=True)  # REL-3, REL-5
    to_status = RelationSerializer(read_only=True)
    is_reason_required = serializers.BooleanField(source="requires_reason", read_only=True)
    is_resolution_required = serializers.BooleanField(source="requires_resolution", read_only=True)
    allowed_roles = serializers.ListField(child=choice_field(ROLE_CHOICES), read_only=True)

    class Meta:
        model = TicketStatusTransition
        fields = (
            "id",
            "from_status",
            "to_status",
            "allowed_roles",  # ENU-1 list (audit F17)
            "is_reason_required",
            "is_resolution_required",
            "created_at",
        )


@embedded_resource
class BusinessWindowSerializer(serializers.Serializer):
    """One working window of a weekday, in local wall-clock time."""

    weekday = serializers.IntegerField(min_value=0, max_value=6, help_text="0 is Monday, 6 is Sunday.")
    open_time = serializers.RegexField(r"^([01][0-9]|2[0-3]):[0-5][0-9]$", help_text="HH:MM")
    close_time = serializers.RegexField(
        r"^([01][0-9]|2[0-3]):[0-5][0-9]$", help_text="HH:MM; 00:00 is the end of the day."
    )


@embedded_resource
class HolidaySerializer(serializers.Serializer):
    holiday_date = serializers.DateField()
    name = serializers.CharField(required=False, allow_blank=True, max_length=100, default="")


class ServiceDeskSettingsSerializer(serializers.ModelSerializer):
    can_requesters_set_priority = serializers.BooleanField(source="requesters_can_set_priority", read_only=True)
    is_sla_enabled = serializers.BooleanField(source="sla_enabled", read_only=True)
    is_csat_enabled = serializers.BooleanField(source="csat_enabled", read_only=True)
    default_ticket_type = choice_field(TICKET_TYPE_CHOICES)
    is_business_hours_enabled = serializers.BooleanField(source="business_hours_enabled", read_only=True)
    business_hours = BusinessWindowSerializer(many=True, read_only=True)
    holidays = HolidaySerializer(many=True, read_only=True)
    is_repair_verification_required = serializers.BooleanField(source="repair_verification_required", read_only=True)

    class Meta:
        model = ServiceDeskSettings
        fields = (
            "reopen_window_days",
            "auto_close_days",
            "max_attachment_size_bytes",
            "allowed_attachment_extensions",
            "max_attachments_per_ticket",
            "comment_edit_window_minutes",
            "can_requesters_set_priority",
            "is_sla_enabled",
            "sla_at_risk_percent",
            "is_csat_enabled",
            "csat_window_days",
            "default_ticket_type",
            "sla_escalation_percent",
            "is_business_hours_enabled",
            "business_timezone",
            "business_hours",
            "holidays",
            "is_repair_verification_required",
            "updated_at",
        )


class LinkedResourceSerializer(serializers.Serializer):
    """REL-13 polymorphic relation to the linked resource; ``id`` is the resource's own identifier."""

    id = serializers.CharField(read_only=True)
    name = serializers.CharField(read_only=True)
    type = serializers.ChoiceField(choices=ResourceType.choices(), read_only=True)


@embedded_resource
class TicketResourceLinkSerializer(serializers.ModelSerializer):
    """A resource link owned by the ticket (REL-15)."""

    resource = serializers.SerializerMethodField()
    linked_by = UserReferenceSerializer(read_only=True)
    unlinked_by = UserReferenceSerializer(read_only=True, allow_null=True)
    badge = serializers.SerializerMethodField()
    snapshot = serializers.SerializerMethodField()

    class Meta:
        model = TicketResourceLink
        fields = (
            "id",
            "resource",
            "snapshot",
            "is_active",
            "linked_at",
            "linked_by",
            "unlinked_at",
            "unlinked_by",
            "unlink_reason",
            "badge",
        )

    @extend_schema_field(LinkedResourceSerializer)
    def get_resource(self, obj: TicketResourceLink) -> dict[str, Any]:
        snapshot = self.get_snapshot(obj)
        name = snapshot.get("name") or f"{obj.resource_type} #{obj.resource_id}"
        return {"id": obj.resource_id, "name": name, "type": obj.resource_type}

    @extend_schema_field(ChoiceSerializer(allow_null=True))
    def get_badge(self, obj: TicketResourceLink) -> dict[str, str] | None:
        """How the live resource differs from its snapshot (ENU-1, audit F17); null when it does not."""
        try:
            adapter = get_adapter(obj.resource_type)
            live_ref = adapter.get_reference(obj.resource_id)
            return to_choice(compute_resource_badge(obj, live_ref).value, BADGE_CHOICES)
        except Exception:
            return None

    def get_snapshot(self, obj: TicketResourceLink) -> dict[str, Any]:
        user = self.context.get("request").user if "request" in self.context else None
        # Resource visibility rule: if the viewer cannot view the resource, redact snapshot details.
        return redact_resource_snapshot(user, obj.resource_type, obj.resource_id, obj.snapshot)


@embedded_resource
class TicketCommentSerializer(serializers.ModelSerializer):
    author = UserReferenceSerializer(read_only=True)
    visibility = choice_field([(v.value, v.value.capitalize()) for v in CommentVisibility])

    class Meta:
        model = TicketComment
        fields = (
            "id",
            "author",
            "body",
            "visibility",
            "created_at",
            "edited_at",
        )


@embedded_resource
class TicketAttachmentSerializer(serializers.ModelSerializer):
    """A ticket file (FIL-1, audit F20): ``name``, ``size_bytes`` and the scan ``status``."""

    name = serializers.CharField(source="filename", read_only=True)
    size_bytes = serializers.IntegerField(source="size", read_only=True)
    status = choice_field(TicketAttachment._meta.get_field("scan_status").choices, source="scan_status")
    uploaded_by = UserReferenceSerializer(read_only=True)
    download_url = serializers.SerializerMethodField()

    class Meta:
        model = TicketAttachment
        fields = (
            "id",
            "name",
            "content_type",
            "size_bytes",
            "status",
            "is_restricted",
            "created_at",
            "uploaded_by",
            "download_url",
        )

    def get_download_url(self, obj: TicketAttachment) -> str:
        return f"/api/service-desk/attachments/{obj.id}/download"


@embedded_resource
class TicketActivitySerializer(serializers.ModelSerializer):
    event_type = choice_field(TicketActivity._meta.get_field("event_type").choices)
    correlation_key = serializers.CharField(source="correlation_id", read_only=True)  # NAM-8

    class Meta:
        model = TicketActivity
        fields = (
            "id",
            "event_type",
            "actor_name",
            "occurred_at",
            "payload",
            "correlation_key",
        )


class WatcherSerializer(serializers.Serializer):
    user = UserReferenceSerializer(read_only=True)
    created_at = serializers.DateTimeField(read_only=True)


class TicketRefSerializer(serializers.Serializer):
    """REL-3 relation to another ticket; ``name`` is ``"<key>: <subject>"``."""

    id = serializers.IntegerField(read_only=True)
    name = serializers.SerializerMethodField()

    class Meta:
        ref_name = "TicketRef"

    def get_name(self, obj: Ticket) -> str:
        return f"{obj.key}: {obj.subject}"


@embedded_resource
class TicketLinkSerializer(serializers.ModelSerializer):
    """A link seen from one ticket's point of view (``direction`` + the other ticket)."""

    link_type = choice_field(LINK_TYPE_CHOICES)
    direction = serializers.SerializerMethodField()
    label = serializers.SerializerMethodField()
    ticket = serializers.SerializerMethodField()
    ticket_status = serializers.SerializerMethodField(help_text="Workflow status of the linked ticket.")
    ticket_system_state = serializers.SerializerMethodField(
        help_text="System state of the linked ticket's status (open, active, waiting, done)."
    )

    class Meta:
        model = TicketLink
        fields = (
            "id",
            "link_type",
            "direction",
            "label",
            "ticket",
            "ticket_status",
            "ticket_system_state",
            "created_at",
        )

    def _outgoing(self, obj: TicketLink) -> bool:
        ticket_id = self.context.get("ticket_id")
        if ticket_id is not None:
            return obj.source_id == ticket_id

        ticket_key = self.context.get("ticket_key")
        if ticket_key is None:
            request = self.context.get("request")
            if request is not None:
                parser_context = getattr(request, "parser_context", None) or {}
                kwargs = parser_context.get("kwargs", {})
                if not kwargs and hasattr(request, "resolver_match") and request.resolver_match:
                    kwargs = request.resolver_match.kwargs
                ticket_key = kwargs.get("key")

        if ticket_key is not None:
            if getattr(obj.target, "key", None) == ticket_key:
                return False
            if getattr(obj.source, "key", None) == ticket_key:
                return True

        return True

    def get_direction(self, obj: TicketLink) -> str:
        return "outgoing" if self._outgoing(obj) else "incoming"

    def get_label(self, obj: TicketLink) -> str:
        if self._outgoing(obj):
            return obj.link_type.replace("_", " ")
        return LINK_INVERSE_LABELS.get(obj.link_type, obj.link_type)

    def _other(self, obj: TicketLink) -> Ticket:
        return obj.target if self._outgoing(obj) else obj.source

    @extend_schema_field(TicketRefSerializer)
    def get_ticket(self, obj: TicketLink) -> dict[str, Any]:
        return TicketRefSerializer(self._other(obj)).data

    @extend_schema_field(RelationSerializer)
    def get_ticket_status(self, obj: TicketLink) -> dict[str, Any]:
        return RelationSerializer(self._other(obj).status).data

    @extend_schema_field(ChoiceSerializer)
    def get_ticket_system_state(self, obj: TicketLink) -> dict[str, str] | None:
        return to_choice(self._other(obj).status.system_state, SystemState.choices())


def hide_unviewable_ticket_refs(data: dict[str, Any], user: Any) -> dict[str, Any]:
    """Drop the ``parent``, ``children`` and ``ticket_links`` entries that point at tickets ``user`` cannot open.

    A hidden parent reads as ``null``, as if the ticket had none (REL-11: unreadable relations are omitted).
    """
    parent = data.get("parent")
    children = data.get("children") or []
    links = data.get("ticket_links") or []
    referenced = {child["id"] for child in children} | {link["ticket"]["id"] for link in links}
    if parent:
        referenced.add(parent["id"])
    visible = visible_ticket_ids(user, referenced)
    if visible == referenced:
        return data
    if parent and parent["id"] not in visible:
        data["parent"] = None
    if "children" in data:
        data["children"] = [child for child in children if child["id"] in visible]
    if "ticket_links" in data:
        data["ticket_links"] = [link for link in links if link["ticket"]["id"] in visible]
    return data


class SlaWindowSerializer(serializers.Serializer):
    state = choice_field(SLA_STATE_CHOICES)
    due_at = serializers.DateTimeField(read_only=True, allow_null=True)
    breached_at = serializers.DateTimeField(read_only=True, allow_null=True)


class SlaSummarySerializer(serializers.Serializer):
    """Live SLA health; every state is ENU-1 ``{value, label}`` (audit F17)."""

    state = choice_field(SLA_STATE_CHOICES)
    response = SlaWindowSerializer(read_only=True)
    resolution = SlaWindowSerializer(read_only=True)
    is_paused = serializers.BooleanField(source="paused", read_only=True)


class TicketListSerializer(serializers.ModelSerializer):
    # REL-16: lists and details show these names; the catalog endpoints hold color, rank and state (REL-5).
    category = RelationSerializer(read_only=True, allow_null=True)
    priority = RelationSerializer(read_only=True, allow_null=True)
    status = RelationSerializer(read_only=True)
    ticket_type = choice_field(TICKET_TYPE_CHOICES)
    source = choice_field(TICKET_SOURCE_CHOICES)
    impact = choice_field(IMPACT_CHOICES, allow_null=True)
    urgency = choice_field(URGENCY_CHOICES, allow_null=True)
    requester = UserReferenceSerializer(read_only=True)
    assignee = UserReferenceSerializer(read_only=True, allow_null=True)
    team = TeamSummarySerializer(read_only=True, allow_null=True)
    labels = RelationSerializer(many=True, read_only=True)  # REL-9 (audit F19)
    sla = serializers.SerializerMethodField()

    class Meta:
        model = Ticket
        fields = (
            "id",
            "key",
            "number",
            "subject",
            "ticket_type",
            "source",
            "impact",
            "urgency",
            "category",
            "priority",
            "status",
            "requester",
            "assignee",
            "team",
            "labels",
            "due_date",
            "created_at",
            "updated_at",
            "last_activity_at",
            "resolved_at",
            "closed_at",
            "sla",
            "version",
        )

    @extend_schema_field(SlaSummarySerializer)
    def get_sla(self, obj: Ticket) -> dict[str, Any]:
        # Settings are cached on the serializer context to avoid one settings query per row.
        if "sla_calendar" not in self.context:
            app_settings = ServiceDeskSettings.get_solo()
            self.context["sla_at_risk_percent"] = app_settings.sla_at_risk_percent
            self.context["sla_calendar"] = configured_calendar(app_settings)
        summary = sla_summary(
            obj, at_risk_percent=self.context["sla_at_risk_percent"], calendar=self.context["sla_calendar"]
        )
        return SlaSummarySerializer(summary).data


@embedded_resource
class AvailableTicketTransitionSerializer(serializers.Serializer):
    id = serializers.IntegerField(read_only=True)
    status = RelationSerializer(source="to_status", read_only=True)
    system_state = choice_field(SystemState.choices(), source="to_status.system_state")
    is_final = serializers.BooleanField(source="to_status.is_final", read_only=True)
    is_sla_paused = serializers.BooleanField(source="to_status.pauses_sla", read_only=True)
    is_reason_required = serializers.SerializerMethodField()
    is_resolution_required = serializers.BooleanField(source="requires_resolution", read_only=True)
    is_reopen = serializers.SerializerMethodField()

    def get_is_reopen(self, obj: TicketStatusTransition) -> bool:
        return is_reopen_transition(self.context["ticket"], obj)

    def get_is_reason_required(self, obj: TicketStatusTransition) -> bool:
        return obj.requires_reason or self.get_is_reopen(obj)


class TicketDetailSerializer(serializers.ModelSerializer):
    # REL-16: lists and details show these names; the catalog endpoints hold color, rank and state (REL-5).
    category = RelationSerializer(read_only=True, allow_null=True)
    priority = RelationSerializer(read_only=True, allow_null=True)
    status = RelationSerializer(read_only=True)
    ticket_type = choice_field(TICKET_TYPE_CHOICES)
    source = choice_field(TICKET_SOURCE_CHOICES)
    requester = UserReferenceSerializer(read_only=True)
    created_by = UserReferenceSerializer(read_only=True)
    assignee = UserReferenceSerializer(read_only=True, allow_null=True)
    resolved_by = UserReferenceSerializer(read_only=True, allow_null=True)
    team = TeamSummarySerializer(read_only=True, allow_null=True)
    impact = choice_field(IMPACT_CHOICES, allow_null=True)
    urgency = choice_field(URGENCY_CHOICES, allow_null=True)
    resolution_code = choice_field(RESOLUTION_CODE_CHOICES, allow_null=True)
    labels = RelationSerializer(many=True, read_only=True)  # REL-9 (audit F19)
    parent = TicketRefSerializer(read_only=True, allow_null=True)
    children = TicketRefSerializer(many=True, read_only=True)
    ticket_links = serializers.SerializerMethodField()
    watchers = WatcherSerializer(many=True, read_only=True)
    status_system_state = choice_field(SystemState.choices(), source="status.system_state")
    is_status_final = serializers.BooleanField(source="status.is_final", read_only=True)
    available_transitions = serializers.SerializerMethodField()
    is_watching = serializers.SerializerMethodField()
    can_submit_csat = serializers.SerializerMethodField()
    client_context = serializers.DictField(child=serializers.CharField(), read_only=True)
    sla = serializers.SerializerMethodField()
    request_template = RelationSerializer(read_only=True, allow_null=True)
    form_answers = FormAnswerSerializer(many=True, read_only=True)
    checklist_items = serializers.SerializerMethodField(help_text="Work steps; empty for callers who are not agents.")
    approval = serializers.SerializerMethodField(help_text="Null when the request needs no approval.")
    outages = serializers.SerializerMethodField(help_text="Resources taken out of service through this ticket.")
    can_manage_outages = serializers.SerializerMethodField(
        help_text="The caller may take linked resources out of service and verify repairs."
    )
    resource_links = TicketResourceLinkSerializer(many=True, read_only=True)
    comments = serializers.SerializerMethodField()
    attachments = serializers.SerializerMethodField()
    activities = serializers.SerializerMethodField()

    class Meta:
        model = Ticket
        fields = (
            "id",
            "key",
            "number",
            "subject",
            "description",
            "ticket_type",
            "source",
            "impact",
            "urgency",
            "external_reference",
            "page_path",
            "client_context",
            "due_date",
            "category",
            "priority",
            "status",
            "requester",
            "created_by",
            "assignee",
            "team",
            "labels",
            "parent",
            "children",
            "ticket_links",
            "watchers",
            "status_system_state",
            "is_status_final",
            "available_transitions",
            "is_watching",
            "can_submit_csat",
            "created_at",
            "updated_at",
            "last_activity_at",
            "first_response_at",
            "resolved_at",
            "closed_at",
            "resolved_by",
            "reopen_count",
            "resolution_code",
            "resolution_summary",
            "root_cause",
            "csat_score",
            "csat_comment",
            "csat_submitted_at",
            "sla",
            "version",
            "request_template",
            "form_answers",
            "checklist_items",
            "approval",
            "outages",
            "can_manage_outages",
            "resource_links",
            "comments",
            "attachments",
            "activities",
        )

    def _user(self) -> Any:
        request = self.context.get("request")
        return request.user if request is not None else None

    def _settings(self) -> ServiceDeskSettings:
        if "_service_desk_settings" not in self.context:
            self.context["_service_desk_settings"] = ServiceDeskSettings.get_solo()
        return self.context["_service_desk_settings"]

    @extend_schema_field(SlaSummarySerializer)
    def get_sla(self, obj: Ticket) -> dict[str, Any]:
        app_settings = self._settings()
        calendar = configured_calendar(app_settings)
        summary = sla_summary(obj, at_risk_percent=app_settings.sla_at_risk_percent, calendar=calendar)
        return SlaSummarySerializer(summary).data

    @extend_schema_field(TicketChecklistItemSerializer(many=True))
    def get_checklist_items(self, obj: Ticket) -> list[dict[str, Any]]:
        if not can_view_internal_notes(self._user()):
            return []
        return list(TicketChecklistItemSerializer(obj.checklist_items.all(), many=True, context=self.context).data)

    @extend_schema_field(TicketApprovalSerializer(allow_null=True))
    def get_approval(self, obj: Ticket) -> dict[str, Any] | None:
        approval = approval_of(obj)
        return TicketApprovalSerializer(approval, context=self.context).data if approval else None

    @extend_schema_field(TicketOutageSerializer(many=True))
    def get_outages(self, obj: Ticket) -> list[dict[str, Any]]:
        snapshots = {(link.resource_type, link.resource_id): link.snapshot for link in obj.resource_links.all()}
        context = {**self.context, "resource_snapshots": snapshots}
        return TicketOutageSerializer(obj.outages.all(), many=True, context=context).data

    def get_can_manage_outages(self, obj: Ticket) -> bool:
        return can_manage_outages(self._user())

    @extend_schema_field(AvailableTicketTransitionSerializer(many=True))
    def get_available_transitions(self, obj: Ticket) -> list[dict[str, Any]]:
        transitions = getattr(obj, "available_transitions", ())
        return list(AvailableTicketTransitionSerializer(transitions, many=True, context={"ticket": obj}).data)

    def get_is_watching(self, obj: Ticket) -> bool:
        user = self._user()
        return bool(user and any(w.user_id == user.pk for w in obj.watchers.all()))

    def get_can_submit_csat(self, obj: Ticket) -> bool:
        return is_csat_submission_open(self._user(), obj, app_settings=self._settings())

    @extend_schema_field(TicketLinkSerializer(many=True))
    def get_ticket_links(self, obj: Ticket) -> list[dict[str, Any]]:
        links = [*obj.outgoing_links.all(), *obj.incoming_links.all()]
        links.sort(key=lambda link: (link.created_at, link.pk))
        return TicketLinkSerializer(links, many=True, context={**self.context, "ticket_id": obj.pk}).data

    def get_comments(self, obj: Ticket) -> list[dict[str, Any]]:
        user = self.context.get("request").user if "request" in self.context else None
        show_internal = can_view_internal_notes(user) if user else False
        qs = [c for c in obj.comments.all() if c.deleted_at is None]
        if not show_internal:
            qs = [c for c in qs if c.visibility == CommentVisibility.PUBLIC.value]
        return TicketCommentSerializer(qs, many=True, context=self.context).data

    def get_attachments(self, obj: Ticket) -> list[dict[str, Any]]:
        user = self.context.get("request").user if "request" in self.context else None
        show_restricted = can_view_restricted_attachments(user) if user else False
        qs = [a for a in obj.attachments.all() if a.deleted_at is None]
        if not show_restricted:
            qs = [a for a in qs if not a.is_restricted]
        return TicketAttachmentSerializer(qs, many=True, context=self.context).data

    def get_activities(self, obj: Ticket) -> list[dict[str, Any]]:
        return TicketActivitySerializer(activities_for_viewer(self._user(), obj, obj.activities.all()), many=True).data

    def to_representation(self, instance: Ticket) -> dict[str, Any]:
        """Leave out related tickets the viewer cannot open (parent, children, links)."""
        data = super().to_representation(instance)
        return hide_unviewable_ticket_refs(data, self._user())


# Mutation input serializers


class LinkedResourceItemSerializer(serializers.Serializer):
    resource_type = serializers.ChoiceField(choices=ResourceType.choices())
    resource_id = serializers.CharField(max_length=64)


class TicketCreateRequestSerializer(serializers.Serializer):
    subject = serializers.CharField(max_length=200)
    description = serializers.CharField()
    category_id = serializers.IntegerField(
        required=False,
        allow_null=True,
        help_text="Optional: resolves to a matching active category or General when omitted.",
    )
    priority_id = serializers.IntegerField(
        required=False,
        allow_null=True,
        help_text="Optional: derived from impact/urgency, then the default priority, when omitted.",
    )
    ticket_type = serializers.ChoiceField(choices=TICKET_TYPE_CHOICES, required=False)
    impact = serializers.ChoiceField(choices=IMPACT_CHOICES, required=False, allow_blank=True, default="")
    urgency = serializers.ChoiceField(choices=URGENCY_CHOICES, required=False, allow_blank=True, default="")
    source = serializers.ChoiceField(
        choices=[c for c in TICKET_SOURCE_CHOICES if c[0] != TicketSource.SYSTEM.value],
        required=False,
        default=TicketSource.WEB.value,
    )
    external_reference = serializers.CharField(required=False, allow_blank=True, max_length=128, default="")
    page_path = serializers.CharField(
        required=False,
        allow_blank=True,
        max_length=255,
        default="",
        help_text="Optional relative web app route (e.g. /booking-calendar) where the ticket was opened.",
    )
    client_context = serializers.DictField(
        child=serializers.CharField(max_length=64, allow_blank=True),
        required=False,
        default=dict,
        help_text="Optional non-sensitive client diagnostics (browser, os, viewport, theme, app_version, language).",
    )
    due_date = serializers.DateField(required=False, allow_null=True)
    team_id = serializers.IntegerField(required=False, allow_null=True)
    label_ids = serializers.ListField(
        child=serializers.IntegerField(min_value=1),
        required=False,
        default=list,
        max_length=50,
        help_text="Existing label ids to tag the ticket with (REL-9).",
    )
    parent_key = serializers.CharField(required=False, allow_null=True, max_length=32)
    watcher_ids = serializers.ListField(child=serializers.IntegerField(), required=False, default=list)
    linked_resources = LinkedResourceItemSerializer(many=True, required=False, default=list)
    assignee_id = serializers.IntegerField(required=False, allow_null=True)
    on_behalf_of_id = serializers.IntegerField(required=False, allow_null=True)
    idempotency_key = serializers.CharField(required=False, max_length=128, allow_null=True)
    request_template_id = serializers.IntegerField(
        required=False, allow_null=True, help_text="Request form this ticket was filed with."
    )
    form_answers = serializers.DictField(
        child=serializers.JSONField(allow_null=True),
        required=False,
        default=dict,
        help_text="Answers to the template's questions by question key: text, number, true/false or YYYY-MM-DD.",
    )


class TicketUpdateRequestSerializer(serializers.Serializer):
    version = serializers.IntegerField(required=True)
    subject = serializers.CharField(max_length=200, required=False)
    description = serializers.CharField(required=False)
    category_id = serializers.IntegerField(required=False)
    priority_id = serializers.IntegerField(required=False)
    ticket_type = serializers.ChoiceField(choices=TICKET_TYPE_CHOICES, required=False)
    impact = serializers.ChoiceField(choices=IMPACT_CHOICES, required=False, allow_blank=True)
    urgency = serializers.ChoiceField(choices=URGENCY_CHOICES, required=False, allow_blank=True)
    external_reference = serializers.CharField(required=False, allow_blank=True, max_length=128)
    due_date = serializers.DateField(required=False, allow_null=True)
    team_id = serializers.IntegerField(required=False, allow_null=True)
    label_ids = serializers.ListField(
        child=serializers.IntegerField(min_value=1),
        required=False,
        max_length=50,
        help_text="Existing label ids; replaces the ticket's labels (REL-9).",
    )
    parent_key = serializers.CharField(required=False, allow_null=True, allow_blank=True, max_length=32)


class TicketAssignRequestSerializer(serializers.Serializer):
    assignee_id = serializers.IntegerField(allow_null=True, required=True)
    version = serializers.IntegerField(required=False, allow_null=True)


class TicketTransitionRequestSerializer(serializers.Serializer):
    to_status_id = serializers.IntegerField(required=True)
    version = serializers.IntegerField(required=True)
    reason = serializers.CharField(required=False, allow_blank=True, default="")
    resolution_summary = serializers.CharField(required=False, allow_blank=True, default="")
    root_cause = serializers.CharField(required=False, allow_blank=True, default="")
    resolution_code = serializers.ChoiceField(
        choices=RESOLUTION_CODE_CHOICES, required=False, allow_blank=True, default=""
    )


class WatcherRequestSerializer(serializers.Serializer):
    user_id = serializers.IntegerField(required=False, allow_null=True, help_text="Defaults to the caller.")


class TicketLinkRequestSerializer(serializers.Serializer):
    target_key = serializers.CharField(max_length=32)
    link_type = serializers.ChoiceField(choices=LINK_TYPE_CHOICES)


class CsatRequestSerializer(serializers.Serializer):
    score = serializers.IntegerField(min_value=1, max_value=5)
    comment = serializers.CharField(required=False, allow_blank=True, default="")


class CannedResponseListQuerySerializer(PageNumberQuerySerializer):
    ticket = serializers.CharField(
        required=False, max_length=32, help_text="Ticket key; fills each response's placeholders for that ticket."
    )


class QueueStatsQuerySerializer(serializers.Serializer):
    days = serializers.IntegerField(required=False, min_value=1, max_value=365, default=30)


class QueueStatsPriorityItemSerializer(serializers.Serializer):
    priority = serializers.SerializerMethodField(help_text="The ticket priority (REL-14).")
    rank = serializers.IntegerField(help_text="Rank of the priority for ordering.")
    count = serializers.IntegerField(help_text="Number of open tickets with this priority.")


class QueueStatsTeamItemSerializer(serializers.Serializer):
    team = serializers.SerializerMethodField(help_text="The service desk team, or null if unassigned (REL-14).")
    count = serializers.IntegerField(help_text="Number of open tickets assigned to this team.")


class QueueStatsAssigneeItemSerializer(serializers.Serializer):
    assignee = serializers.SerializerMethodField(help_text="The assigned user (REL-14).")
    count = serializers.IntegerField(help_text="Number of open tickets assigned to this user.")


def _row_relation(row: dict[str, Any], id_key: str, name_key: str) -> dict[str, Any] | None:
    """REL-14 relation from an aggregate row that already carries the dimension's id and name."""
    if row[id_key] is None:
        return None
    return {"id": row[id_key], "name": row[name_key] or str(row[id_key])}


@extend_schema_field(RelationSerializer)
def _get_priority(self, row) -> dict[str, Any] | None:
    return _row_relation(row, "priority_id", "name")


@extend_schema_field(RelationSerializer(allow_null=True))
def _get_team(self, row) -> dict[str, Any] | None:
    return _row_relation(row, "team_id", "name")


@extend_schema_field(UserReferenceSerializer)
def _get_assignee(self, row) -> dict[str, Any] | None:
    """REL-3 user relation from an aggregate row that carries the assignee's id, username and display name."""
    if row["user_id"] is None:
        return None
    display_name = row["display_name"] or row["username"] or str(row["user_id"])
    return {"id": row["user_id"], "username": row["username"] or "", "display_name": display_name}


QueueStatsPriorityItemSerializer.get_priority = _get_priority
QueueStatsTeamItemSerializer.get_team = _get_team
QueueStatsAssigneeItemSerializer.get_assignee = _get_assignee


class QueueStatsSlaSerializer(serializers.Serializer):
    response_breached = serializers.IntegerField(help_text="Count of tickets that breached response SLA.")
    resolution_breached = serializers.IntegerField(help_text="Count of tickets that breached resolution SLA.")
    overdue_resolution = serializers.IntegerField(help_text="Count of open tickets overdue for resolution.")
    paused = serializers.IntegerField(help_text="Count of tickets currently in SLA pause.")


class QueueStatsSerializer(serializers.Serializer):
    """Aggregate statistics and SLA metrics for the agent service desk queue dashboard."""

    window_days = serializers.IntegerField(help_text="Window in days used for recent throughput metrics.")
    open_total = serializers.IntegerField(help_text="Total number of active, non-done tickets.")
    unassigned = serializers.IntegerField(help_text="Total number of tickets without an assignee.")
    mine_open = serializers.IntegerField(help_text="Total number of open tickets assigned to the calling agent.")
    overdue = serializers.IntegerField(
        help_text="Unfinished tickets past their resolution SLA (running, SLA-bound types) or their due date; "
        "the same tickets the list returns for `overdue=true`."
    )
    by_state = serializers.DictField(
        child=serializers.IntegerField(), help_text="Ticket count grouped by system state."
    )
    by_type = serializers.DictField(
        child=serializers.IntegerField(), help_text="Open ticket count grouped by ticket type."
    )
    by_priority = QueueStatsPriorityItemSerializer(many=True, help_text="Breakdown of open tickets by priority.")
    by_team = QueueStatsTeamItemSerializer(many=True, help_text="Breakdown of open tickets by team.")
    by_assignee = QueueStatsAssigneeItemSerializer(
        many=True, help_text="Breakdown of open tickets by assignee (top 20)."
    )
    sla = QueueStatsSlaSerializer(help_text="Current SLA breach and pause counters.")
    created = serializers.IntegerField(help_text="Total tickets created within the window.")
    resolved = serializers.IntegerField(help_text="Total tickets resolved within the window.")
    reopened = serializers.IntegerField(help_text="Total tickets reopened within the window.")
    avg_first_response_minutes = serializers.FloatField(
        allow_null=True, help_text="Average first response time in minutes."
    )
    avg_resolution_minutes = serializers.FloatField(allow_null=True, help_text="Average resolution time in minutes.")
    csat_average = serializers.FloatField(
        allow_null=True, help_text="Average CSAT rating within the window (1.0 to 5.0)."
    )
    csat_responses = serializers.IntegerField(help_text="Number of CSAT ratings submitted within the window.")


class LinkResourceRequestSerializer(serializers.Serializer):
    resource_type = serializers.ChoiceField(choices=ResourceType.choices())
    resource_id = serializers.CharField(max_length=64)


class CommentCreateRequestSerializer(serializers.Serializer):
    body = serializers.CharField()
    visibility = serializers.ChoiceField(
        choices=[v.value for v in CommentVisibility],
        default=CommentVisibility.PUBLIC.value,
        required=False,
    )


class CommentUpdateRequestSerializer(serializers.Serializer):
    body = serializers.CharField()


class AttachmentUploadRequestSerializer(serializers.Serializer):
    file = serializers.FileField()
    comment_id = serializers.IntegerField(required=False, allow_null=True)
    is_restricted = serializers.BooleanField(required=False, default=False)


@embedded_resource
class ResourceTicketDTOItemSerializer(serializers.Serializer):
    """A ticket row of the resource's ticket summary (REL-15)."""

    id = serializers.IntegerField()
    key = serializers.CharField()
    subject = serializers.CharField()
    status_name = serializers.CharField()
    system_state = choice_field(SystemState.choices())
    priority_name = serializers.CharField()
    priority_rank = serializers.IntegerField()
    created_at = serializers.DateTimeField()
    is_link_active = serializers.BooleanField()


class ResourceTicketSummarySerializer(serializers.Serializer):
    open_count = serializers.IntegerField()
    total_count = serializers.IntegerField()
    tickets = ResourceTicketDTOItemSerializer(many=True)


# Admin configuration request serializers


@extend_schema_field({"type": "string", "pattern": r"^[-a-zA-Z0-9_]*$", "maxLength": 50})
class _OptionalCodeField(serializers.SlugField):
    """Document blank codes without changing SlugField validation or defaults."""


class AdminCategoryCreateSerializer(serializers.Serializer):
    name = serializers.CharField(max_length=100)
    code = _OptionalCodeField(required=False, allow_blank=True, max_length=50, default="")
    default_team_id = serializers.IntegerField(required=False, allow_null=True)
    default_assignee_id = serializers.IntegerField(
        required=False,
        allow_null=True,
        help_text="Delegate (an active service desk agent) who receives new unassigned tickets in this category.",
    )
    description = serializers.CharField(required=False, allow_blank=True, default="")
    sort_order = serializers.IntegerField(required=False, default=0)
    is_active = serializers.BooleanField(required=False, default=True)


class AdminCategoryUpdateSerializer(serializers.Serializer):
    name = serializers.CharField(max_length=100, required=False)
    code = serializers.SlugField(required=False, allow_blank=True, max_length=50)
    default_team_id = serializers.IntegerField(
        required=False, allow_null=True, help_text="Team new tickets in this category go to; null removes it."
    )
    default_assignee_id = serializers.IntegerField(
        required=False,
        allow_null=True,
        help_text="Delegate (an active service desk agent) for new unassigned tickets; null removes the delegate.",
    )
    description = serializers.CharField(required=False, allow_blank=True)
    sort_order = serializers.IntegerField(required=False)
    is_active = serializers.BooleanField(required=False)


_HEX = r"^(#[0-9A-Fa-f]{6})?$"


class AdminPriorityCreateSerializer(serializers.Serializer):
    name = serializers.CharField(max_length=50)
    rank = serializers.IntegerField(min_value=1)
    code = _OptionalCodeField(required=False, allow_blank=True, max_length=50, default="")
    color_hex = serializers.RegexField(_HEX, required=False, allow_blank=True, default="")
    response_target_minutes = serializers.IntegerField(required=False, allow_null=True, min_value=1)
    resolution_target_minutes = serializers.IntegerField(required=False, allow_null=True, min_value=1)
    is_default = serializers.BooleanField(required=False, default=False)
    is_active = serializers.BooleanField(required=False, default=True)


class AdminPriorityUpdateSerializer(serializers.Serializer):
    name = serializers.CharField(max_length=50, required=False)
    rank = serializers.IntegerField(required=False, min_value=1)
    code = serializers.SlugField(required=False, allow_blank=True, max_length=50)
    color_hex = serializers.RegexField(_HEX, required=False, allow_blank=True)
    response_target_minutes = serializers.IntegerField(
        required=False, allow_null=True, min_value=1, help_text="Null removes the response target."
    )
    resolution_target_minutes = serializers.IntegerField(
        required=False, allow_null=True, min_value=1, help_text="Null removes the resolution target."
    )
    is_default = serializers.BooleanField(required=False)
    is_active = serializers.BooleanField(required=False)


class AdminStatusCreateSerializer(serializers.Serializer):
    name = serializers.CharField(max_length=50)
    color_hex = serializers.RegexField(_HEX, required=False, allow_blank=True, default="")
    is_final = serializers.BooleanField(required=False, default=False)
    is_sla_paused = serializers.BooleanField(required=False, default=False, source="pauses_sla")
    system_state = serializers.ChoiceField(choices=SystemState.choices())
    is_initial = serializers.BooleanField(required=False, default=False)
    is_active = serializers.BooleanField(required=False, default=True)
    sort_order = serializers.IntegerField(required=False, default=0)


class AdminStatusUpdateSerializer(serializers.Serializer):
    name = serializers.CharField(max_length=50, required=False)
    color_hex = serializers.RegexField(_HEX, required=False, allow_blank=True)
    is_final = serializers.BooleanField(required=False)
    is_sla_paused = serializers.BooleanField(required=False, source="pauses_sla")
    system_state = serializers.ChoiceField(choices=SystemState.choices(), required=False)
    is_initial = serializers.BooleanField(required=False)
    is_active = serializers.BooleanField(required=False)
    sort_order = serializers.IntegerField(required=False)


class AdminTransitionCreateSerializer(serializers.Serializer):
    from_status_id = serializers.IntegerField()
    to_status_id = serializers.IntegerField()
    allowed_roles = serializers.ListField(child=serializers.CharField(), required=False, default=list)
    is_reason_required = serializers.BooleanField(required=False, default=False, source="requires_reason")
    is_resolution_required = serializers.BooleanField(required=False, default=False, source="requires_resolution")


class AdminTransitionUpdateSerializer(serializers.Serializer):
    allowed_roles = serializers.ListField(child=serializers.CharField(), required=False)
    is_reason_required = serializers.BooleanField(required=False, source="requires_reason")
    is_resolution_required = serializers.BooleanField(required=False, source="requires_resolution")


class AdminSettingsUpdateSerializer(serializers.Serializer):
    reopen_window_days = serializers.IntegerField(required=False)
    auto_close_days = serializers.IntegerField(required=False)
    max_attachment_size_bytes = serializers.IntegerField(required=False)
    allowed_attachment_extensions = serializers.ListField(child=serializers.CharField(), required=False)
    max_attachments_per_ticket = serializers.IntegerField(required=False)
    comment_edit_window_minutes = serializers.IntegerField(required=False)
    can_requesters_set_priority = serializers.BooleanField(required=False, source="requesters_can_set_priority")
    is_sla_enabled = serializers.BooleanField(required=False, source="sla_enabled")
    sla_at_risk_percent = serializers.IntegerField(required=False, min_value=1, max_value=100)
    is_csat_enabled = serializers.BooleanField(required=False, source="csat_enabled")
    csat_window_days = serializers.IntegerField(required=False, min_value=0)
    default_ticket_type = serializers.ChoiceField(choices=TICKET_TYPE_CHOICES, required=False)
    sla_escalation_percent = serializers.IntegerField(required=False, min_value=1, max_value=100)
    is_business_hours_enabled = serializers.BooleanField(required=False, source="business_hours_enabled")
    business_timezone = serializers.CharField(required=False, max_length=64)
    business_hours = BusinessWindowSerializer(many=True, required=False)
    holidays = HolidaySerializer(many=True, required=False)
    is_repair_verification_required = serializers.BooleanField(required=False, source="repair_verification_required")


class AdminTeamCreateSerializer(serializers.Serializer):
    name = serializers.CharField(max_length=100)
    code = _OptionalCodeField(required=False, allow_blank=True, max_length=50, default="")
    description = serializers.CharField(required=False, allow_blank=True, default="")
    lead_id = serializers.IntegerField(required=False, allow_null=True)
    member_ids = serializers.ListField(child=serializers.IntegerField(), required=False, default=list)
    is_active = serializers.BooleanField(required=False, default=True)
    assignment_strategy = serializers.ChoiceField(
        choices=ASSIGNMENT_STRATEGY_CHOICES,
        required=False,
        default="manual",
        help_text="How new unassigned tickets routed to the team are given to its members.",
    )
    max_open_tickets_per_member = serializers.IntegerField(
        required=False,
        allow_null=True,
        min_value=1,
        default=None,
        help_text="Automatic assignment skips members holding this many open tickets; null means no cap.",
    )


class AdminTeamUpdateSerializer(serializers.Serializer):
    name = serializers.CharField(max_length=100, required=False)
    code = serializers.SlugField(required=False, max_length=50)
    description = serializers.CharField(required=False, allow_blank=True)
    lead_id = serializers.IntegerField(required=False, allow_null=True, help_text="Null removes the team lead.")
    member_ids = serializers.ListField(child=serializers.IntegerField(), required=False)
    is_active = serializers.BooleanField(required=False)
    assignment_strategy = serializers.ChoiceField(choices=ASSIGNMENT_STRATEGY_CHOICES, required=False)
    max_open_tickets_per_member = serializers.IntegerField(
        required=False,
        allow_null=True,
        min_value=1,
        help_text="Automatic assignment skips members holding this many open tickets; null removes the cap.",
    )


class AdminLabelCreateSerializer(serializers.Serializer):
    name = serializers.CharField(max_length=50)
    color_hex = serializers.RegexField(_HEX, required=False, allow_blank=True, default="")


class AdminLabelUpdateSerializer(serializers.Serializer):
    name = serializers.CharField(max_length=50, required=False)
    color_hex = serializers.RegexField(_HEX, required=False, allow_blank=True)


class AdminCannedResponseCreateSerializer(serializers.Serializer):
    title = serializers.CharField(max_length=120)
    body = serializers.CharField()
    team_id = serializers.IntegerField(required=False, allow_null=True)
    is_active = serializers.BooleanField(required=False, default=True)


class AdminCannedResponseUpdateSerializer(serializers.Serializer):
    title = serializers.CharField(max_length=120, required=False)
    body = serializers.CharField(required=False)
    team_id = serializers.IntegerField(
        required=False, allow_null=True, help_text="Null makes the canned response available to every team."
    )
    is_active = serializers.BooleanField(required=False)
