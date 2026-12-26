"""Explicit bench booking transport fields; all writes go through commands."""

from drf_spectacular.utils import extend_schema_field
from rest_framework import serializers

from core.common.api.filtering import CSVField, PositiveIDField, QueryDateTimeField, StrictBooleanField
from core.common.api.options import OptionsQueryMixin
from core.common.api.pagination import PageNumberQuerySerializer
from core.common.api.search import SearchQueryMixin
from core.common.api.summary_serializers import UserReferenceSerializer, embedded_resource
from core.common.api.temporal_query import TemporalBoundField, TemporalRangeQueryMixin
from core.labs.features.base.serializers import (
    AppModelSerializer,
    ChoiceReferenceSerializer,
    NamedReferenceSerializer,
    UIDNamedReferenceSerializer,
    to_choice_reference,
)
from core.labs.features.bench_bookings.application import BookingPeriod
from core.labs.features.bench_bookings.queries.availability import MAX_WINDOW as MAX_AVAILABILITY_WINDOW
from core.labs.features.bench_bookings.queries.bench_downtimes import MAX_BENCHES as MAX_DOWNTIME_BENCHES
from core.labs.features.bench_bookings.queries.bench_downtimes import MAX_WINDOW as MAX_DOWNTIME_WINDOW
from core.labs.features.bench_bookings.queries.bench_downtimes import SCOPE_CHOICES as DOWNTIME_SCOPE_CHOICES
from core.labs.features.bench_bookings.queries.slot_watches import slot_availability
from core.labs.models import (
    BenchBooking,
    BenchSlotWatch,
    BookingApprovalStatus,
    BookingStatus,
    DowntimeBookingAccess,
    DowntimeReason,
    LabProject,
    ResourceCondition,
    SlotWatchStatus,
)
from core.labs.models.booking import MAX_INTERVAL_WEEKS, MAX_SERIES_OCCURRENCES
from core.users.public import LabsPermission, has_permission

_ORDERING_HELP = (
    "Use unique comma-separated fields from starts_at, ends_at, created_at, id; "
    "prefix a field with '-' for descending."
)


class BenchBookingCreateSerializer(serializers.Serializer):
    bench_id = serializers.IntegerField(min_value=1)
    starts_at = serializers.DateTimeField()
    ends_at = serializers.DateTimeField()
    reason = serializers.CharField(allow_blank=False, trim_whitespace=True)
    project_id = serializers.IntegerField(min_value=1)


class BenchBookingUpdateSerializer(serializers.Serializer):
    """Partial update payload; the command enforces which fields may change in each state."""

    bench_id = serializers.IntegerField(min_value=1, required=False)
    starts_at = serializers.DateTimeField(required=False)
    ends_at = serializers.DateTimeField(required=False)
    reason = serializers.CharField(required=False, allow_blank=True)
    project_id = serializers.IntegerField(min_value=1, required=False, allow_null=True)
    status = serializers.CharField(read_only=True)


class BenchBookingCancelActionSerializer(serializers.Serializer):
    reason = serializers.CharField(required=False, allow_blank=True, default="Cancelled by user")


class BenchBookingRejectActionSerializer(serializers.Serializer):
    reason = serializers.CharField(
        required=True,
        allow_blank=False,
        trim_whitespace=True,
        max_length=500,
    )


class BenchBookingSerializer(AppModelSerializer):
    creator = UserReferenceSerializer(read_only=True, allow_null=True)
    bench = UIDNamedReferenceSerializer(read_only=True)
    project = NamedReferenceSerializer(read_only=True, allow_null=True)
    status = serializers.SerializerMethodField(read_only=True)
    approval_status = serializers.SerializerMethodField(read_only=True)

    class Meta:
        model = BenchBooking
        fields = (
            "id",
            "booking_code",
            "creator",
            "bench",
            "starts_at",
            "ends_at",
            "completed_at",
            "status",
            "approval_status",
            "project",
            "reason",
            "series",
            "created_at",
            "updated_at",
        )
        read_only_fields = fields
        extra_kwargs = {"series": {"help_text": "Id of the recurring series this booking belongs to, or null."}}

    def to_representation(self, instance):
        """The booking code is a login credential for the agent: only its creator and coordinators see it.

        Without a request in the context (internal projection) the row is returned unchanged.
        """
        data = super().to_representation(instance)
        request = self.context.get("request")
        actor = getattr(request, "user", None)
        if request is not None and not (
            getattr(actor, "is_authenticated", False)
            and (instance.creator_id == actor.pk or has_permission(actor, LabsPermission.BENCH_BOOKING_MANAGE_ANY))
        ):
            data["booking_code"] = ""
        return data

    @extend_schema_field(ChoiceReferenceSerializer)
    def get_status(self, obj) -> dict[str, str] | None:
        return to_choice_reference(getattr(obj, "status", None), BookingStatus.choices)

    @extend_schema_field(ChoiceReferenceSerializer)
    def get_approval_status(self, obj) -> dict[str, str] | None:
        return to_choice_reference(getattr(obj, "approval_status", None))


