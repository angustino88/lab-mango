"""Allowlisted query filters for service desk ticket collections."""

from rest_framework import serializers

from core.common.api.filtering import (
    Filter,
    FilterSpec,
    PositiveIDField,
    QueryDateTimeField,
    StrictBooleanField,
)
from core.common.api.pagination import PageNumberQuerySerializer
from core.service_desk.contracts import (
    IMPACT_CHOICES,
    RESOLUTION_CODE_CHOICES,
    SYSTEM_STATE_CHOICES,
    TICKET_SOURCE_CHOICES,
    TICKET_TYPE_CHOICES,
    URGENCY_CHOICES,
)


def _choice(choices: list[tuple[str, str]]) -> serializers.ChoiceField:
    # Unknown enum values are a 400 (QRY-1), not an empty page (audit F15).
    return serializers.ChoiceField(choices=choices, required=False)


TICKET_FILTERS = FilterSpec(
    filters=[
        Filter(
            name="key",
            field=serializers.CharField(required=False, max_length=32),
            lookup="key__iexact",
            kind="exact",
            label="Ticket Key",
        ),
        Filter(
            name="status",
            field=serializers.CharField(required=False, max_length=50),
            lookup="status__name__iexact",
            kind="exact",
            label="Status Name",
        ),
        Filter(
            name="status_id",
            field=PositiveIDField(required=False),
            lookup="status_id",
            kind="exact",
            label="Status ID",
        ),
        Filter(
            name="system_state",
            field=_choice(SYSTEM_STATE_CHOICES),
            lookup="status__system_state",
            kind="exact",
            label="System State",
        ),
        Filter(
            name="priority_id",
            field=PositiveIDField(required=False),
            lookup="priority_id",
            kind="exact",
            label="Priority ID",
        ),
        Filter(
            name="category_id",
            field=PositiveIDField(required=False),
            lookup="category_id",
            kind="exact",
            label="Category ID",
        ),
        Filter(
            name="requester_id",
            field=PositiveIDField(required=False),
            lookup="requester_id",
            kind="exact",
            label="Requester ID",
        ),
        Filter(
            name="assignee_id",
            field=PositiveIDField(required=False),
            lookup="assignee_id",
            kind="exact",
            label="Assignee ID",
        ),
        Filter(
            name="unassigned",
            field=StrictBooleanField(required=False),
            lookup="assignee__isnull",
            kind="exact",
            label="Unassigned Only",
        ),
        Filter(
            name="overdue",
            field=StrictBooleanField(required=False),
            lookup="is_overdue",
            kind="exact",
            label="Overdue",
        ),
        Filter(
            name="ticket_type",
            field=_choice(TICKET_TYPE_CHOICES),
            lookup="ticket_type",
            kind="exact",
            label="Ticket Type",
        ),
        Filter(
            name="source",
            field=_choice(TICKET_SOURCE_CHOICES),
            lookup="source",
            kind="exact",
            label="Source",
        ),
        Filter(
            name="impact",
            field=_choice(IMPACT_CHOICES),
            lookup="impact",
            kind="exact",
            label="Impact",
        ),
        Filter(
            name="urgency",
            field=_choice(URGENCY_CHOICES),
            lookup="urgency",
            kind="exact",
            label="Urgency",
        ),
        Filter(
            name="team_id",
            field=PositiveIDField(required=False),
            lookup="team_id",
            kind="exact",
            label="Team ID",
        ),
        Filter(
            name="no_team",
            field=StrictBooleanField(required=False),
            lookup="team__isnull",
            kind="exact",
            label="No Team",
        ),
        Filter(
            name="label",
            field=serializers.CharField(required=False, max_length=50),
            lookup="labels__name__iexact",
            kind="exact",
            label="Label",
            distinct=True,
        ),
        Filter(
            name="parent_key",
            field=serializers.CharField(required=False, max_length=32),
            lookup="parent__key__iexact",
            kind="exact",
            label="Parent Ticket Key",
        ),
        Filter(
            name="watcher_id",
            field=PositiveIDField(required=False),
            lookup="watchers__user_id",
            kind="exact",
            label="Watcher User ID",
            distinct=True,
        ),
        Filter(
            name="resolution_code",
            field=_choice(RESOLUTION_CODE_CHOICES),
            lookup="resolution_code",
            kind="exact",
            label="Resolution Code",
        ),
        Filter(
            name="external_reference",
            field=serializers.CharField(required=False, max_length=128),
            lookup="external_reference__iexact",
            kind="exact",
            label="External Reference",
        ),
        Filter(
            name="resource_type",
            field=serializers.CharField(required=False, max_length=50),
            lookup="resource_links__resource_type",
            kind="exact",
            label="Linked Resource Type",
            distinct=True,
        ),
        Filter(
            name="resource_id",
            field=serializers.CharField(required=False, max_length=64),
            lookup="resource_links__resource_id",
            kind="exact",
            label="Linked Resource ID",
            distinct=True,
        ),
        Filter(
            name="created_at_gte",
            field=QueryDateTimeField(required=False, help_text="Created at or after this instant (included)."),
            lookup="created_at__gte",
            kind="range",
            label="Created From",
        ),
        Filter(
            name="created_at_lt",
            field=QueryDateTimeField(required=False, help_text="Created before this instant (excluded)."),
            lookup="created_at__lt",
            kind="range",
            label="Created Before",
        ),
        Filter(
            name="resolution_due_at_gte",
            field=QueryDateTimeField(required=False, help_text="Resolution due at or after this instant (included)."),
            lookup="resolution_due_at__gte",
            kind="range",
            label="Resolution Due From",
        ),
        Filter(
            name="resolution_due_at_lt",
            field=QueryDateTimeField(required=False, help_text="Resolution due before this instant (excluded)."),
            lookup="resolution_due_at__lt",
            kind="range",
            label="Resolution Due Before",
        ),
        Filter(
            name="page_path",
            field=serializers.CharField(required=False, max_length=255),
            lookup="page_path",
            kind="exact",
            label="Page Path",
        ),
        Filter(
            name="updated_at_gte",
            field=QueryDateTimeField(required=False, help_text="Updated at or after this instant (included)."),
            lookup="updated_at__gte",
            kind="range",
            label="Updated From",
        ),
        Filter(
            name="updated_at_lt",
            field=QueryDateTimeField(required=False, help_text="Updated before this instant (excluded)."),
            lookup="updated_at__lt",
            kind="range",
            label="Updated Before",
        ),
    ],
    search_fields=["key", "subject", "description", "external_reference", "page_path"],
    ordering={
        "priority": "priority__rank",
        "created_at": "created_at",
        "updated_at": "updated_at",
        "last_activity_at": "last_activity_at",
        "resolution_due_at": "resolution_due_at",
        "due_date": "due_date",
        "number": "number",
        "id": "id",
    },
    default_ordering=["priority", "created_at", "id"],
    ranges=[
        ("created_at_gte", "created_at_lt"),
        ("updated_at_gte", "updated_at_lt"),
        ("resolution_due_at_gte", "resolution_due_at_lt"),
    ],
)

TicketListQuerySerializer = type(
    "TicketListQuerySerializer",
    (PageNumberQuerySerializer,),
    TICKET_FILTERS.serializer("TicketListFilters")._declared_fields,
)

__all__ = ["TICKET_FILTERS", "TicketListQuerySerializer"]
