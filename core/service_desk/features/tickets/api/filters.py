"""Allowlisted query filters for service desk ticket collections."""

from typing import Any

from rest_framework import serializers

from core.common.api.filtering import (
    Filter,
    FilterSpec,
    PositiveIDField,
    StrictBooleanField,
)
from core.common.api.pagination import PageNumberQuerySerializer
from core.common.api.temporal_query import TemporalBoundField, TemporalRangeQueryMixin
from core.service_desk.contracts import (
    IMPACT_CHOICES,
    RESOLUTION_CODE_CHOICES,
    SYSTEM_STATE_CHOICES,
    TICKET_SOURCE_CHOICES,
    TICKET_TYPE_CHOICES,
    URGENCY_CHOICES,
)


def _lower_bound(what: str) -> TemporalBoundField:
    """Inclusive start of a half-open window (ADR 003)."""
    return TemporalBoundField(
        required=False,
        help_text=f"Inclusive lower bound on {what}: YYYY-MM-DD (midnight in the server time zone) or an "
        "offset-aware RFC 3339 datetime.",
    )


def _upper_bound(what: str, example: str) -> TemporalBoundField:
    """Exclusive end of a half-open window (ADR 003); no end-of-day adjustment."""
    return TemporalBoundField(
        required=False,
        help_text=f"Exclusive upper bound on {what}: YYYY-MM-DD (midnight in the server time zone) or an "
        f"offset-aware RFC 3339 datetime. To include 2-8 Dec, send {example}_after=2026-12-02 and "
        f"{example}_before=2026-12-09.",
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
            name="created_after",
            field=_lower_bound("the creation time"),
            lookup="created_at__gte",
            kind="range",
            label="Created After",
        ),
        Filter(
            name="created_before",
            field=_upper_bound("the creation time", "created"),
            lookup="created_at__lt",
            kind="range",
            label="Created Before",
        ),
        Filter(
            name="resolution_due_after",
            field=_lower_bound("the resolution due time"),
            lookup="resolution_due_at__gte",
            kind="range",
            label="Resolution Due After",
        ),
        Filter(
            name="resolution_due_before",
            field=_upper_bound("the resolution due time", "resolution_due"),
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
            name="updated_after",
            field=_lower_bound("the last update time"),
            lookup="updated_at__gte",
            kind="range",
            label="Updated After",
        ),
        Filter(
            name="updated_before",
            field=_upper_bound("the last update time", "updated"),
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
        ("created_after", "created_before"),
        ("updated_after", "updated_before"),
        ("resolution_due_after", "resolution_due_before"),
    ],
)

_TicketListFields = type(
    "_TicketListFields",
    (PageNumberQuerySerializer,),
    TICKET_FILTERS.serializer("TicketListFilters")._declared_fields,
)


class TicketListQuerySerializer(TemporalRangeQueryMixin, _TicketListFields):  # type: ignore[misc,valid-type]
    """Ticket list query: each date pair is a half-open window [after, before) (ADR 003)."""

    # The mixin checks one declared pair; the other two are checked the same way below.
    temporal_range_fields = ("created_after", "created_before")
    other_range_fields = (
        ("updated_after", "updated_before"),
        ("resolution_due_after", "resolution_due_before"),
    )

    def to_internal_value(self, data: Any) -> dict[str, Any]:
        # DRF skips a blank optional query value; QRY-4 makes it a 400, as the mixin does for its own pair.
        blank = {}
        if hasattr(data, "getlist"):
            blank = {
                key: [serializers.ErrorDetail("This field may not be blank.", code="blank")]
                for pair in self.other_range_fields
                for key in pair
                if data.getlist(key) == [""]
            }
        try:
            attrs = super().to_internal_value(data)
        except serializers.ValidationError as exc:
            if blank and isinstance(exc.detail, dict):
                raise serializers.ValidationError({**exc.detail, **blank}) from exc
            raise
        if blank:
            raise serializers.ValidationError(blank)
        return attrs

    def validate(self, attrs: dict[str, Any]) -> dict[str, Any]:
        attrs = super().validate(attrs)
        errors = {}
        for lower_name, upper_name in self.other_range_fields:
            lower, upper = attrs.get(lower_name), attrs.get(upper_name)
            if lower is not None and upper is not None and lower >= upper:
                errors[upper_name] = [
                    serializers.ErrorDetail(f"Must be later than {lower_name}.", code="invalid_range")
                ]
        if errors:
            raise serializers.ValidationError(errors)
        return attrs


__all__ = ["TICKET_FILTERS", "TicketListQuerySerializer"]