class BenchBookingListQuerySerializer(TemporalRangeQueryMixin, PageNumberQuerySerializer):
    """Allowlisted list filters and ordering, including strict calendar-window bounds."""

    temporal_range_fields = ("ends_at_gte", "starts_at_lt")

    view_side = serializers.ChoiceField(choices=("my_booking", "booking_calendar"), required=False)
    creator_id = serializers.IntegerField(required=False, min_value=1)
    bench_id = serializers.IntegerField(required=False, min_value=1)
    project_id = serializers.IntegerField(required=False, min_value=1)
    status = serializers.CharField(required=False)
    approval_status = serializers.CharField(required=False)
    booking_code = serializers.CharField(required=False)
    q = serializers.CharField(required=False)
    ordering = serializers.CharField(
        required=False,
        allow_blank=False,
        trim_whitespace=False,
        help_text=(
            "Comma-separated ordering fields: starts_at, ends_at, created_at, id; prefix with '-' for descending. "
            "Defaults to -starts_at,-id. An id tie-breaker is added when omitted."
        ),
    )
    ends_at_gte = TemporalBoundField(
        required=False,
        help_text=(
            "Bookings whose end is at or after this instant (ends_at >= value, included). Accepts strict "
            "YYYY-MM-DD (midnight in Django TIME_ZONE) or an offset-aware RFC3339 datetime "
            "(YYYY-MM-DDTHH:MM:SS[.fraction](Z|±HH:MM))."
        ),
    )
    starts_at_lt = TemporalBoundField(
        required=False,
        help_text=(
            "Bookings whose start is before this instant (starts_at < value, excluded). Accepts strict "
            "YYYY-MM-DD (midnight in Django TIME_ZONE) or an offset-aware RFC3339 datetime "
            "(YYYY-MM-DDTHH:MM:SS[.fraction](Z|±HH:MM)). Together with ends_at_gte this lists the bookings "
            "overlapping a window: for November 2–8, use ends_at_gte=2026-11-02 and starts_at_lt=2026-11-09."
        ),
    )

    def to_internal_value(self, data):
        """Reject duplicate singleton keys before QueryDict's last-value coercion."""
        if hasattr(data, "getlist"):
            duplicate_keys = [key for key in data if len(data.getlist(key)) > 1]
            if duplicate_keys:
                raise serializers.ValidationError(
                    {
                        key: serializers.ErrorDetail("This parameter must not be repeated.", code="invalid_query")
                        for key in duplicate_keys
                    }
                )
            # DRF drops blank optional values from form-style input, which would make
            # ``?ordering=`` silently fall back to the default order.
            if data.get("ordering") == "":
                raise serializers.ValidationError(
                    {"ordering": serializers.ErrorDetail(_ORDERING_HELP, code="invalid_query")}
                )
        return super().to_internal_value(data)

    def validate_ordering(self, value):
        allowed = {"starts_at", "ends_at", "created_at", "id"}
        fields = value.split(",")
        normalized = [field[1:] if field.startswith("-") else field for field in fields]
        if any(not field or field != field.strip() or field not in allowed for field in normalized) or len(
            set(normalized)
        ) != len(normalized):
            raise serializers.ValidationError(_ORDERING_HELP, code="invalid_query")
        return fields


class LabProjectQuerySerializer(SearchQueryMixin, PageNumberQuerySerializer):
    search_target = "search"
    # default=None: query strings are HTML input, where an absent boolean would otherwise become False.
    is_active = serializers.BooleanField(required=False, allow_null=True, default=None, source="active")


