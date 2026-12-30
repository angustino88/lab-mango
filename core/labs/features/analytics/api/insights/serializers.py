"""Existing insight request and response contracts."""

from datetime import timedelta
from typing import Any

from drf_spectacular.utils import extend_schema_field
from rest_framework import serializers

from core.common.api.temporal_query import TemporalBoundField, TemporalRangeQueryMixin
from core.labs.features.base.serializers import NamedReferenceSerializer

from ...queries import MAX_OFFICIAL_HOURS_WINDOW_DAYS


class ReportPeriodSerializer(serializers.Serializer):
    """NAM-9 ``period`` group read from the row's ``period_start`` / ``period_end``."""

    starts_at = serializers.DateTimeField(source="period_start")
    ends_at = serializers.DateTimeField(source="period_end")


_BOUND_FORMAT = (
    "Accepts strict YYYY-MM-DD (midnight in Django TIME_ZONE) or an offset-aware RFC3339 datetime "
    "(YYYY-MM-DDTHH:MM:SS[.fraction](Z|+HH:MM))."
)


class InsightRangeQuerySerializer(TemporalRangeQueryMixin, serializers.Serializer):
    """Required report window ``[ends_at_gte, starts_at_lt)``. Unknown keys are rejected by the view.

    Bookings and sessions count when they overlap the window; their time is clipped to it.
    """

    temporal_range_fields = ("ends_at_gte", "starts_at_lt")

    ends_at_gte = TemporalBoundField(
        required=True,
        help_text=(
            "Window start (included): counts bookings, sessions and equipment states whose end is at or after "
            f"this instant (ends_at >= value). {_BOUND_FORMAT}"
        ),
    )
    starts_at_lt = TemporalBoundField(
        required=True,
        help_text=(
            "Window end (excluded): counts bookings, sessions and equipment states whose start is before this "
            f"instant (starts_at < value). Must be later than ends_at_gte. {_BOUND_FORMAT}"
        ),
    )


class OfficialHoursWindowMixin:
    """Bound the window of a report that counts official working hours; add it before the range serializer."""

    def validate(self, attrs: dict[str, Any]) -> dict[str, Any]:
        attrs = super().validate(attrs)  # type: ignore[misc]
        if attrs["starts_at_lt"] - attrs["ends_at_gte"] > timedelta(days=MAX_OFFICIAL_HOURS_WINDOW_DAYS):
            message = f"The window may cover at most {MAX_OFFICIAL_HOURS_WINDOW_DAYS} days."
            raise serializers.ValidationError(
                {"starts_at_lt": [serializers.ErrorDetail(message, code="invalid_range")]}
            )
        return attrs


class BookedVsUsedQuerySerializer(OfficialHoursWindowMixin, InsightRangeQuerySerializer):
    """The report window, at most ``MAX_OFFICIAL_HOURS_WINDOW_DAYS`` long."""

    ends_at_gte = TemporalBoundField(
        required=True,
        help_text=(
            "Window start (included): counts bookings and sessions whose end is at or after this instant "
            f"(ends_at >= value). {_BOUND_FORMAT}"
        ),
    )
    starts_at_lt = TemporalBoundField(
        required=True,
        help_text=(
            "Window end (excluded): counts bookings and sessions whose start is before this instant "
            f"(starts_at < value). Must be later than ends_at_gte, by at most {MAX_OFFICIAL_HOURS_WINDOW_DAYS} days. "
            f"{_BOUND_FORMAT}"
        ),
    )


class CountTrendMetricSerializer(serializers.Serializer):
    count = serializers.IntegerField()
    previous_count = serializers.IntegerField()
    trend_percent = serializers.IntegerField()


class ActiveBenchesMetricSerializer(serializers.Serializer):
    count = serializers.IntegerField()


class DashboardSummarySerializer(serializers.Serializer):
    generated_at = serializers.DateTimeField()
    period = ReportPeriodSerializer(source="*")
    bookings = CountTrendMetricSerializer()
    facility_visits = CountTrendMetricSerializer()
    active_benches = ActiveBenchesMetricSerializer()


class BookedVsUsedBenchSerializer(serializers.Serializer):
    bench = serializers.SerializerMethodField()  # REL-14
    booked_hours = serializers.FloatField()

    @extend_schema_field(NamedReferenceSerializer)
    def get_bench(self, row) -> dict:
        return {"id": row["bench_id"], "name": row["bench_name"]}


class BookedVsUsedSerializer(serializers.Serializer):
    period = ReportPeriodSerializer(source="*")
    total_booked_hours = serializers.FloatField()
    total_used_hours = serializers.FloatField()
    used_to_booked_ratio = serializers.FloatField(allow_null=True)
    official_working_hours = serializers.FloatField()
    benches = BookedVsUsedBenchSerializer(many=True)


class EquipmentAvailabilityItemSerializer(serializers.Serializer):
    equipment = serializers.SerializerMethodField()  # REL-14
    uptime_percent = serializers.FloatField()
    unavailable_hours = serializers.FloatField()
    outage_count = serializers.IntegerField()
    current_status = serializers.CharField()

    @extend_schema_field(NamedReferenceSerializer)
    def get_equipment(self, row) -> dict:
        return {"id": row["equipment_id"], "name": row["equipment_name"]}


class EquipmentAvailabilitySerializer(serializers.Serializer):
    period = ReportPeriodSerializer(source="*")
    equipment_count = serializers.IntegerField()
    average_uptime_percent = serializers.FloatField(allow_null=True)
    items = EquipmentAvailabilityItemSerializer(many=True)
