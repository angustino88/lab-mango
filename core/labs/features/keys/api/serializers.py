"""Key locker payloads. Names of holders and reservation owners are shown only to operators and the person
concerned; everyone else sees that a key is taken and until when."""

from typing import Any

from django.utils import timezone
from drf_spectacular.utils import extend_schema_field
from rest_framework import serializers

from core.common.api.pagination import PageNumberQuerySerializer
from core.common.api.summary_serializers import ChoiceSerializer, embedded_resource, to_choice
from core.labs.features.keys.application import can_manage_keys
from core.labs.features.keys.queries import MAX_BOARD_DAYS
from core.labs.models.keys import (
    MAX_SLOTS_PER_LOCKER,
    KeyDeviceMode,
    KeyDeviceVendor,
    KeyEventAction,
    KeyLoanCloseReason,
    KeyObservationKind,
    KeyObservationStatus,
)


def _viewer(context: dict[str, Any]) -> tuple[int | None, bool]:
    """(viewer id, can manage) for masking, computed once per request."""
    request = context.get("request")
    if request is None:
        return None, False
    cached = getattr(request, "_key_viewer", None)
    if cached is None:
        user = request.user
        cached = (getattr(user, "pk", None), can_manage_keys(user))
        request._key_viewer = cached
    return cached


class KeyRoomSerializer(serializers.Serializer):
    id = serializers.IntegerField()
    name = serializers.CharField()

    class Meta:
        ref_name = "KeyLockerRoom"


class KeyLockerSerializer(serializers.Serializer):
    id = serializers.IntegerField()
    name = serializers.CharField()
    location = serializers.CharField()
    room = serializers.SerializerMethodField()
    slot_count = serializers.IntegerField()
    key_count = serializers.IntegerField()

    @extend_schema_field(KeyRoomSerializer(allow_null=True))
    def get_room(self, locker) -> dict[str, Any] | None:
        return {"id": locker.room.pk, "name": str(locker.room)} if locker.room else None


class KeyLockerCreateSerializer(serializers.Serializer):
    name = serializers.CharField(max_length=100)
    location = serializers.CharField(max_length=120, required=False, allow_blank=True, default="")
    room_id = serializers.IntegerField(min_value=1, required=False, allow_null=True, default=None)
    slot_count = serializers.IntegerField(min_value=1, max_value=MAX_SLOTS_PER_LOCKER, default=20)

    def validate_name(self, value: str) -> str:
        if not value.strip():
            raise serializers.ValidationError("Enter a name.")
        return value


class KeyLockerBoardQuerySerializer(serializers.Serializer):
    days = serializers.IntegerField(
        min_value=1, max_value=MAX_BOARD_DAYS, required=False, default=14, help_text="Reservation window in days."
    )


@embedded_resource
class KeyBoardBookingSerializer(serializers.Serializer):
    id = serializers.IntegerField()
    starts_at = serializers.DateTimeField()
    ends_at = serializers.DateTimeField()
    is_mine = serializers.BooleanField()
    owner_name = serializers.CharField(help_text="Empty unless the viewer owns it or operates the lab.")
    is_collected = serializers.BooleanField()


@embedded_resource
class KeyBoardLoanSerializer(serializers.Serializer):
    id = serializers.IntegerField()
    checked_out_at = serializers.DateTimeField()
    due_at = serializers.DateTimeField()
    is_overdue = serializers.BooleanField()
    is_mine = serializers.BooleanField()
    holder_name = serializers.CharField(help_text="Empty unless the viewer holds it or operates the lab.")
    booking_id = serializers.IntegerField(allow_null=True)


@embedded_resource
class KeyBoardKeySerializer(serializers.Serializer):
    id = serializers.IntegerField()
    code = serializers.CharField()
    name = serializers.CharField()
    category = serializers.CharField()
    is_enabled = serializers.BooleanField()
    loan = KeyBoardLoanSerializer(allow_null=True)
    bookings = KeyBoardBookingSerializer(many=True)


@embedded_resource
class KeyBoardSlotSerializer(serializers.Serializer):
    id = serializers.IntegerField()
    number = serializers.IntegerField()
    key = KeyBoardKeySerializer(allow_null=True)


class KeyLockerBoardSerializer(serializers.Serializer):
    """One locker's slots with keys, open checkouts and the reservations up to ``window_ends_at``."""

    id = serializers.IntegerField()
    name = serializers.CharField()
    location = serializers.CharField()
    room = KeyRoomSerializer(allow_null=True)
    generated_at = serializers.DateTimeField()
    window_ends_at = serializers.DateTimeField()
    slots = KeyBoardSlotSerializer(many=True)

    def to_representation(self, board):
        return super().to_representation(_board_payload(board))