class LabProjectOptionsQuerySerializer(OptionsQueryMixin):
    active_on = serializers.DateField(required=False, help_text="Date within project start_date and end_date.")


class LabProjectSerializer(serializers.ModelSerializer):
    name = serializers.CharField(source="project_name", read_only=True)
    is_active = serializers.BooleanField(source="active", read_only=True)
    start_date = serializers.DateField(source="starts_on", read_only=True, allow_null=True)
    end_date = serializers.DateField(source="ends_on", read_only=True, allow_null=True)

    class Meta:
        model = LabProject
        fields = ("id", "name", "code", "is_active", "start_date", "end_date")
        read_only_fields = fields
        ref_name = "LabProject"


class BenchBookingCheckPeriodSerializer(serializers.Serializer):
    starts_at = serializers.DateTimeField()
    ends_at = serializers.DateTimeField()


class BenchBookingCheckRequestSerializer(serializers.Serializer):
    """The create body, or a change to ``booking_id``. Omitted fields of a change keep the booking's values.

    ``reason`` is accepted so the create body can be sent unchanged; it is not checked here.
    """

    booking_id = serializers.IntegerField(min_value=1, required=False)
    bench_id = serializers.IntegerField(min_value=1, required=False)
    starts_at = serializers.DateTimeField(required=False)
    ends_at = serializers.DateTimeField(required=False)
    project_id = serializers.IntegerField(min_value=1, required=False)
    reason = serializers.CharField(required=False, allow_blank=True)
    occurrences = serializers.ListField(
        child=BenchBookingCheckPeriodSerializer(),
        required=False,
        min_length=1,
        max_length=10,
        help_text="A series for a new booking: up to 10 periods, checked one by one. Replaces starts_at/ends_at.",
    )
    suggest_alternatives = serializers.BooleanField(
        required=False,
        default=False,
        help_text="For a period that is not bookable: up to two other benches of the same type, then this bench's "
        "next free slot of the same length within a day.",
    )

    def validate(self, attrs):
        if "booking_id" not in attrs and "bench_id" not in attrs:
            raise serializers.ValidationError({"bench_id": "This field is required."})
        return attrs

    def to_command_kwargs(self) -> dict:
        data = dict(self.validated_data)
        data.pop("reason", None)
        data["occurrences"] = tuple(BookingPeriod(**period) for period in data.get("occurrences", ()))
        return data


class BenchBookingProblemSerializer(serializers.Serializer):
    code = serializers.CharField(read_only=True, help_text="Same code the create or update call returns.")
    field = serializers.CharField(read_only=True, allow_null=True)
    message = serializers.CharField(read_only=True)


class BenchBookingAlternativeSerializer(serializers.Serializer):
    bench = UIDNamedReferenceSerializer(read_only=True)
    starts_at = serializers.DateTimeField(read_only=True)
    ends_at = serializers.DateTimeField(read_only=True)


class BenchBookingCheckResultSerializer(serializers.Serializer):
    starts_at = serializers.DateTimeField(read_only=True)
    ends_at = serializers.DateTimeField(read_only=True)
    is_bookable = serializers.BooleanField(read_only=True)
    approval_status = serializers.SerializerMethodField(
        help_text="Approval the booking would have after the write; null when the period is invalid."
    )
    problems = BenchBookingProblemSerializer(many=True, read_only=True)
    alternatives = BenchBookingAlternativeSerializer(
        many=True, read_only=True, help_text="Empty unless suggest_alternatives was sent. Free now, not held."
    )

    @extend_schema_field(ChoiceReferenceSerializer(allow_null=True))
    def get_approval_status(self, obj) -> dict[str, str] | None:
        return to_choice_reference(obj.approval_status, BookingApprovalStatus.choices)


class BenchBookingCheckSerializer(serializers.Serializer):
    """Advice for now: create and update check again under their locks."""

    results = BenchBookingCheckResultSerializer(many=True, read_only=True)
    can_book_all = serializers.BooleanField(read_only=True, help_text="Whether every period is bookable now.")


