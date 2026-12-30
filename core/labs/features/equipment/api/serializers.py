from django.utils import timezone
from drf_spectacular.utils import extend_schema_field, extend_schema_serializer
from rest_framework import serializers

from core.common.api.options import OptionsQueryMixin
from core.common.api.pagination import PageNumberQuerySerializer
from core.common.api.summary_serializers import (
    ChoiceSerializer,
    StatusSummarySerializer,
    UserReferenceSerializer,
    choice_field,
    embedded_resource,
    to_choice,
)
from core.common.api.temporal_query import TemporalBoundField, TemporalRangeQueryMixin
from core.common.notifications.contracts import DeliveryState
from core.labs.features.base.last_audit import LastAuditField
from core.labs.features.base.resource_images import ResourceImageURLField
from core.labs.features.base.serializers import (
    AppModelSerializer,
    ChoiceReferenceSerializer,
    MoneySerializer,
    NamedReferenceSerializer,
    ResourceWriteSerializerMixin,
    UIDNamedReferenceSerializer,
    to_choice_reference,
    to_money,
)
from core.labs.features.equipment.api.capabilities import category_capabilities
from core.labs.models import (
    BookingStatus,
    DowntimeReason,
    Equipment,
    EquipmentBooking,
    EquipmentCalibrationStatus,
    EquipmentCategory,
    EquipmentCondition,
    EquipmentDisplayStatus,
    EquipmentKind,
    EquipmentLifecycleState,
    EquipmentLoan,
    EquipmentManufacturer,
    EquipmentProductModel,
    EquipmentType,
    LoanCloseReason,
    ProductModelSpecification,
    SpecificationDefinition,
)
from core.labs.models.resource.base.resource import Department, Group
from core.labs.models.resource.equipment.assignment import (
    LOCATION_NOTE_MAX_LENGTH,
    STORAGE_COMPARTMENT_MAX_LENGTH,
    EquipmentAssignment,
    RackFace,
    RackMountType,
    RackSide,
)

REMINDER_STATE_CHOICES = [(state.value, state.value.capitalize()) for state in DeliveryState]


@extend_schema_serializer(component_name="EquipmentInventoryStatusSummary")
class EquipmentStatusSummarySerializer(StatusSummarySerializer):
    """Latest equipment lifecycle state, distinct from live activity."""


class ComputingActivitySummarySerializer(StatusSummarySerializer):
    """Stored live activity, including assets without telemetry as unknown."""


PLACEMENT_TARGET_CHOICES = [("bench", "Bench"), ("station", "Station"), ("room", "Room"), ("note", "Note")]


@embedded_resource
class EquipmentPlacementSerializer(serializers.Serializer):
    """Where a unit is now (REL-15): exactly one of bench, station, room, or only ``location_note``."""

    id = serializers.IntegerField(read_only=True)
    target_type = serializers.SerializerMethodField(
        help_text="Which target is set; ``note`` means an untracked place described by location_note.",
    )
    bench = UIDNamedReferenceSerializer(read_only=True, allow_null=True)
    station = UIDNamedReferenceSerializer(read_only=True, allow_null=True)
    room = UIDNamedReferenceSerializer(read_only=True, allow_null=True)
    location_note = serializers.CharField(read_only=True)
    role = serializers.CharField(read_only=True)
    position = serializers.IntegerField(read_only=True)
    storage_compartment = serializers.CharField(
        read_only=True,
        allow_blank=True,
        help_text="Compartment ID (drawer, shelf, locker, tray) within a storage station.",
    )
    rack_unit = serializers.IntegerField(read_only=True, allow_null=True, help_text="Lowest rack unit (1 = bottom).")
    rack_unit_height = serializers.IntegerField(read_only=True, allow_null=True)
    rack_face = choice_field(RackFace.choices, allow_null=True)
    mount_type = choice_field(RackMountType.choices, source="rack_mount_type", allow_null=True)
    zero_u_side = choice_field(RackSide.choices, source="rack_zero_u_side", allow_null=True)
    depth_mm = serializers.IntegerField(
        source="rack_depth_mm", read_only=True, allow_null=True, help_text="Depth from the mounting face."
    )
    shelf_offset_mm = serializers.IntegerField(
        source="rack_shelf_offset_mm", read_only=True, allow_null=True,
        help_text="For a unit on a shelf: how far behind the mounting face its front sits.",
    )
    placed_at = serializers.DateTimeField(source="assigned_at", read_only=True)

    class Meta:
        ref_name = "EquipmentPlacement"

    @extend_schema_field(ChoiceSerializer)
    def get_target_type(self, obj) -> dict[str, str] | None:
        value = obj["target_type"] if isinstance(obj, dict) else obj.target_type
        return to_choice(value, PLACEMENT_TARGET_CHOICES)


