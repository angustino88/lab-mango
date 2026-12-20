"""Existing utilization contracts."""

from rest_framework import serializers

# The report window is [ends_at_gte, starts_at_lt). A session, booking or usage observation is counted when
# it overlaps the window: its end is at or after ends_at_gte and its start is before starts_at_lt.
_ENDS_AT_GTE_HELP = (
    "Window start (included). Counts sessions, bookings and usage records whose end is at or after this "
    "instant (ends_at >= value). ISO 8601 datetime."
)
_STARTS_AT_LT_HELP = (
    "Window end (excluded). Counts sessions, bookings and usage records whose start is before this "
    "instant (starts_at < value). ISO 8601 datetime. For November 2-8, send ends_at_gte=2026-11-02T00:00:00Z "
    "and starts_at_lt=2026-11-09T00:00:00Z."
)


class LabEfficiencySerializer(serializers.Serializer):
    name = serializers.CharField()
    lab_name = serializers.CharField()
    computer_name = serializers.CharField()
    efficiency = serializers.FloatField()
    duration = serializers.FloatField()
    booking = serializers.IntegerField()


class ProjectUsageSerializer(serializers.Serializer):
    project_name = serializers.CharField()
    usage = serializers.FloatField()


class UserLabUsageSerializer(serializers.Serializer):
    remote_user = serializers.CharField()
    usage = serializers.FloatField()
    remote_user_displayname = serializers.CharField(required=False)


class UserBookingEfficiencySerializer(serializers.Serializer):
    remote_user = serializers.CharField()
    efficiency = serializers.FloatField()
    remote_user_displayname = serializers.CharField(required=False)


class LabUsageTimeframeSerializer(serializers.Serializer):
    timeslot = serializers.CharField()
    usage = serializers.FloatField()


class DateRangeAnalysisQuerySerializer(serializers.Serializer):
    ends_at_gte = serializers.CharField(required=True, help_text=_ENDS_AT_GTE_HELP)
    starts_at_lt = serializers.CharField(required=True, help_text=_STARTS_AT_LT_HELP)

    order = serializers.CharField(required=False, default="desc")
    top = serializers.IntegerField(required=False, min_value=1)


class TimeframeQuerySerializer(serializers.Serializer):
    ends_at_gte = serializers.CharField(required=True, help_text=_ENDS_AT_GTE_HELP)
    starts_at_lt = serializers.CharField(required=True, help_text=_STARTS_AT_LT_HELP)