class BenchSlotWatchPolicySerializer(serializers.Serializer):
    is_enabled = serializers.BooleanField(read_only=True)
    lead_minutes = serializers.IntegerField(read_only=True)
    max_active = serializers.IntegerField(read_only=True)


class BenchBookingPolicySerializer(serializers.Serializer):
    """The booking rules for the caller. ``max_horizon_days`` null means no limit."""

    time_zone = serializers.CharField(read_only=True)
    min_duration_minutes = serializers.IntegerField(read_only=True)
    start_grace_minutes = serializers.IntegerField(read_only=True)
    approval_required_above_minutes = serializers.IntegerField(read_only=True)
    max_horizon_days = serializers.IntegerField(read_only=True, allow_null=True)
    max_active_bookings = serializers.IntegerField(
        read_only=True, allow_null=True, help_text="Upcoming or running bookings you may hold; null means no limit."
    )
    max_hours_per_week = serializers.IntegerField(
        read_only=True, allow_null=True, help_text="Booked hours per calendar week; null means no limit."
    )
    has_bench_type_limits = serializers.BooleanField(
        read_only=True, help_text="Some bench types have their own limits; the check action reports them per bench."
    )
    is_computing_required = serializers.BooleanField(read_only=True)
    can_book_during_operator_downtime = serializers.BooleanField(read_only=True)
    can_manage_others_bookings = serializers.BooleanField(read_only=True)
    can_approve = serializers.BooleanField(read_only=True)
    slot_watch = BenchSlotWatchPolicySerializer(read_only=True)


class BenchAvailabilityQuerySerializer(serializers.Serializer):
    starts_at = QueryDateTimeField(help_text="Window start, RFC 3339 with offset.")
    ends_at = QueryDateTimeField(help_text="Window end (exclusive). The window is at most 14 days.")
    bench_id = CSVField(PositiveIDField(), max_items=20, required=False, help_text="Only these benches.")
    type_id = CSVField(PositiveIDField(), required=False)
    bench_group_id = CSVField(PositiveIDField(), required=False)
    setup_location_id = CSVField(PositiveIDField(), required=False, help_text="Station ids.")
    has_computing = StrictBooleanField(required=False)
    q = serializers.CharField(required=False, min_length=1, max_length=100, help_text="Bench name or SKU.")
    mode = serializers.ChoiceField(
        choices=(("fully_free", "Free for the whole window"), ("any_free", "Some free time in the window")),
        required=False,
        default="fully_free",
    )
    free_minutes_min = serializers.IntegerField(
        required=False,
        min_value=10,
        max_value=20160,
        help_text="With mode=any_free: the shortest useful free period in minutes (included).",
    )
    limit = serializers.IntegerField(required=False, min_value=1, max_value=20, default=10)

    def validate(self, attrs):
        if attrs["ends_at"] <= attrs["starts_at"]:
            raise serializers.ValidationError({"ends_at": "The window must end after it starts."}, code="invalid")
        if attrs["ends_at"] - attrs["starts_at"] > MAX_AVAILABILITY_WINDOW:
            raise serializers.ValidationError({"ends_at": "The window is at most 14 days."}, code="invalid")
        if "free_minutes_min" in attrs and attrs["mode"] != "any_free":
            raise serializers.ValidationError({"free_minutes_min": "Use with mode=any_free."}, code="invalid")
        return attrs

    @staticmethod
    def to_query_kwargs(validated_data) -> dict:
        data = dict(validated_data)
        mode = data.pop("mode")
        renamed = {"bench_id": "bench_ids", "type_id": "type_ids", "bench_group_id": "bench_group_ids"}
        kwargs = {renamed.get(key, key): value for key, value in data.items() if key != "setup_location_id"}
        kwargs["setup_location_ids"] = data.get("setup_location_id", ())
        kwargs["only_fully_free"] = mode == "fully_free"
        return kwargs


class AvailabilityPeriodSerializer(serializers.Serializer):
    starts_at = serializers.DateTimeField(read_only=True)
    ends_at = serializers.DateTimeField(read_only=True)


class AvailabilityBusyPeriodSerializer(AvailabilityPeriodSerializer):
    reason = serializers.SerializerMethodField(help_text="booking or downtime. Holders are never shown.")

    @extend_schema_field(ChoiceReferenceSerializer)
    def get_reason(self, obj) -> dict[str, str] | None:
        return to_choice_reference(obj.reason, (("booking", "Booked"), ("downtime", "Downtime")))