@embedded_resource
class EquipmentLoanSerializer(serializers.Serializer):
    """One loan line (REL-15): who holds an item and until when. ``is_overdue`` is open and past ``due_at``."""

    id = serializers.IntegerField(read_only=True)
    batch_id = serializers.IntegerField(read_only=True)  # REL-16: the slip has no name; read it by id
    equipment = UIDNamedReferenceSerializer(read_only=True)
    borrower = UserReferenceSerializer(source="batch.borrower", read_only=True, allow_null=True)
    borrower_name = serializers.CharField(source="batch.borrower_label", read_only=True)
    borrower_contact = serializers.CharField(source="batch.borrower_contact", read_only=True)
    purpose = serializers.CharField(source="batch.purpose", read_only=True)
    booking_id = serializers.IntegerField(read_only=True, allow_null=True)
    handed_over_at = serializers.DateTimeField(read_only=True)
    due_at = serializers.DateTimeField(read_only=True)
    is_overdue = serializers.SerializerMethodField()
    condition_out = serializers.CharField(read_only=True)
    returned_at = serializers.DateTimeField(read_only=True, allow_null=True)
    condition_in = serializers.CharField(read_only=True)
    close_reason = choice_field(LoanCloseReason.choices, allow_null=True)

    class Meta:
        ref_name = "EquipmentLoan"

    def get_is_overdue(self, obj) -> bool:
        return obj.returned_at is None and obj.due_at < timezone.now()


class EquipmentStatusChangeSerializer(serializers.Serializer):
    """One change of ``display_status``. ``previous_display_status`` is null for the creation row.

    ``details`` depends on what caused the change: lifecycle facts (``receiving_organisation``,
    ``transfer_date``), a loan (``loan_id``, ``borrower_name``, ``due_at`` or ``close_reason``), or a
    bench (``bench``: ``{id, name}``).
    """

    display_status = serializers.SerializerMethodField()
    previous_display_status = serializers.SerializerMethodField()
    occurred_at = serializers.DateTimeField(read_only=True)
    actor = UserReferenceSerializer(read_only=True, allow_null=True)
    reason = serializers.CharField(read_only=True)
    details = serializers.DictField(read_only=True)

    class Meta:
        ref_name = "EquipmentStatusChange"

    @extend_schema_field(ChoiceReferenceSerializer)
    def get_display_status(self, obj) -> dict[str, str] | None:
        return to_choice_reference(obj.display_status, EquipmentDisplayStatus.choices)

    @extend_schema_field(ChoiceReferenceSerializer(allow_null=True))
    def get_previous_display_status(self, obj) -> dict[str, str] | None:
        return to_choice_reference(obj.previous_display_status, EquipmentDisplayStatus.choices)


@embedded_resource
class EquipmentReservationSerializer(serializers.Serializer):
    """One reservation line (REL-15): an item kept for a borrower over a window."""

    id = serializers.IntegerField(read_only=True)
    booking_code = serializers.CharField(read_only=True)
    batch_id = serializers.IntegerField(read_only=True, allow_null=True)
    equipment = UIDNamedReferenceSerializer(read_only=True)
    borrower_name = serializers.SerializerMethodField()
    starts_at = serializers.DateTimeField(read_only=True)
    ends_at = serializers.DateTimeField(read_only=True)
    status = choice_field(BookingStatus.choices)
    cancellation_reason = serializers.CharField(read_only=True)

    class Meta:
        ref_name = "EquipmentReservation"

    def get_borrower_name(self, obj) -> str:
        return obj.batch.borrower_label if obj.batch_id else ""


class EquipmentLoanReminderSerializer(serializers.Serializer):
    """One overdue reminder email of a slip: slot 0 at the due time, then daily up to slot 7."""

    slot = serializers.IntegerField(read_only=True)
    state = choice_field(REMINDER_STATE_CHOICES)
    recipient_email = serializers.EmailField(read_only=True)
    created_at = serializers.DateTimeField(read_only=True)
    finished_at = serializers.DateTimeField(read_only=True, allow_null=True)

    class Meta:
        ref_name = "EquipmentLoanReminder"