def _board_payload(board) -> dict[str, Any]:
    locker, now, viewer, manager = board.locker, board.generated_at, board.viewer_id, board.can_manage
    slots = []
    for slot in board.slots:
        key = getattr(slot, "key", None) if hasattr(slot, "key") else None
        item: dict[str, Any] = {"id": slot.pk, "number": slot.number, "key": None}
        if key is not None:
            loan = board.loans.get(key.pk)
            item["key"] = {
                "id": key.pk,
                "code": key.code,
                "name": key.name,
                "category": key.category,
                "is_enabled": key.is_enabled,
                "loan": _loan_payload(loan, now=now, viewer=viewer, manager=manager) if loan else None,
                "bookings": [
                    {
                        "id": b.pk,
                        "starts_at": b.starts_at,
                        "ends_at": b.ends_at,
                        "is_mine": b.owner_id == viewer,
                        "owner_name": _name(b.owner) if (manager or b.owner_id == viewer) else "",
                        "is_collected": hasattr(b, "loan"),
                    }
                    for b in board.bookings.get(key.pk, [])
                ],
            }
        slots.append(item)
    return {
        "id": locker.pk,
        "name": locker.name,
        "location": locker.location,
        "room": {"id": locker.room.pk, "name": str(locker.room)} if locker.room else None,
        "generated_at": now,
        "window_ends_at": board.window_ends_at,
        "slots": slots,
    }


def _loan_payload(loan, *, now, viewer, manager) -> dict[str, Any]:
    mine = loan.holder_id is not None and loan.holder_id == viewer
    return {
        "id": loan.pk,
        "checked_out_at": loan.checked_out_at,
        "due_at": loan.due_at,
        "is_overdue": loan.due_at <= now,
        "is_mine": mine,
        "holder_name": loan.holder_name if (manager or mine) else "",
        "booking_id": loan.booking_id,
    }


def _name(user) -> str:
    if user is None:
        return ""
    return (user.display_name or "").strip() or user.get_full_name().strip() or user.get_username()


class KeyRelationSerializer(serializers.Serializer):
    """REL-3 relation to a key or locker."""

    id = serializers.IntegerField()
    name = serializers.CharField()

    class Meta:
        ref_name = "KeyRelation"


class KeyPlacementFields(serializers.Serializer):
    """Which key, and where it lives. Subclasses declare ``id`` first and list these after it."""

    key = serializers.SerializerMethodField()
    key_code = serializers.CharField(source="key.code")
    locker = serializers.SerializerMethodField()
    slot_number = serializers.IntegerField(source="key.slot.number")

    @extend_schema_field(KeyRelationSerializer)
    def get_key(self, instance) -> dict[str, Any]:
        return {"id": instance.key.pk, "name": instance.key.name}

    @extend_schema_field(KeyRelationSerializer)
    def get_locker(self, instance) -> dict[str, Any]:
        locker = instance.key.slot.locker
        return {"id": locker.pk, "name": locker.name}


def _placement_first(cls):
    """Put ``id`` first, then the placement fields, then the subclass's own fields (REL-1)."""
    fields = cls._declared_fields
    order = ["id", "key", "key_code", "locker", "slot_number"]
    cls._declared_fields = {**{n: fields[n] for n in order}, **{n: f for n, f in fields.items() if n not in order}}
    return cls


class LabKeySerializer(serializers.Serializer):
    id = serializers.IntegerField()
    slot_id = serializers.IntegerField()
    code = serializers.CharField()
    name = serializers.CharField()
    category = serializers.CharField()
    is_enabled = serializers.BooleanField()


class LabKeyCreateSerializer(serializers.Serializer):
    slot_id = serializers.IntegerField(min_value=1)
    code = serializers.RegexField(r"^\s*\S.*$", max_length=50)
    name = serializers.CharField(max_length=100)
    category = serializers.CharField(max_length=40, required=False, allow_blank=True, default="")


class LabKeyUpdateSerializer(serializers.Serializer):
    name = serializers.CharField(max_length=100, required=False)
    category = serializers.CharField(max_length=40, required=False, allow_blank=True)
    is_enabled = serializers.BooleanField(required=False)
    cancel_bookings = serializers.BooleanField(
        required=False,
        default=False,
        help_text="When disabling, also cancel the key's upcoming reservations. Without it they block disabling.",
    )