class BenchAvailabilitySerializer(serializers.Serializer):
    bench = UIDNamedReferenceSerializer(read_only=True)
    station = UIDNamedReferenceSerializer(read_only=True, allow_null=True)
    room = UIDNamedReferenceSerializer(read_only=True, allow_null=True)
    type = NamedReferenceSerializer(read_only=True, allow_null=True)
    has_computing = serializers.BooleanField(read_only=True)
    is_fully_free = serializers.BooleanField(read_only=True)
    is_favorite = serializers.BooleanField(read_only=True)
    next_free_at = serializers.DateTimeField(read_only=True, allow_null=True)
    free_periods = AvailabilityPeriodSerializer(many=True, read_only=True)
    busy_periods = AvailabilityBusyPeriodSerializer(many=True, read_only=True)


class BenchAvailabilityResultSerializer(serializers.Serializer):
    """Ranked: fully free first, then favorites, then the longest free period."""

    window_starts_at = serializers.DateTimeField(read_only=True)
    window_ends_at = serializers.DateTimeField(read_only=True)
    is_truncated = serializers.BooleanField(read_only=True, help_text="More benches matched than were returned.")
    benches = BenchAvailabilitySerializer(many=True, read_only=True)


class BenchDowntimeQuerySerializer(serializers.Serializer):
    bench_id = CSVField(
        PositiveIDField(),
        max_items=MAX_DOWNTIME_BENCHES,
        help_text=f"The benches to look at: comma-separated ids, at most {MAX_DOWNTIME_BENCHES}.",
    )
    starts_at = QueryDateTimeField(help_text="Window start, RFC 3339 with offset.")
    ends_at = QueryDateTimeField(
        help_text=f"Window end (exclusive). The window is at most {MAX_DOWNTIME_WINDOW.days} days."
    )

    def validate(self, attrs):
        if attrs["ends_at"] <= attrs["starts_at"]:
            raise serializers.ValidationError({"ends_at": "The window must end after it starts."}, code="invalid")
        if attrs["ends_at"] - attrs["starts_at"] > MAX_DOWNTIME_WINDOW:
            raise serializers.ValidationError(
                {"ends_at": f"The window is at most {MAX_DOWNTIME_WINDOW.days} days."}, code="invalid"
            )
        return attrs

    @staticmethod
    def to_query_kwargs(validated_data) -> dict:
        return {
            "bench_ids": validated_data["bench_id"],
            "starts_at": validated_data["starts_at"],
            "ends_at": validated_data["ends_at"],
        }


@embedded_resource
class BenchDowntimeSerializer(serializers.Serializer):
    """One downtime window as a person booking a bench may see it: never its notes or who recorded it."""

    id = serializers.IntegerField(read_only=True)
    bench_ids = serializers.ListField(
        child=serializers.IntegerField(), read_only=True, help_text="The asked benches this window covers."
    )
    scope = serializers.SerializerMethodField(help_text="What is down: the bench itself, its station or its room.")
    condition = serializers.SerializerMethodField()
    reason = serializers.SerializerMethodField()
    booking_access = serializers.SerializerMethodField(help_text="Who may still book the benches in the window.")
    starts_at = serializers.DateTimeField(read_only=True)
    ends_at = serializers.DateTimeField(read_only=True, allow_null=True, help_text="Null while the end is not known.")

    @extend_schema_field(ChoiceReferenceSerializer)
    def get_scope(self, obj) -> dict[str, str] | None:
        return to_choice_reference(obj.scope, DOWNTIME_SCOPE_CHOICES)

    @extend_schema_field(ChoiceReferenceSerializer)
    def get_condition(self, obj) -> dict[str, str] | None:
        return to_choice_reference(obj.condition, ResourceCondition.choices)

    @extend_schema_field(ChoiceReferenceSerializer)
    def get_reason(self, obj) -> dict[str, str] | None:
        return to_choice_reference(obj.reason, DowntimeReason.choices)

    @extend_schema_field(ChoiceReferenceSerializer)
    def get_booking_access(self, obj) -> dict[str, str] | None:
        return to_choice_reference(obj.booking_access, DowntimeBookingAccess.choices)