class EquipmentLoanBatchSerializer(serializers.Serializer):
    """The loan slip: one borrower and purpose, with every item handed over on it."""

    id = serializers.IntegerField(read_only=True)
    borrower = UserReferenceSerializer(read_only=True, allow_null=True)
    borrower_name = serializers.CharField(source="borrower_label", read_only=True)
    borrower_contact = serializers.CharField(read_only=True)
    purpose = serializers.CharField(read_only=True)
    created_at = serializers.DateTimeField(source="created", read_only=True)
    open_count = serializers.SerializerMethodField()
    loans = serializers.SerializerMethodField()
    reservations = serializers.SerializerMethodField()
    reminders = EquipmentLoanReminderSerializer(many=True, read_only=True)

    class Meta:
        ref_name = "EquipmentLoanBatch"

    def get_open_count(self, obj) -> int:
        return sum(1 for loan in obj.loans.all() if loan.returned_at is None)

    @extend_schema_field(EquipmentLoanSerializer(many=True))
    def get_loans(self, obj) -> list:
        lines = []
        for loan in obj.loans.all():
            loan.batch = obj  # reuse the loaded slip; no query per line
            lines.append(EquipmentLoanSerializer(loan, context=self.context).data)
        return lines

    @extend_schema_field(EquipmentReservationSerializer(many=True))
    def get_reservations(self, obj) -> list:
        lines = []
        for booking in obj.reservations.all():
            booking.batch = obj
            lines.append(EquipmentReservationSerializer(booking, context=self.context).data)
        return lines


class BorrowerInputMixin(serializers.Serializer):
    """The borrower is a user account or, without one, a name; plus why the equipment is needed."""

    borrower_id = serializers.IntegerField(min_value=1, required=False, allow_null=True, default=None)
    borrower_name = serializers.CharField(max_length=255, required=False, allow_blank=True, default="")
    borrower_contact = serializers.CharField(
        max_length=255,
        required=False,
        allow_blank=True,
        default="",
        help_text="Email or phone; for borrowers without an account.",
    )
    purpose = serializers.CharField(max_length=2000, required=False, allow_blank=True, default="")

    def validate(self, attrs):
        attrs = super().validate(attrs)
        if attrs.get("borrower_id") is None and not attrs.get("borrower_name", "").strip():
            raise serializers.ValidationError({"borrower_name": "Provide a borrower: borrower_id or borrower_name."})
        return attrs


class EquipmentHandOverSerializer(ResourceWriteSerializerMixin, BorrowerInputMixin):
    due_at = serializers.DateTimeField(help_text="When the equipment must be back; in the future.")
    condition_out = serializers.CharField(max_length=255, required=False, allow_blank=True, default="")


class LoanItemOutSerializer(serializers.Serializer):
    equipment_id = serializers.IntegerField(min_value=1)
    condition_out = serializers.CharField(max_length=255, required=False, allow_blank=True, default="")


class EquipmentLendBatchSerializer(ResourceWriteSerializerMixin, BorrowerInputMixin):
    """Hand several items to one borrower. All or nothing."""

    equipment_ids = serializers.ListField(child=serializers.IntegerField(min_value=1), min_length=1, max_length=50)
    due_at = serializers.DateTimeField(help_text="When the equipment must be back; in the future.")
    items = LoanItemOutSerializer(
        many=True, required=False, default=list, help_text="Optional per-item condition notes."
    )


class EquipmentReturnSerializer(ResourceWriteSerializerMixin, serializers.Serializer):
    """Close the loan, recording the condition it came back in; optionally where the equipment now is."""

    condition_in = serializers.CharField(
        max_length=255,
        required=False,
        allow_blank=True,
        default="",
        help_text="What is wrong with it; required when condition is in_maintenance or out_of_service.",
    )
    condition = serializers.ChoiceField(
        choices=EquipmentCondition.choices,
        help_text="The condition it came back in. in_maintenance or out_of_service takes it out of use now.",
    )
    cancel_conflicting_bookings = serializers.BooleanField(
        required=False,
        default=False,
        help_text="Returned not working: cancel the reservations the downtime overlaps (409 lists them otherwise).",
    )
    bench_id = serializers.IntegerField(min_value=1, required=False, allow_null=True, default=None)
    station_id = serializers.IntegerField(min_value=1, required=False, allow_null=True, default=None)
    room_id = serializers.IntegerField(min_value=1, required=False, allow_null=True, default=None)
    location_note = serializers.CharField(
        max_length=LOCATION_NOTE_MAX_LENGTH, required=False, allow_blank=True, default=""
    )

    def validate(self, attrs):
        attrs = super().validate(attrs)
        if attrs["condition"] != EquipmentCondition.OPERATIONAL and not attrs.get("condition_in", "").strip():
            raise serializers.ValidationError({"condition_in": "Say what is wrong with it."})
        return attrs


class LoanItemInSerializer(EquipmentReturnSerializer):
    equipment_id = serializers.IntegerField(min_value=1)


class EquipmentReturnBatchSerializer(ResourceWriteSerializerMixin, serializers.Serializer):
    """Take several items back; any subset of what is out. All or nothing."""

    items = serializers.ListField(child=LoanItemInSerializer(), min_length=1, max_length=50)


class EquipmentReserveSerializer(ResourceWriteSerializerMixin, BorrowerInputMixin):
    """Reserve several items for one borrower and window. All or nothing."""

    equipment_ids = serializers.ListField(child=serializers.IntegerField(min_value=1), min_length=1, max_length=50)
    starts_at = serializers.DateTimeField()
    ends_at = serializers.DateTimeField()

    def validate(self, attrs):
        attrs = super().validate(attrs)
        if attrs["ends_at"] <= attrs["starts_at"]:
            raise serializers.ValidationError({"ends_at": "The end must be after the start."})
        return attrs


