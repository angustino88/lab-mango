"""Serializers for the leaderboard feature domain."""

from __future__ import annotations

from drf_api_contracts import PaginatedResponseEnvelopeSerializer, ResponseEnvelopeSerializer
from rest_framework import serializers

from core.common.api.filtering import StrictBooleanField
from core.common.api.summary_serializers import choice_field
from core.common.api.temporal_query import TemporalBoundField, TemporalRangeQueryMixin

from ..queries.assessment import AssessmentKpi, AssessmentRating, KpiStatus
from ..queries.scorecard import AccessLocation, KpiUnit


class DashboardLabItemSerializer(serializers.Serializer):
    """Item representation in dashboard laboratory listing."""

    id = serializers.IntegerField()
    name = serializers.CharField()
    sku = serializers.CharField(required=False)
    status = serializers.CharField(required=False, default="available")


class DashboardUnpaginatedResponseSerializer(ResponseEnvelopeSerializer):
    """Unpaginated envelope for dashboard laboratory listings."""

    data = DashboardLabItemSerializer(many=True)


class DashboardPaginatedResponseSerializer(PaginatedResponseEnvelopeSerializer):
    """Paginated envelope for dashboard laboratory listings."""

    data = DashboardLabItemSerializer(many=True)


class LeaderboardPersonaSerializer(serializers.Serializer):
    """Ranking metrics and performance breakdown for individual users."""

    id = serializers.IntegerField()
    username = serializers.CharField()
    display_name = serializers.CharField(allow_blank=True, default="")
    avatar = serializers.CharField(allow_null=True, required=False)
    score = serializers.IntegerField(
        allow_null=True,
        help_text="Scorecard score 0-100 (unweighted average attainment of the headline KPIs); the ranking "
        "order. Null with too little evidence in the period.",
    )
    session_hours = serializers.FloatField(
        help_text="Elapsed time of the member's valid remote sessions, concurrent sessions counted once."
    )
    session_hours_target = serializers.FloatField(
        allow_null=True, help_text="Session Hours target of the period (configured, else the lab median)."
    )
    booking_attendance = serializers.FloatField(
        allow_null=True,
        help_text="Finished bookings with session time inside the slot against finished bookings, 0-1; "
        "null without finished bookings.",
    )
    resolved_bookings = serializers.IntegerField(help_text="Finished bookings (slot over or completed).")
    attended_bookings = serializers.IntegerField(help_text="Finished bookings used inside the slot.")
    released_hours = serializers.FloatField(help_text="Booked hours released early by completing the booking.")
    # Main known origin of the sessions (office or home), else unknown.
    access_location = choice_field(AccessLocation.choices)
    office_session_rate = serializers.FloatField(
        allow_null=True,
        help_text="Remote from Office: sessions from a named office computer against all sessions, 0-1.",
    )
    home_session_rate = serializers.FloatField(
        allow_null=True,
        help_text="Remote from Home: sessions whose client name is an unresolved VPN address (10.x) against all sessions, 0-1.",
    )
    unknown_location_rate = serializers.FloatField(
        allow_null=True, help_text="Sessions of unknown origin against all sessions, 0-1."
    )
    extended_hours_rate = serializers.FloatField(required=False, default=0.0)
    active_rate = serializers.FloatField(
        allow_null=True,
        required=False,
        help_text="Active time against total session time, 0-1; null without sessions.",
    )
    ad_hoc_rate = serializers.FloatField(
        allow_null=True,
        required=False,
        help_text="Sessions without a verified booking against all sessions, 0-1; null without sessions.",
    )
    booking_utilization = serializers.FloatField(
        allow_null=True,
        required=False,
        help_text="Booked time actually used against booked time, 0-1; null without bookings.",
    )
    slot_adherence = serializers.FloatField(
        allow_null=True,
        required=False,
        help_text="Session time inside the booked slot against all time of booked sessions, 0-1; null when no booking was attended.",
    )
    no_show_bookings = serializers.IntegerField(required=False, default=0, help_text="Bookings with no session.")
    early_release_rate = serializers.FloatField(
        allow_null=True,
        required=False,
        help_text="Unused booked time after the last session that was released by completing the booking early, "
        "against all such unused time, 0-1; null when no booking had unused time left.",
    )
    idle_reserved_minutes = serializers.FloatField(
        required=False,
        default=0.0,
        help_text="Booked minutes left after the last session that stayed reserved (not released).",
    )
    last_remote_at = serializers.DateTimeField(source="last_remote", allow_null=True, required=False)
    labs_accessed = serializers.IntegerField(required=False, default=0)
    total_bookings = serializers.IntegerField(required=False, default=0)
    total_sessions = serializers.IntegerField()
    total_usage_minutes = serializers.FloatField(required=False, default=0.0)
    active_usage_minutes = serializers.FloatField(required=False, default=0.0, help_text="Active minutes in sessions.")
    avg_session_minutes = serializers.FloatField(required=False, default=0.0)
    longest_session_minutes = serializers.FloatField(required=False, default=0.0)
    top_projects = serializers.ListField(child=serializers.CharField(), required=False, default=list)


