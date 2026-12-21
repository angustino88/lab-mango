"""No-show report contracts (P2.3)."""

from rest_framework import serializers

from core.common.api.summary_serializers import UserReferenceSerializer
from core.common.api.temporal_query import TemporalBoundField, TemporalRangeQueryMixin
from core.labs.features.base.serializers import UIDNamedReferenceSerializer

from ..insights.serializers import ReportPeriodSerializer

MAX_REPORT_WINDOW_DAYS = 366


class NoShowQuerySerializer(TemporalRangeQueryMixin, serializers.Serializer):
    temporal_range_fields = ("starts_at_gte", "starts_at_lt")

    starts_at_gte = TemporalBoundField(
        required=True,
        help_text=(
            "Bookings that start at or after this instant (starts_at >= value, included). Accepts strict "
            "YYYY-MM-DD (midnight in Django TIME_ZONE) or an offset-aware RFC3339 datetime."
        ),
    )
    starts_at_lt = TemporalBoundField(
        required=True,
        help_text=(
            "Bookings that start before this instant (starts_at < value, excluded). Must be later than "
            f"starts_at_gte; the window is at most {MAX_REPORT_WINDOW_DAYS} days. Accepts strict YYYY-MM-DD "
            "(midnight in Django TIME_ZONE) or an offset-aware RFC3339 datetime."
        ),
    )
    group_by = serializers.ChoiceField(choices=(("user", "Person"), ("bench", "Bench")), default="user")
    limit = serializers.IntegerField(min_value=1, max_value=200, default=50)

    def validate(self, attrs):
        attrs = super().validate(attrs)
        if (attrs["starts_at_lt"] - attrs["starts_at_gte"]).days > MAX_REPORT_WINDOW_DAYS:
            raise serializers.ValidationError(f"The window is at most {MAX_REPORT_WINDOW_DAYS} days.")
        return attrs


class NoShowRowSerializer(serializers.Serializer):
    user = UserReferenceSerializer(allow_null=True, help_text="Set when group_by=user.")
    bench = UIDNamedReferenceSerializer(allow_null=True, help_text="Set when group_by=bench.")
    bookings = serializers.IntegerField(help_text="Approved bookings that started in the window, not cancelled.")
    no_shows = serializers.IntegerField(help_text="Of those, the ones nobody checked in to (expired).")
    no_show_rate = serializers.FloatField()


class NoShowReportSerializer(serializers.Serializer):
    period = ReportPeriodSerializer(source="*")
    group_by = serializers.CharField()
    total_bookings = serializers.IntegerField()
    total_no_shows = serializers.IntegerField()
    rows = NoShowRowSerializer(many=True)
