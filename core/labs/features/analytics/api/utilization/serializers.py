"""Existing utilization contracts."""

from rest_framework import serializers

from core.common.api.temporal_query import TemporalBoundField

from ...queries import MAX_OFFICIAL_HOURS_WINDOW_DAYS
from ..insights.serializers import _BOUND_FORMAT, InsightRangeQuerySerializer, OfficialHoursWindowMixin


class LabEfficiencySerializer(serializers.Serializer):
    name = serializers.CharField(help_text='The bench, or "No bench" for a computer that stood on none.')
    lab_name = serializers.CharField(help_text="Same value as `name`.")
    computer_name = serializers.CharField(
        help_text="The bench's computers used in official working hours, in name order, separated by commas. For display: "
        "a name can itself hold a comma."
    )
    efficiency = serializers.FloatField(
        help_text="Bench utilization: `duration` divided by the official working hours in the window, 0-1."
    )
    duration = serializers.FloatField(
        help_text="Official working hours in the window (Mon-Fri 09:00-17:00 lab time) with someone logged in on the "
        "bench; sessions that overlap count once. A bench with none has no row."
    )
    booking = serializers.IntegerField(help_text="Different booking codes used on the bench in official working hours.")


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


class TimeframeQuerySerializer(InsightRangeQuerySerializer):
    """The report window ``[ends_at_gte, starts_at_lt)``, parsed by the shared temporal field (QRY-3, QRY-5).

    Sessions, bookings and usage records count when they overlap the window; their time is clipped to it,
    and one with no time inside (it only touches a bound) is left out.
    """

    ends_at_gte = TemporalBoundField(
        required=True,
        help_text=(
            "Window start (included): counts sessions, bookings and usage records whose end is at or after this "
            f"instant (ends_at >= value); only their time inside the window counts, and one that only touches "
            f"this bound has none and is left out. {_BOUND_FORMAT}"
        ),
    )
    starts_at_lt = TemporalBoundField(
        required=True,
        help_text=(
            "Window end (excluded): counts sessions, bookings and usage records whose start is before this "
            f"instant (starts_at < value). Must be later than ends_at_gte. {_BOUND_FORMAT}"
        ),
    )


class DateRangeAnalysisQuerySerializer(TimeframeQuerySerializer):
    order = serializers.ChoiceField(choices=["asc", "desc"], required=False, default="desc")
    top = serializers.IntegerField(required=False, min_value=1)


class LabEfficiencyQuerySerializer(OfficialHoursWindowMixin, DateRangeAnalysisQuerySerializer):
    """The report window, at most ``MAX_OFFICIAL_HOURS_WINDOW_DAYS`` long."""

    ends_at_gte = TemporalBoundField(
        required=True,
        help_text=(
            "Window start (included): counts sessions whose end is at or after this instant (ends_at >= value); "
            "only their time inside the window and inside official working hours counts, and one with none is left "
            f"out. {_BOUND_FORMAT}"
        ),
    )
    starts_at_lt = TemporalBoundField(
        required=True,
        help_text=(
            "Window end (excluded): counts sessions whose start is before this instant (starts_at < value). "
            f"Must be later than ends_at_gte, by at most {MAX_OFFICIAL_HOURS_WINDOW_DAYS} days. {_BOUND_FORMAT}"
        ),
    )