class LeaderboardLabSerializer(serializers.Serializer):
    """Utilization rankings for laboratories and benches."""

    id = serializers.IntegerField()
    name = serializers.CharField()
    score = serializers.IntegerField(
        allow_null=True,
        help_text="Scorecard score 0-100 (unweighted average attainment of the headline KPIs); the ranking "
        "order. Null with too little evidence in the period.",
    )
    session_hours = serializers.FloatField(
        help_text="Session time on the bench; concurrent sessions by different members each count."
    )
    session_hours_target = serializers.FloatField(
        allow_null=True, help_text="Session Hours target of the period (configured, else the lab median)."
    )
    availability = serializers.FloatField(
        allow_null=True, help_text="Share of the period without recorded bench downtime, 0-1."
    )
    reserved_unused_rate = serializers.FloatField(
        allow_null=True,
        help_text="Booked hours held but not used (no-shows and unreleased time) against held hours, 0-1; "
        "null without bookings.",
    )
    reserved_unused_minutes = serializers.FloatField(help_text="Held booking minutes without a session.")
    held_minutes = serializers.FloatField(help_text="Minutes the bookings held the bench, up to completion.")
    nominal_minutes = serializers.FloatField(help_text="8 hours per weekday of the period.")
    available_minutes = serializers.FloatField(help_text="Nominal minutes less the downtime share.")
    resolved_bookings = serializers.IntegerField(required=False, default=0)
    booking_attendance = serializers.FloatField(allow_null=True, required=False)
    total_sessions = serializers.IntegerField()
    active_users = serializers.IntegerField(required=False, default=0)
    last_remote_at = serializers.DateTimeField(source="last_remote", allow_null=True, required=False)
    total_usage_minutes = serializers.FloatField(required=False, default=0.0, help_text="Active minutes on the bench.")
    utilization_rate = serializers.FloatField(
        allow_null=True,
        help_text="Official working time (Mon-Fri 09:00-17:00 lab time) with at least one session, concurrent sessions "
        "once, against available minutes, 0-1.",
    )
    booking_fill = serializers.FloatField(
        allow_null=True, help_text="Booking Occupancy: held booking minutes against available minutes, 0-1."
    )
    total_bookings = serializers.IntegerField(required=False, default=0)
    no_show_bookings = serializers.IntegerField(required=False, default=0, help_text="Bookings with no session.")
    early_release_rate = serializers.FloatField(
        allow_null=True,
        required=False,
        help_text="Unused booked time after the last session that was released by completing the booking early, "
        "against all such unused time, 0-1; null when no booking had unused time left.",
    )
    idle_reserved_minutes = serializers.FloatField(
        required=False,
        default=0.0,
        help_text="Booked minutes left after the last session that stayed reserved (not released).",
    )
    booking_utilization = serializers.FloatField(
        allow_null=True,
        required=False,
        help_text="Booked time actually used against booked time, 0-1; null without bookings.",
    )
    downtime_minutes = serializers.FloatField(help_text="Recorded bench downtime in the period.")
    top_projects = serializers.ListField(child=serializers.CharField(), required=False, default=list)


class LabProfileSerializer(serializers.Serializer):
    """Laboratory bench profile metrics and usage statistics."""

    id = serializers.IntegerField()
    name = serializers.CharField()
    sku = serializers.CharField(required=False)
    total_sessions = serializers.IntegerField()
    active_users = serializers.IntegerField()
    top_projects = serializers.ListField(child=serializers.CharField(), required=False, default=list)


class UserProfileSerializer(serializers.Serializer):
    """User profile overview and ranking metrics."""

    id = serializers.IntegerField()
    username = serializers.CharField()
    display_name = serializers.CharField(allow_blank=True, default="")
    total_sessions = serializers.IntegerField()
    score = serializers.IntegerField(
        allow_null=True, help_text="Scorecard score 0-100; null with too little evidence."
    )
    top_projects = serializers.ListField(child=serializers.CharField(), required=False, default=list)


class AssessmentPeriodSerializer(serializers.Serializer):
    starts_at = serializers.DateTimeField(help_text="Start of the period (included).")
    ends_at = serializers.DateTimeField(help_text="End of the period (excluded).")

    class Meta:
        ref_name = "LeaderboardAssessmentPeriod"