class BenchDowntimeResultSerializer(serializers.Serializer):
    window_starts_at = serializers.DateTimeField(read_only=True)
    window_ends_at = serializers.DateTimeField(read_only=True)
    is_truncated = serializers.BooleanField(read_only=True, help_text="More windows matched than were returned.")
    downtimes = BenchDowntimeSerializer(many=True, read_only=True)


class BenchSlotWatchCreateSerializer(serializers.Serializer):
    """Watch one bench for free time inside [starts_at, ends_at). Notify-only; nothing is held.

    Delivery channels are decided by the server (web always; email and Teams when enabled and reachable).
    """

    bench_id = serializers.IntegerField(min_value=1)
    starts_at = serializers.DateTimeField()
    ends_at = serializers.DateTimeField()

    def to_command_kwargs(self) -> dict:
        data = self.validated_data
        return {"bench_id": data["bench_id"], "range_start": data["starts_at"], "range_end": data["ends_at"]}


class BenchSlotWatchListQuerySerializer(PageNumberQuerySerializer):
    status = serializers.ChoiceField(choices=SlotWatchStatus.choices, required=False)
    updated_at_gte = TemporalBoundField(
        mode="datetime",
        required=False,
        help_text=(
            "Only alerts changed at or after this time (updated_at >= value, included), e.g. recently notified "
            "follows (status=fulfilled)."
        ),
    )


class SlotBusyPeriodSerializer(serializers.Serializer):
    starts_at = serializers.DateTimeField()
    ends_at = serializers.DateTimeField()
    is_mine = serializers.BooleanField(help_text="The viewer's own booking. Other bookings are anonymous.")


class SlotAvailabilitySerializer(serializers.Serializer):
    """Live view of the watched time: who-free (anonymous) busy blocks, next free gap, and demand."""

    window_starts_at = serializers.DateTimeField()
    window_ends_at = serializers.DateTimeField()
    busy_periods = SlotBusyPeriodSerializer(many=True)
    next_free_starts_at = serializers.DateTimeField(allow_null=True)
    next_free_ends_at = serializers.DateTimeField(allow_null=True)
    watcher_count = serializers.IntegerField(help_text="Other users with an active alert on this bench and time.")


class BenchSlotWatchSerializer(AppModelSerializer):
    bench = UIDNamedReferenceSerializer(read_only=True)
    starts_at = serializers.DateTimeField(source="range_start", read_only=True)
    ends_at = serializers.DateTimeField(source="range_end", read_only=True)
    availability = serializers.SerializerMethodField(
        help_text="For active alerts: busy blocks, next free time and how many others are watching."
    )
    followed_booking_id = serializers.IntegerField(
        source="target_booking_id",
        read_only=True,
        allow_null=True,
        help_text="Set when this alert follows one booking: you get one alert when it ends, whichever way.",
    )
    status = serializers.SerializerMethodField()

    class Meta:
        model = BenchSlotWatch
        ref_name = "BenchSlotWatch"
        fields = (
            "id",
            "bench",
            "starts_at",
            "ends_at",
            "followed_booking_id",
            "availability",
            "status",
            "created_at",
            "updated_at",
        )
        read_only_fields = fields

    @extend_schema_field(ChoiceReferenceSerializer)
    def get_status(self, obj: BenchSlotWatch) -> dict[str, str] | None:
        return to_choice_reference(obj.status, SlotWatchStatus.choices)

    @extend_schema_field(SlotAvailabilitySerializer(allow_null=True))
    def get_availability(self, obj: BenchSlotWatch) -> dict | None:
        availability = slot_availability(obj)
        return SlotAvailabilitySerializer(availability).data if availability else None


