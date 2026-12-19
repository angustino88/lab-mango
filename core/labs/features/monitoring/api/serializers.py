"""Serializers for the monitoring event HTTP API."""
from __future__ import annotations

import uuid

from drf_spectacular.utils import extend_schema_field
from rest_framework import serializers

from core.common.api.pagination import PageNumberQuerySerializer
from core.common.api.summary_serializers import choice_field
from core.common.api.temporal_query import TemporalBoundField, TemporalRangeQueryMixin
from core.common.api.wire_names import relation_object
from core.labs.features.base.serializers import NamedReferenceSerializer
from core.labs.models.monitoring.monitoring import MonitoringEventAction


class MonitoringSubjectSerializer(serializers.Serializer):
    """What the agent reported on (STR-1): agent-side identifiers, not API resources (NAM-8)."""

    type = serializers.CharField(source="subject_type", read_only=True, allow_blank=True)
    key = serializers.CharField(source="subject_id", read_only=True, allow_blank=True)
    name = serializers.CharField(source="subject_name", read_only=True, allow_blank=True)


class MonitoringEventSerializer(serializers.Serializer):
    """One event; agent identifiers end in ``_key`` (NAM-8), relations are ``{id, name}`` (REL-3)."""

    id = serializers.IntegerField(read_only=True)
    computer = serializers.SerializerMethodField()
    bench = serializers.SerializerMethodField()
    agent_key = serializers.CharField(source="agent_id", read_only=True)
    agent_version = serializers.CharField(read_only=True, allow_blank=True)
    event_key = serializers.UUIDField(source="event_id", read_only=True)
    reported_at = serializers.DateTimeField(read_only=True)
    occurred_at = serializers.DateTimeField(read_only=True)
    action = choice_field(MonitoringEventAction.choices)
    action_name = serializers.CharField(read_only=True, allow_blank=True)
    subject = MonitoringSubjectSerializer(source="*", read_only=True)
    payload = serializers.JSONField(read_only=True)
    technical_user = serializers.CharField(read_only=True, allow_blank=True, default="")
    remote_user = serializers.CharField(read_only=True, allow_blank=True, default="")
    remote_user_display_name = serializers.CharField(
        source="remote_user_displayname", read_only=True, allow_blank=True, default=""
    )

    @extend_schema_field(NamedReferenceSerializer(allow_null=True))
    def get_computer(self, obj) -> dict | None:
        return relation_object(obj.computer) if obj.computer_id else None

    @extend_schema_field(NamedReferenceSerializer(allow_null=True))
    def get_bench(self, obj) -> dict | None:
        # The selectors prefetch the computer's current assignments; ``obj.bench`` would query per event.
        current = getattr(obj.computer, "current_bench_assignments", None) if obj.computer_id else None
        if current is None:
            return relation_object(obj.bench)
        return relation_object(current[0].bench) if current else None


class MonitoringEventCreateSerializer(serializers.Serializer):
    computer_sku = serializers.CharField(required=False, allow_null=True)
    computer_id = serializers.IntegerField(required=False, allow_null=True)
    action = serializers.ChoiceField(
        choices=MonitoringEventAction.choices,
        required=False,
        default=MonitoringEventAction.HEARTBEAT.value,
    )
    action_name = serializers.CharField(required=False, allow_blank=True, default="")
    subject_type = serializers.CharField(required=False, allow_blank=True, default="")
    subject_id = serializers.CharField(required=False, allow_blank=True, default="")
    subject_name = serializers.CharField(required=False, allow_blank=True, default="")
    payload = serializers.JSONField(required=False, default=dict)
    occurred_at = serializers.DateTimeField(required=False, allow_null=True)
    agent_id = serializers.CharField(required=False, default="agent")
    agent_version = serializers.CharField(required=False, allow_blank=True, default="")
    event_id = serializers.UUIDField(required=False, default=uuid.uuid4)

    def validate_action(self, value: str) -> str:
        # Inventory snapshots come only from the signed device-observation intake, which device connection
        # history trusts; an operator-recorded event cannot claim to be one (audit F-24).
        if value == MonitoringEventAction.INVENTORY_SNAPSHOT:
            raise serializers.ValidationError(
                "Inventory snapshots are reported by the agent's device observations, not recorded here.",
                code="invalid_choice",
            )
        return value

    def validate(self, attrs: dict) -> dict:
        if not attrs.get("computer_sku") and not attrs.get("computer_id"):
            raise serializers.ValidationError("Either computer_sku or computer_id must be provided.")
        return attrs


class MonitoringEventQuerySerializer(TemporalRangeQueryMixin, serializers.Serializer):
    """Event filters. The time window is ``[occurred_at_after, occurred_at_before)`` (QRY-5, ADR 003)."""

    temporal_range_fields = ("occurred_at_after", "occurred_at_before")

    computing_id = serializers.IntegerField(required=False, min_value=1)
    computer_sku = serializers.CharField(required=False)
    action = serializers.CharField(required=False)
    subject_type = serializers.CharField(required=False)
    bench_id = serializers.IntegerField(required=False, min_value=1)
    occurred_at_after = TemporalBoundField(
        mode="datetime", required=False, help_text="Events at or after this time (RFC 3339 with offset)."
    )
    occurred_at_before = TemporalBoundField(
        mode="datetime", required=False, help_text="Events before this time (exclusive, RFC 3339 with offset)."
    )
    from_date = serializers.DateTimeField(
        required=False, help_text="Deprecated, use occurred_at_after. Events at or after this time."
    )
    to_date = serializers.DateTimeField(
        required=False, help_text="Deprecated, use occurred_at_before. Events at or before this time (inclusive)."
    )

    def validate(self, attrs: dict) -> dict:
        attrs = super().validate(attrs)
        errors = {}
        for old, new in (("from_date", "occurred_at_after"), ("to_date", "occurred_at_before")):
            if attrs.get(old) is not None and (attrs.get("occurred_at_after") or attrs.get("occurred_at_before")):
                errors[old] = [serializers.ErrorDetail(f"Use {new} instead; do not mix the two.", code="invalid")]
        if errors:
            raise serializers.ValidationError(errors)
        return attrs


class MonitoringEventListQuerySerializer(PageNumberQuerySerializer, MonitoringEventQuerySerializer):
    """Paging plus the canonical monitoring event list filters."""


__all__ = [
    "MonitoringEventListQuerySerializer",
    "MonitoringEventCreateSerializer",
    "MonitoringEventQuerySerializer",
    "MonitoringEventSerializer",
]