class AssessmentKpiResultSerializer(serializers.Serializer):
    """One scorecard line: the KPI against its target, with the previous period for the trend."""

    kpi = choice_field(AssessmentKpi.choices)
    # ratio: value and target are 0-1; hours: they are hours.
    unit = choice_field(KpiUnit.choices)
    value = serializers.FloatField(allow_null=True, help_text="In the unit; null when the KPI does not apply.")
    previous_value = serializers.FloatField(allow_null=True, help_text="Same KPI in the previous period; null with all_time=true.")
    target = serializers.FloatField(
        allow_null=True, help_text="Target in the unit; a ceiling when is_higher_better is false."
    )
    attainment = serializers.FloatField(allow_null=True, help_text="Progress to the target, 0-1, as scored.")
    is_higher_better = serializers.BooleanField()
    weight = serializers.IntegerField(help_text="Weight in the overall score (all headline KPIs weigh 1).")
    status = choice_field(KpiStatus.choices)

    class Meta:
        ref_name = "LeaderboardAssessmentKpi"


class AssessmentStrengthSerializer(serializers.Serializer):
    kpi = choice_field(AssessmentKpi.choices)
    text = serializers.CharField()

    class Meta:
        ref_name = "LeaderboardAssessmentStrength"


class AssessmentDevelopmentAreaSerializer(serializers.Serializer):
    kpi = choice_field(AssessmentKpi.choices)
    severity = choice_field(KpiStatus.choices)
    text = serializers.CharField(help_text="The finding, with the figure behind it.")
    recommendation = serializers.CharField(help_text="The recommended action.")

    class Meta:
        ref_name = "LeaderboardAssessmentDevelopmentArea"


class AssessmentSerializer(serializers.Serializer):
    """KPI assessment of a user or bench. Lab coordinators and administrators only."""

    period = AssessmentPeriodSerializer()
    previous_period = AssessmentPeriodSerializer(
        help_text=(
            "The equal-length period before `period`. Not evaluated with all_time=true: "
            "`previous_score` and every `previous_value` are then null."
        )
    )
    rating = choice_field(AssessmentRating.choices)
    score = serializers.IntegerField(allow_null=True, help_text="KPI score 0-100; null with too little data.")
    previous_score = serializers.IntegerField(allow_null=True, help_text="Score of the previous period.")
    summary = serializers.CharField()
    total_sessions = serializers.IntegerField()
    total_bookings = serializers.IntegerField()
    kpis = AssessmentKpiResultSerializer(many=True)
    strengths = AssessmentStrengthSerializer(many=True)
    development_areas = AssessmentDevelopmentAreaSerializer(many=True)

    class Meta:
        ref_name = "LeaderboardAssessment"


class WeeklyUsageSlotSerializer(serializers.Serializer):
    """Weekly utilization heatmap slot."""

    day = serializers.IntegerField()
    hour = serializers.IntegerField()
    usage = serializers.FloatField()


class DashboardSummaryDataSerializer(serializers.Serializer):
    """High-level asset count and status distribution summary."""

    total = serializers.IntegerField()
    status = serializers.DictField(child=serializers.IntegerField())


# --- Query Serializers ---


class LeaderboardDateRangeQuerySerializer(TemporalRangeQueryMixin, serializers.Serializer):
    """KPI window ``[date_gte, date_lt)`` in server-time-zone days; default: the last 30 days, at most 1830 days.

    ``all_time=true`` asks for everything recorded instead, so it takes no bounds.
    """

    temporal_range_fields = ("date_gte", "date_lt")

    date_gte = TemporalBoundField(
        mode="date",
        required=False,
        help_text=(
            "Window start: midnight at the start of this day (included; YYYY-MM-DD, server time zone). "
            "Default: 30 days ago. The window covers at most 1830 days."
        ),
    )
    date_lt = TemporalBoundField(
        mode="date",
        required=False,
        help_text=(
            "Window end: midnight at the start of this day (excluded; YYYY-MM-DD, server time zone). "
            "Default: now. For April 6-10, send date_gte=2026-04-06&date_lt=2026-04-11."
        ),
    )
    all_time = StrictBooleanField(
        required=False,
        help_text=(
            "true: from the day of the lab's first recorded session until now, at most 1830 days. "
            "The last 30 days when no session is recorded. Not together with date_gte or date_lt."
        ),
    )

    def validate(self, attrs):
        attrs = super().validate(attrs)
        if attrs.get("all_time") and ("date_gte" in attrs or "date_lt" in attrs):
            raise serializers.ValidationError({"all_time": "Use without date_gte and date_lt."}, code="invalid")
        return attrs


class LeaderboardExportQuerySerializer(LeaderboardDateRangeQuerySerializer):
    type = serializers.ChoiceField(choices=["persona", "lab"], default="persona")


__all__ = [
    "DashboardSummaryDataSerializer",
    "LabProfileSerializer",
    "LeaderboardDateRangeQuerySerializer",
    "LeaderboardExportQuerySerializer",
    "LeaderboardLabSerializer",
    "LeaderboardPersonaSerializer",
    "UserProfileSerializer",
    "WeeklyUsageSlotSerializer",
]