@_placement_first
class KeyBookingSerializer(KeyPlacementFields):
    id = serializers.IntegerField()
    starts_at = serializers.DateTimeField()
    ends_at = serializers.DateTimeField()
    cancelled_at = serializers.DateTimeField(allow_null=True)
    is_mine = serializers.SerializerMethodField()
    owner_name = serializers.SerializerMethodField(help_text="Empty unless the viewer owns it or operates the lab.")
    is_collected = serializers.SerializerMethodField()
    created_at = serializers.DateTimeField(source="created")

    def get_is_mine(self, booking) -> bool:
        return booking.owner_id is not None and booking.owner_id == _viewer(self.context)[0]

    def get_owner_name(self, booking) -> str:
        viewer, manager = _viewer(self.context)
        return _name(booking.owner) if (manager or booking.owner_id == viewer) else ""

    def get_is_collected(self, booking) -> bool:
        return hasattr(booking, "loan")


class KeyBookingCreateSerializer(serializers.Serializer):
    key_id = serializers.IntegerField(min_value=1)
    starts_at = serializers.DateTimeField()
    ends_at = serializers.DateTimeField()

    def validate(self, attrs):
        if attrs["ends_at"] <= attrs["starts_at"]:
            raise serializers.ValidationError({"ends_at": "Must be after the start time."})
        return attrs


class KeyBookingListQuerySerializer(PageNumberQuerySerializer):
    scope = serializers.ChoiceField(
        choices=(("mine", "Mine"), ("all", "Everyone (operators)")), required=False, default="mine"
    )
    include_past = serializers.BooleanField(required=False, default=False)


class KeyBookingPolicySerializer(serializers.Serializer):
    min_duration_minutes = serializers.IntegerField()
    max_duration_minutes = serializers.IntegerField()
    max_horizon_days = serializers.IntegerField()
    max_active_bookings = serializers.IntegerField()
    max_walk_in_minutes = serializers.IntegerField()
    early_pickup_minutes = serializers.IntegerField()
    overdue_hold_minutes = serializers.IntegerField()
    can_manage = serializers.BooleanField()


@_placement_first
class KeyLoanSerializer(KeyPlacementFields):
    id = serializers.IntegerField()
    booking_id = serializers.IntegerField(allow_null=True)
    holder_id = serializers.IntegerField(allow_null=True)
    holder_name = serializers.CharField()
    checked_out_at = serializers.DateTimeField()
    due_at = serializers.DateTimeField()
    closed_at = serializers.DateTimeField(allow_null=True)
    close_reason = serializers.SerializerMethodField()
    is_overdue = serializers.SerializerMethodField()

    @extend_schema_field(ChoiceSerializer(allow_null=True))
    def get_close_reason(self, loan) -> dict[str, str] | None:
        return to_choice(loan.close_reason, KeyLoanCloseReason.choices)

    def get_is_overdue(self, loan) -> bool:
        return loan.closed_at is None and loan.due_at <= timezone.now()


class KeyLoanCreateSerializer(serializers.Serializer):
    """Either ``booking_id`` (collection against a reservation) or ``due_at`` with ``holder_id`` or ``holder_name``."""

    key_id = serializers.IntegerField(min_value=1)
    booking_id = serializers.IntegerField(min_value=1, required=False)
    due_at = serializers.DateTimeField(required=False)
    holder_id = serializers.IntegerField(min_value=1, required=False)
    holder_name = serializers.CharField(max_length=150, required=False)

    def validate(self, attrs):
        walk_in = {"due_at", "holder_id", "holder_name"} & set(attrs)
        if "booking_id" in attrs:
            if walk_in:
                raise serializers.ValidationError("Send booking_id alone, or due_at with a holder, not both.")
        elif "due_at" not in attrs or not ({"holder_id", "holder_name"} & set(attrs)):
            raise serializers.ValidationError("Send booking_id, or due_at with holder_id or holder_name.")
        elif "holder_id" in attrs and "holder_name" in attrs:
            raise serializers.ValidationError({"holder_name": "Send holder_id or holder_name, not both."})
        return attrs


class KeyLoanListQuerySerializer(PageNumberQuerySerializer):
    open_only = serializers.BooleanField(required=False, default=True)