class EquipmentReservationUpdateSerializer(ResourceWriteSerializerMixin, serializers.Serializer):
    """JSON Merge Patch of a reservation slip (NUL-5): a field left out stays as it is.

    ``starts_at`` and ``ends_at`` move the window of the reserved lines and cannot be cleared.
    ``equipment_ids`` is the full set of reserved items afterwards: items not in it are dropped, new ones
    are added (equipment audit A-13).
    """

    starts_at = serializers.DateTimeField(required=False)
    ends_at = serializers.DateTimeField(required=False)
    equipment_ids = serializers.ListField(
        child=serializers.IntegerField(min_value=1),
        required=False,
        min_length=1,
        max_length=50,
        help_text="Every item the slip keeps reserved after the change; to drop all, cancel the slip.",
    )


class EquipmentReservationCancelSerializer(ResourceWriteSerializerMixin, serializers.Serializer):
    reason = serializers.CharField(max_length=2000)
    equipment_ids = serializers.ListField(
        child=serializers.IntegerField(min_value=1),
        required=False,
        max_length=50,
        default=list,
        help_text="Cancel only these items; all reserved items when empty.",
    )


class EquipmentForceDeleteSerializer(ResourceWriteSerializerMixin, serializers.Serializer):
    reason = serializers.CharField(
        min_length=3,
        max_length=500,
        trim_whitespace=True,
        help_text="Operator reason for force-deleting this equipment and releasing active dependents.",
    )
    confirm = serializers.BooleanField(
        help_text="Must be true to confirm force deletion.",
    )

    def validate_confirm(self, value: bool) -> bool:
        if value is not True:
            raise serializers.ValidationError("Explicit confirmation is required to force-delete equipment.")
        return value


class EquipmentForceDeleteReleasedSerializer(serializers.Serializer):
    bench_assignments = serializers.IntegerField(min_value=0, read_only=True)
    loans = serializers.IntegerField(min_value=0, read_only=True)
    license_assignments = serializers.IntegerField(min_value=0, read_only=True)
    bookings = serializers.IntegerField(min_value=0, read_only=True)
    connections = serializers.IntegerField(min_value=0, read_only=True)


class EquipmentForceDeleteResultSerializer(serializers.Serializer):
    id = serializers.IntegerField(min_value=1, read_only=True)
    released = EquipmentForceDeleteReleasedSerializer(read_only=True)


class EquipmentReservationHandOverSerializer(ResourceWriteSerializerMixin, serializers.Serializer):
    equipment_ids = serializers.ListField(
        child=serializers.IntegerField(min_value=1),
        required=False,
        max_length=50,
        default=list,
        help_text="Hand over only these items; every open line when empty.",
    )
    items = LoanItemOutSerializer(
        many=True, required=False, default=list, help_text="Optional per-item condition notes."
    )


class EquipmentReservationListQuerySerializer(TemporalRangeQueryMixin, PageNumberQuerySerializer):
    # Overlap window [ends_at_gte, starts_at_lt): two exact column comparisons (QRY-5).
    temporal_range_fields = ("ends_at_gte", "starts_at_lt")

    status = serializers.ChoiceField(
        choices=("reserved", "in_progress", "completed", "cancelled", "expired"),
        required=False,
        default="reserved",
        help_text="Defaults to reserved (the calendar of what is still to come).",
    )
    equipment_id = serializers.IntegerField(required=False, min_value=1)
    batch_id = serializers.IntegerField(required=False, min_value=1)
    ends_at_gte = TemporalBoundField(
        mode="datetime",
        required=False,
        help_text="Only lines ending at or after this instant (included). RFC 3339 datetime with offset.",
    )
    starts_at_lt = TemporalBoundField(
        mode="datetime",
        required=False,
        help_text="Only lines starting before this instant (excluded). RFC 3339 datetime with offset.",
    )
    borrower_name = serializers.CharField(required=False, max_length=255)


class EquipmentExtendLoanSerializer(ResourceWriteSerializerMixin, serializers.Serializer):
    due_at = serializers.DateTimeField()


class EquipmentExtendLoansSerializer(ResourceWriteSerializerMixin, serializers.Serializer):
    """Give ``equipment_ids`` or ``batch_id`` (every open line of that slip)."""

    due_at = serializers.DateTimeField()
    equipment_ids = serializers.ListField(
        child=serializers.IntegerField(min_value=1), required=False, max_length=50, default=list
    )
    batch_id = serializers.IntegerField(min_value=1, required=False, allow_null=True, default=None)


