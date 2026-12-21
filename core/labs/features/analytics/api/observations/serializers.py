"""Existing count and facility-visit contracts."""

from django.utils import timezone
from rest_framework import serializers

from core.common.api.temporal_query import TemporalBoundField, TemporalRangeQueryMixin

from ...public import DEFAULT_DAILY_WINDOW_DAYS, MAX_DAILY_WINDOW_DAYS, resolve_daily_window


class AnalyticsCountTrendSerializer(serializers.Serializer):
    """Aggregate count and week-over-week trend."""

    count = serializers.IntegerField()
    trend = serializers.FloatField()


class AnalyticsAggregatedLogSerializer(serializers.Serializer):
    """Bucket-aggregated historical metrics row."""

    date = serializers.CharField(required=False)
    year = serializers.IntegerField(required=False)
    week = serializers.IntegerField(required=False)
    month = serializers.IntegerField(required=False)
    quarter = serializers.IntegerField(required=False)
    count = serializers.IntegerField()


class UnitQuerySerializer(TemporalRangeQueryMixin, serializers.Serializer):
    """Optional bucketing and local-calendar-day range ``[date_gte, date_lt)`` for the count endpoints (QRY-5)."""

    temporal_range_fields = ("date_gte", "date_lt")

    unit = serializers.ChoiceField(choices=["day", "week", "month", "quarter", "year"], required=False)
    date_gte = TemporalBoundField(
        mode="date",
        required=False,
        help_text=(
            "Buckets whose local day is on or after this day (date >= value, included; YYYY-MM-DD). Requires "
            f"`unit`. For `unit=day` the default is {DEFAULT_DAILY_WINDOW_DAYS} days before `date_lt`."
        ),
    )
    date_lt = TemporalBoundField(
        mode="date",
        required=False,
        help_text=(
            "Buckets whose local day is before this day (date < value, excluded; YYYY-MM-DD). Requires `unit`. "
            "For `unit=day` the default is tomorrow, so today is included; a range covers at most "
            f"{MAX_DAILY_WINDOW_DAYS} days. For November 2-8, send date_gte=2026-11-02 and date_lt=2026-11-09."
        ),
    )

    def validate(self, attrs):
        date_gte, date_lt = attrs.get("date_gte"), attrs.get("date_lt")
        if "unit" not in attrs:
            if date_gte is not None or date_lt is not None:
                raise serializers.ValidationError({"unit": ["This field is required when a date range is given."]})
            return attrs
        attrs = super().validate(attrs)  # the mixin rejects an equal or reversed date_gte / date_lt pair
        if attrs["unit"] == "day":
            try:
                resolve_daily_window(date_gte, date_lt, today=timezone.localdate())
            except ValueError as exc:
                raise serializers.ValidationError({"date_lt": [str(exc)]}) from exc
        return attrs


class LabVisitLogCreateSerializer(serializers.Serializer):
    """Input payload for creating a laboratory visit record."""

    facility_identifier = serializers.CharField(required=False, allow_blank=True, default="")
    external_reference = serializers.CharField(required=False, allow_blank=True, default="")


class LabVisitLogResponseSerializer(serializers.Serializer):
    """Response payload for recorded laboratory visits."""

    id = serializers.IntegerField(required=False)
    facility_identifier = serializers.CharField(required=False, allow_blank=True)
    occurred_at = serializers.DateTimeField(required=False)