class BenchBookingSeriesRuleSerializer(serializers.Serializer):
    """A weekly rule in the server time zone (see ``/bench-bookings/policy`` ``time_zone``)."""

    bench_id = serializers.IntegerField(min_value=1)
    project_id = serializers.IntegerField(min_value=1)
    reason = serializers.CharField(allow_blank=False, trim_whitespace=True)
    weekdays = serializers.ListField(
        child=serializers.IntegerField(min_value=1, max_value=7),
        min_length=1,
        max_length=7,
        help_text="ISO weekdays: 1 = Monday ... 7 = Sunday.",
    )
    interval_weeks = serializers.IntegerField(
        min_value=1, max_value=MAX_INTERVAL_WEEKS, default=1, help_text="1 = every week, 2 = every other week."
    )
    start_date = serializers.DateField(source="starts_on", help_text="First date the series may start on.")
    start_time = serializers.TimeField(help_text="Local start time of every occurrence.")
    end_time = serializers.TimeField(help_text="Local end time, the same day.")
    end_date = serializers.DateField(
        source="ends_on", required=False, help_text="Last date (inclusive). Give this or count."
    )
    count = serializers.IntegerField(
        min_value=1, max_value=MAX_SERIES_OCCURRENCES, required=False, help_text="Number of occurrences."
    )

    def validate(self, attrs):
        if attrs.get("ends_on") is None and attrs.get("count") is None:
            raise serializers.ValidationError({"end_date": "Give an end date or a number of occurrences."})
        return attrs


class BenchBookingSeriesCreateSerializer(BenchBookingSeriesRuleSerializer):
    skip_unavailable = serializers.BooleanField(
        default=False,
        help_text="Book only the free occurrences. Without it, any occurrence that cannot be booked refuses the "
        "whole series (409 series_not_bookable) and nothing is stored.",
    )


class BenchBookingSeriesCheckSerializer(serializers.Serializer):
    """Advice for now: create checks again under the bench lock."""

    results = BenchBookingCheckResultSerializer(many=True, read_only=True, source="check.results")
    can_book_all = serializers.BooleanField(read_only=True)


class BenchBookingSeriesSkipSerializer(serializers.Serializer):
    starts_at = serializers.DateTimeField(read_only=True)
    ends_at = serializers.DateTimeField(read_only=True)
    problems = BenchBookingProblemSerializer(many=True, read_only=True)


@embedded_resource
class BenchBookingSeriesOccurrenceSerializer(BenchBookingSerializer):
    """A booking owned by the series (REL-15): the same fields as a bench booking."""


class BenchBookingSeriesSerializer(serializers.Serializer):
    id = serializers.IntegerField(read_only=True, source="series.pk")
    creator = UserReferenceSerializer(read_only=True, allow_null=True, source="series.creator")
    bench = UIDNamedReferenceSerializer(read_only=True, source="series.bench")
    project = NamedReferenceSerializer(read_only=True, allow_null=True, source="series.project")
    reason = serializers.CharField(read_only=True, source="series.reason")
    weekdays = serializers.ListField(child=serializers.IntegerField(), read_only=True, source="series.weekdays")
    interval_weeks = serializers.IntegerField(read_only=True, source="series.interval_weeks")
    start_date = serializers.DateField(read_only=True, source="series.starts_on")
    end_date = serializers.DateField(read_only=True, source="series.ends_on")
    start_time = serializers.TimeField(read_only=True, source="series.start_time")
    end_time = serializers.TimeField(read_only=True, source="series.end_time")
    time_zone = serializers.CharField(read_only=True, source="series.time_zone")
    created_at = serializers.DateTimeField(read_only=True, source="series.created")
    occurrences = BenchBookingSeriesOccurrenceSerializer(many=True, read_only=True, source="bookings")
    skipped = BenchBookingSeriesSkipSerializer(
        many=True, read_only=True, help_text="Occurrences left out by skip_unavailable; empty on later reads."
    )


class BenchBookingSeriesCancelSerializer(serializers.Serializer):
    from_booking_id = serializers.IntegerField(
        min_value=1, required=False, help_text="Cancel this occurrence and all later ones. Omit to cancel all."
    )
    reason = serializers.CharField(required=False, allow_blank=True, default="Series cancelled by user")


class BenchBookingSeriesCancelResultSerializer(serializers.Serializer):
    cancelled = BenchBookingSeriesOccurrenceSerializer(many=True, read_only=True)


class BenchBookingCalendarFeedSerializer(serializers.Serializer):
    is_enabled = serializers.BooleanField(read_only=True)
    created_at = serializers.DateTimeField(read_only=True, allow_null=True)
    url = serializers.URLField(
        read_only=True,
        allow_null=True,
        help_text="The secret feed URL; returned only by the reset action. Anyone with it can read your bookings.",
    )