class EquipmentLoanListQuerySerializer(PageNumberQuerySerializer):
    open = serializers.BooleanField(required=False, allow_null=True, default=None)
    overdue = serializers.BooleanField(required=False, allow_null=True, default=None)
    borrower_id = serializers.IntegerField(required=False, min_value=1)
    borrower_name = serializers.CharField(required=False, max_length=255)
    equipment_id = serializers.IntegerField(required=False, min_value=1)
    batch_id = serializers.IntegerField(required=False, min_value=1)


class EquipmentSerializer(AppModelSerializer):
    image_url = ResourceImageURLField()
    last_audit = LastAuditField()
    category = NamedReferenceSerializer(source="kind.category", read_only=True)
    kind = NamedReferenceSerializer(read_only=True)
    type = NamedReferenceSerializer(read_only=True, allow_null=True)
    manufacturer = NamedReferenceSerializer(read_only=True, allow_null=True)
    product_model = NamedReferenceSerializer(read_only=True, allow_null=True)
    owner = UserReferenceSerializer(read_only=True, allow_null=True)
    department = NamedReferenceSerializer(read_only=True, allow_null=True)
    group = NamedReferenceSerializer(read_only=True, allow_null=True)
    last_calibrated_at = serializers.DateTimeField(read_only=True, allow_null=True)
    next_calibration_due_at = serializers.DateTimeField(read_only=True, allow_null=True)
    is_calibration_overdue = serializers.BooleanField(source="calibration_overdue", read_only=True)
    is_calibration_required = serializers.BooleanField(source="calibration_required", read_only=True)
    calibration_interval_months = serializers.IntegerField(
        read_only=True,
        allow_null=True,
        help_text="Months between calibrations; null when calibrated only when needed or not required.",
    )
    calibration_status = serializers.SerializerMethodField(
        read_only=True,
        help_text=(
            "not_required, needed (no calibration on record, or the latest failed), overdue (next due date passed), "
            "due_soon (due within 30 days) or ok. Only overdue limits lending and bench readiness; the rest warn."
        ),
    )
    warranty_end_date = serializers.DateField(source="warranty_until", read_only=True, allow_null=True)
    display_status = serializers.SerializerMethodField(read_only=True)
    lifecycle_state = serializers.SerializerMethodField(read_only=True)
    condition = serializers.SerializerMethodField(read_only=True)
    acquisition_price = serializers.SerializerMethodField(read_only=True)
    placement = serializers.SerializerMethodField(read_only=True)
    loan = serializers.SerializerMethodField(read_only=True)
    reservations = serializers.SerializerMethodField(read_only=True)

    class Meta:
        model = Equipment
        fields = (
            "id",
            "uid",
            "category",
            "kind",
            "type",
            "sku",
            "name",
            "image_url",
            "last_audit",
            "manufacturer",
            "product_model",
            "serial_number",
            "log_label",
            "owner",
            "department",
            "group",
            "placement",
            "loan",
            "reservations",
            "firmware_version",
            "power_draw_w",
            "weight_kg",
            "warranty_end_date",
            "is_calibration_required",
            "calibration_interval_months",
            "last_calibrated_at",
            "next_calibration_due_at",
            "is_calibration_overdue",
            "calibration_status",
            "metadata",
            "replacement_date",
            "display_status",
            "lifecycle_state",
            "condition",
            "acquisition_price",
            "created_at",
            "updated_at",
        )
        read_only_fields = fields

    @extend_schema_field(MoneySerializer(allow_null=True))
    def get_acquisition_price(self, obj):
        amount = getattr(obj, "acquisition_price", None)
        currency = getattr(obj, "acquisition_currency", None)
        return to_money(amount, currency)

    @extend_schema_field(EquipmentPlacementSerializer(allow_null=True))
    def get_placement(self, obj) -> dict | None:
        """Active placement from the list projection's prefetch; ``null`` when the location is unknown."""
        placements = getattr(obj, "active_placements", None)
        if placements is None:  # instance not built by an equipment projection
            placements = list(
                EquipmentAssignment.all_placements.filter(
                    equipment_id=obj.pk, unassigned_at__isnull=True
                ).select_related("bench", "station", "room")
            )
        return EquipmentPlacementSerializer(placements[0], context=self.context).data if placements else None

    @extend_schema_field(EquipmentReservationSerializer(many=True))
    def get_reservations(self, obj) -> list:
        """Reserved windows that have not ended yet, from the projection's prefetch."""
        rows = getattr(obj, "upcoming_reservations", None)
        if rows is None:  # instance not built by an equipment projection
            rows = list(
                EquipmentBooking.objects.filter(equipment_id=obj.pk, status="reserved", ends_at__gt=timezone.now())
                .select_related("batch", "batch__borrower")
                .order_by("starts_at", "pk")
            )
        return [EquipmentReservationSerializer(row, context=self.context).data for row in rows]

    @extend_schema_field(EquipmentLoanSerializer(allow_null=True))
    def get_loan(self, obj) -> dict | None:
        """Open loan from the projection's prefetch; ``null`` when nobody holds the unit."""
        loans = getattr(obj, "active_loans", None)
        if loans is None:  # instance not built by an equipment projection
            loans = list(
                EquipmentLoan.objects.filter(equipment_id=obj.pk, returned_at__isnull=True).select_related(
                    "batch", "batch__borrower", "equipment"
                )
            )
        return EquipmentLoanSerializer(loans[0], context=self.context).data if loans else None

    @extend_schema_field(ChoiceReferenceSerializer(allow_null=True))
    def get_display_status(self, obj) -> dict[str, str] | None:
        """Computed in SQL by the equipment projections; never stored."""
        return to_choice_reference(getattr(obj, "display_status", None), EquipmentDisplayStatus.choices)

    @extend_schema_field(ChoiceReferenceSerializer())
    def get_lifecycle_state(self, obj) -> dict[str, str] | None:
        return to_choice_reference(obj.lifecycle_state, EquipmentLifecycleState.choices)

    @extend_schema_field(ChoiceReferenceSerializer())
    def get_calibration_status(self, obj) -> dict[str, str] | None:
        return to_choice_reference(obj.calibration_status, EquipmentCalibrationStatus.choices)

    @extend_schema_field(ChoiceReferenceSerializer())
    def get_condition(self, obj) -> dict[str, str] | None:
        return to_choice_reference(obj.condition, EquipmentCondition.choices)


