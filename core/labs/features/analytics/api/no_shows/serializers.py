"""No-show report contracts (P2.3)."""

from rest_framework import serializers

from core.common.api.summary_serializers import UserReferenceSerializer
from core.labs.features.base.serializers import UIDNamedReferenceSerializer

from ..insights.serializers import InsightRangeQuerySerializer, ReportPeriodSerializer

MAX_REPORT_WINDOW_DAYS = 366


class NoShowQuerySerializer(InsightRangeQuerySerializer):
    group_by = serializers.ChoiceField(choices=(("user", "Person"), ("bench", "Bench")), default="user")
    limit = serializers.IntegerField(min_value=1, max_value=200, default=50)

    def validate(self, attrs):
        attrs = super().validate(attrs)
        if (attrs["to_date_time"] - attrs["from_date_time"]).days > MAX_REPORT_WINDOW_DAYS:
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