class KeyEventSerializer(serializers.Serializer):
    id = serializers.IntegerField()
    created_at = serializers.DateTimeField()
    actor_name = serializers.CharField()
    action = serializers.SerializerMethodField()
    locker_id = serializers.IntegerField()
    locker_name = serializers.CharField(source="locker.name")
    slot_number = serializers.IntegerField(source="slot.number", allow_null=True, default=None)
    holder_name = serializers.CharField()
    details = serializers.DictField()

    @extend_schema_field(ChoiceSerializer)
    def get_action(self, event) -> dict[str, str] | None:
        return to_choice(event.action, KeyEventAction.choices)


class KeyEventListQuerySerializer(PageNumberQuerySerializer):
    locker_id = serializers.IntegerField(min_value=1, required=False)


class KeyDeviceLockerSerializer(serializers.Serializer):
    id = serializers.IntegerField()
    name = serializers.CharField()

    class Meta:
        ref_name = "KeyDeviceLocker"


class KeyDeviceSerializer(serializers.Serializer):
    id = serializers.IntegerField()
    locker = serializers.SerializerMethodField()
    vendor = serializers.SerializerMethodField()
    external_id = serializers.CharField()
    mode = serializers.SerializerMethodField()
    last_event_at = serializers.DateTimeField(allow_null=True)
    last_received_at = serializers.DateTimeField(allow_null=True)
    last_sequence = serializers.IntegerField(allow_null=True)
    pending_count = serializers.IntegerField()
    review_count = serializers.IntegerField()
    slot_binding_count = serializers.IntegerField()

    @extend_schema_field(KeyDeviceLockerSerializer)
    def get_locker(self, device) -> dict[str, Any]:
        return {"id": device.locker.pk, "name": device.locker.name}

    @extend_schema_field(ChoiceSerializer)
    def get_vendor(self, device) -> dict[str, str] | None:
        return to_choice(device.vendor, KeyDeviceVendor.choices)

    @extend_schema_field(ChoiceSerializer)
    def get_mode(self, device) -> dict[str, str] | None:
        return to_choice(device.mode, KeyDeviceMode.choices)


class KeyDeviceObservationSerializer(serializers.Serializer):
    id = serializers.IntegerField()
    device_id = serializers.IntegerField()
    locker_name = serializers.CharField(source="device.locker.name")
    external_event_id = serializers.CharField()
    sequence = serializers.IntegerField(allow_null=True)
    kind = serializers.SerializerMethodField()
    external_slot = serializers.CharField()
    tag = serializers.CharField()
    external_person = serializers.CharField()
    occurred_at = serializers.DateTimeField()
    received_at = serializers.DateTimeField()
    status = serializers.SerializerMethodField()
    outcome = serializers.CharField()
    loan_id = serializers.IntegerField(allow_null=True)
    processed_at = serializers.DateTimeField(allow_null=True)
    resolution_note = serializers.CharField()

    @extend_schema_field(ChoiceSerializer)
    def get_kind(self, observation) -> dict[str, str] | None:
        return to_choice(observation.kind, KeyObservationKind.choices)

    @extend_schema_field(ChoiceSerializer)
    def get_status(self, observation) -> dict[str, str] | None:
        return to_choice(observation.status, KeyObservationStatus.choices)


class KeyDeviceObservationListQuerySerializer(PageNumberQuerySerializer):
    status = serializers.ChoiceField(choices=KeyObservationStatus.choices, required=False)
    device_id = serializers.IntegerField(min_value=1, required=False)


class KeyDeviceObservationResolveSerializer(serializers.Serializer):
    note = serializers.CharField(max_length=500)

    def validate_note(self, value: str) -> str:
        if not value.strip():
            raise serializers.ValidationError("Describe what was checked or corrected.")
        return value


class KeyDeviceEventSerializer(serializers.Serializer):
    """Reference (simulator) event. Other vendors post their own format; see docs/locker-integration.md."""

    event_id = serializers.CharField(max_length=100)
    sequence = serializers.IntegerField(required=False, allow_null=True)
    type = serializers.ChoiceField(choices=KeyObservationKind.choices)
    slot = serializers.CharField(required=False, allow_blank=True)
    tag = serializers.CharField(required=False, allow_blank=True)
    person = serializers.CharField(required=False, allow_blank=True)
    occurred_at = serializers.DateTimeField()


class KeyDeviceEventBatchSerializer(serializers.Serializer):
    events = KeyDeviceEventSerializer(many=True)


class KeyDeviceReceiptSerializer(serializers.Serializer):
    stored = serializers.IntegerField()
    duplicates = serializers.IntegerField()
    conflicts = serializers.ListField(child=serializers.CharField())