class EquipmentCreateSerializer(ResourceWriteSerializerMixin, serializers.ModelSerializer):
    kind_id = serializers.IntegerField(source="kind", min_value=1)
    type_id = serializers.IntegerField(source="type", min_value=1, allow_null=True, required=False)
    manufacturer_id = serializers.IntegerField(source="manufacturer", min_value=1, allow_null=True, required=False)
    product_model_id = serializers.IntegerField(source="product_model", min_value=1, allow_null=True, required=False)
    owner_id = serializers.IntegerField(source="owner", min_value=1, allow_null=True, required=False)
    department_id = serializers.IntegerField(source="department", min_value=1, allow_null=True, required=False)
    group_id = serializers.IntegerField(source="group", min_value=1, allow_null=True, required=False)

    class Meta:
        model = Equipment
        fields = (
            "kind_id",
            "type_id",
            "manufacturer_id",
            "product_model_id",
            "owner_id",
            "department_id",
            "group_id",
            "sku",
            "name",
            "serial_number",
            "log_label",
            "details",
            "metadata",
            "replacement_date",
            "firmware_version",
            "power_draw_w",
            "weight_kg",
            "warranty_until",
            "calibration_required",
            "lifecycle_state",
        )
        extra_kwargs = {"sku": {"validators": []}}


class EquipmentAssignmentSerializer(ResourceWriteSerializerMixin, serializers.Serializer):
    bench_id = serializers.IntegerField(min_value=1)
    role = serializers.CharField(max_length=64, required=False, default="default")
    position = serializers.IntegerField(min_value=0, required=False, default=0)


class EquipmentChangeConditionSerializer(ResourceWriteSerializerMixin, serializers.Serializer):
    condition = serializers.ChoiceField(choices=EquipmentCondition.choices)
    reason = serializers.CharField(
        max_length=500,
        help_text="What is wrong or being serviced; back to operational, what was done. Kept in the downtime record.",
    )
    downtime_reason = serializers.ChoiceField(
        choices=DowntimeReason.choices,
        required=False,
        allow_null=True,
        default=None,
        help_text="Required for in_maintenance and out_of_service.",
    )
    ends_at = serializers.DateTimeField(
        required=False,
        allow_null=True,
        default=None,
        help_text="When the unit is expected back in use; empty while not known.",
    )
    cancel_conflicting_bookings = serializers.BooleanField(
        required=False,
        default=False,
        help_text="Cancel the reservations the downtime overlaps (409 downtime_booking_conflict lists them otherwise).",
    )

    def validate(self, attrs):
        attrs = super().validate(attrs)
        if attrs["condition"] != EquipmentCondition.OPERATIONAL and not attrs.get("downtime_reason"):
            raise serializers.ValidationError(
                {"downtime_reason": "Select why it is out of use (maintenance, fault, calibration, ...)."}
            )
        return attrs


class EquipmentChangeLifecycleSerializer(ResourceWriteSerializerMixin, serializers.Serializer):
    lifecycle_state = serializers.ChoiceField(choices=EquipmentLifecycleState.choices)
    reason = serializers.CharField(
        max_length=500,
        help_text="Why: last seen (lost), how it was found, why it is retired or transferred. Kept in the history.",
    )
    receiving_organisation = serializers.CharField(
        max_length=255,
        required=False,
        allow_blank=True,
        default="",
        help_text="Required when lifecycle_state is transferred_out.",
    )
    transfer_date = serializers.DateField(
        required=False, allow_null=True, default=None, help_text="Defaults to today for transferred_out."
    )


@embedded_resource
class EquipmentCategorySerializer(AppModelSerializer):
    capabilities = serializers.SerializerMethodField()

    class Meta:
        model = EquipmentCategory
        fields = ("id", "key", "name", "definition", "capabilities")

    @extend_schema_field(ChoiceSerializer(many=True))
    def get_capabilities(self, obj) -> list[dict[str, str]]:
        """What units of the category can do, from the category's flags (redesign step 6); ENU-1 items."""
        return [to_choice(value) for value in category_capabilities(obj)]


@embedded_resource
class EquipmentKindSerializer(AppModelSerializer):
    """Bundle item; ``category_id`` points to a category of the same bundle (REL-16)."""

    class Meta:
        model = EquipmentKind
        fields = ("id", "category_id", "name")


@embedded_resource
class EquipmentTypeSerializer(AppModelSerializer):
    """Bundle item; ``kind_id`` points to a kind of the same bundle (REL-16)."""

    class Meta:
        model = EquipmentType
        fields = ("id", "kind_id", "name")


@embedded_resource
class EquipmentManufacturerSerializer(AppModelSerializer):
    class Meta:
        model = EquipmentManufacturer
        fields = ("id", "name")


@embedded_resource
class ProductModelSpecificationSerializer(AppModelSerializer):
    """A specification value owned by the product model (REL-15)."""

    definition = NamedReferenceSerializer(read_only=True)
    unit = serializers.CharField(source="definition.unit", read_only=True)
    value_type = choice_field(
        SpecificationDefinition._meta.get_field("value_type").choices, source="definition.value_type"
    )

    class Meta:
        model = ProductModelSpecification
        fields = ("id", "definition", "unit", "value_type", "value")


@embedded_resource
class SpecificationDefinitionSerializer(AppModelSerializer):
    value_type = choice_field(SpecificationDefinition._meta.get_field("value_type").choices)

    class Meta:
        model = SpecificationDefinition
        fields = ("id", "name", "category_id", "unit", "value_type")


@embedded_resource
class EquipmentProductModelSerializer(AppModelSerializer):
    """Bundle item; ``manufacturer_id`` points to a manufacturer of the same bundle (REL-16)."""

    specifications = ProductModelSpecificationSerializer(many=True, read_only=True)
    size_reference = serializers.CharField(
        read_only=True, help_text="Datasheet or manufacturer page the published size comes from; empty when unknown."
    )

    class Meta:
        model = EquipmentProductModel
        fields = (
            "id",
            "manufacturer_id",
            "name",
            "default_power_draw_w",
            "default_weight_kg",
            "width_mm",
            "depth_mm",
            "height_mm",
            "size_reference",
            "specifications",
        )


class EquipmentReferenceDataSerializer(serializers.Serializer):
    categories = EquipmentCategorySerializer(many=True, read_only=True)
    kinds = EquipmentKindSerializer(many=True, read_only=True)
    types = EquipmentTypeSerializer(many=True, read_only=True)
    manufacturers = EquipmentManufacturerSerializer(many=True, read_only=True)
    product_models = EquipmentProductModelSerializer(many=True, read_only=True)
    specification_definitions = SpecificationDefinitionSerializer(many=True, read_only=True)


class EquipmentAssignmentResultSerializer(serializers.Serializer):
    id = serializers.IntegerField(read_only=True)
    equipment = UIDNamedReferenceSerializer(read_only=True)
    bench = UIDNamedReferenceSerializer(read_only=True)
    role = serializers.CharField(read_only=True)
    position = serializers.IntegerField(read_only=True)


class EquipmentPlacementWriteSerializer(ResourceWriteSerializerMixin, serializers.Serializer):
    """Set one target, or none with a location note. Role and position apply to benches only."""

    bench_id = serializers.IntegerField(min_value=1, required=False, allow_null=True, default=None)
    station_id = serializers.IntegerField(min_value=1, required=False, allow_null=True, default=None)
    room_id = serializers.IntegerField(min_value=1, required=False, allow_null=True, default=None)
    location_note = serializers.CharField(
        max_length=LOCATION_NOTE_MAX_LENGTH,
        required=False,
        allow_blank=True,
        default="",
        help_text="Required when no target is set; otherwise an optional detail such as a shelf. Trimmed.",
    )
    role = serializers.CharField(max_length=64, required=False, default="default")
    position = serializers.IntegerField(min_value=0, required=False, default=0)
    rack_unit = serializers.IntegerField(
        min_value=1, max_value=60, required=False, allow_null=True, default=None,
        help_text="Station placements in a rack: lowest occupied unit (1 = bottom).",
    )
    rack_unit_height = serializers.IntegerField(min_value=1, max_value=60, required=False, allow_null=True, default=None)
    rack_face = serializers.ChoiceField(choices=("front", "rear"), required=False, allow_blank=True, default="")
    mount_type = serializers.ChoiceField(
        choices=("rails", "shelf", "ears", "zero_u"), required=False, allow_blank=True, default="",
        help_text="Rack placements: how the unit is held. Defaults to rails.",
    )
    zero_u_side = serializers.ChoiceField(
        choices=("left", "right"), required=False, allow_blank=True, default="",
        help_text="Required for a 0U unit: its side channel.",
    )
    depth_mm = serializers.IntegerField(
        min_value=1, max_value=1500, required=False, allow_null=True, default=None,
        help_text="Rack placements: depth from the mounting face. Needed for units on both faces of a unit.",
    )
    shelf_offset_mm = serializers.IntegerField(
        min_value=0, max_value=1500, required=False, allow_null=True, default=None,
        help_text="A unit on a shelf: how far behind the mounting face its front sits.",
    )
    storage_compartment = serializers.CharField(
        max_length=STORAGE_COMPARTMENT_MAX_LENGTH,
        required=False,
        allow_blank=True,
        default="",
        help_text="Non-rack station placements: compartment ID (drawer, shelf, locker, tray).",
    )

    def validate(self, attrs):
        attrs = super().validate(attrs)
        targets = [name for name in ("bench_id", "station_id", "room_id") if attrs.get(name) is not None]
        if len(targets) > 1:
            raise serializers.ValidationError(
                {"non_field_errors": "Choose one target: bench, station, room, or a location note."}
            )
        if not targets and not attrs.get("location_note", "").strip():
            raise serializers.ValidationError(
                {"location_note": "Describe where the equipment is when no target is chosen."}
            )
        return attrs


class DepartmentSerializer(AppModelSerializer):
    is_active = serializers.BooleanField(source="active", required=False)

    class Meta:
        model = Department
        fields = ("id", "name", "is_active", "created_at", "updated_at")
        ref_name = "DepartmentCatalogItem"


class GroupCatalogSerializer(AppModelSerializer):
    department = NamedReferenceSerializer(read_only=True, allow_null=True)  # REL-3, REL-7
    department_id = serializers.IntegerField(write_only=True, required=False)
    is_active = serializers.BooleanField(source="active", required=False)

    class Meta:
        model = Group
        fields = ("id", "name", "department", "department_id", "is_active", "created_at", "updated_at")
        ref_name = "GroupCatalogItem"


class EquipmentKindOptionsQuerySerializer(OptionsQueryMixin):
    category_id = serializers.IntegerField(required=False, min_value=1)


class EquipmentTypeOptionsQuerySerializer(OptionsQueryMixin):
    kind_id = serializers.IntegerField(required=False, min_value=1)
    category_id = serializers.IntegerField(required=False, min_value=1)


class EquipmentManufacturerOptionsQuerySerializer(OptionsQueryMixin):
    category_id = serializers.IntegerField(required=False, min_value=1)


class EquipmentProductModelOptionsQuerySerializer(OptionsQueryMixin):
    manufacturer_id = serializers.IntegerField(required=False, min_value=1)
    type_id = serializers.IntegerField(required=False, min_value=1)


class GroupOptionsQuerySerializer(OptionsQueryMixin):
    department_id = serializers.IntegerField(required=False, min_value=1)


class EquipmentOptionsQuerySerializer(OptionsQueryMixin):
    """Filter parameters for Equipment options (ADR 002)."""

    category_id = serializers.IntegerField(
        required=False,
        min_value=1,
        help_text="Parent filter. Large Equipment selectors require q or at least one declared parent filter.",
    )
    kind_id = serializers.IntegerField(
        required=False,
        min_value=1,
        help_text="Parent filter. Large Equipment selectors require q or at least one declared parent filter.",
    )
    type_id = serializers.IntegerField(
        required=False,
        min_value=1,
        help_text="Parent filter. Large Equipment selectors require q or at least one declared parent filter.",
    )
    manufacturer_id = serializers.IntegerField(
        required=False,
        min_value=1,
        help_text="Parent filter. Large Equipment selectors require q or at least one declared parent filter.",
    )
    lifecycle_state = serializers.ChoiceField(choices=EquipmentLifecycleState.choices, required=False)
    status = serializers.ChoiceField(
        choices=EquipmentDisplayStatus.choices, required=False, help_text="Filters the computed display_status."
    )
    assigned = serializers.BooleanField(required=False, allow_null=True, default=None)
    assignable = serializers.BooleanField(required=False, allow_null=True, default=None)
