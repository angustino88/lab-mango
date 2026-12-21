"""Room projections: lifecycle and access policy are stored; condition, activity, availability are computed (``with_location_state``). History lives in status records."""

from django.db.models import Exists, OuterRef

from core.common.queries.text_search import text_search_q
from core.labs.features.base.last_audit import with_last_audit
from core.labs.models.resource.base.availability import with_location_state
from core.labs.models.resource.location.room import Room, RoomStatusRecord
from core.labs.models.resource.location.room_observation import RoomObservation
from core.labs.models.resource.location.room_slot import RoomSlot
from core.labs.models.resource.location.station import Station


def list_rooms(*, search=None):
    queryset = with_last_audit(
        with_location_state(
            Room.objects.select_related("country", "city", "building", "department", "group", "owner"), "room"
        )
    ).order_by("sku", "pk")
    if search:
        queryset = queryset.filter(text_search_q(search, ("sku", "name", "label")))
    return queryset


def get_room(*, room_id):
    return list_rooms().get(pk=room_id)


def get_room_for_mapping(*, room_id):
    """Return only an active room row for the cross-resource mapping read boundary."""
    return Room.objects.filter(pk=room_id, deleted_at__isnull=True).values("id", "uid", "sku", "name").first()


def room_mapping_rows(*, room_ids):
    return Room.objects.filter(pk__in=room_ids, deleted_at__isnull=True).order_by("pk").values(
        "id", "uid", "sku", "name", "layout_rows", "layout_columns", "length_m", "width_m",
        "usable_height_m", "floor_load_kn_m2", "geometry", "floor_tiles"
    )


def room_slot_mapping_rows(*, room_ids):
    return RoomSlot.objects.filter(room_id__in=room_ids, room__deleted_at__isnull=True).order_by("pk").values(
        "id", "room_id", "row_index", "col_index", "slot_code", "x_mm", "y_mm", "width_mm",
        "depth_mm", "orientation_degrees", "slot_type", "status", "reserved_for", "reserved_until_date"
    )


def list_room_slots(*, room_id):
    Room.objects.only("pk").get(pk=room_id)
    occupied = Station.objects.filter(slot_id=OuterRef("pk"), deleted_at__isnull=True)
    return RoomSlot.objects.filter(room_id=room_id).annotate(occupied=Exists(occupied)).order_by(
        "row_index", "col_index", "pk"
    )


def room_status_history(*, room_id):
    Room.objects.only("pk").get(pk=room_id)
    return RoomStatusRecord.objects.filter(room_id=room_id).select_related("creator").order_by("-created", "-pk")


def room_observations(*, room_id):
    Room.objects.only("pk").get(pk=room_id)
    return RoomObservation.objects.filter(room_id=room_id).order_by("-observed_at", "-pk")


__all__ = [
    "live_room_ids",
    "get_room",
    "get_room_for_mapping",
    "list_room_slots",
    "list_rooms",
    "room_mapping_rows",
    "room_observations",
    "room_slot_mapping_rows",
    "room_status_history",
]


def live_room_ids(*, room_ids) -> set[int]:
    """The given room ids that exist and are not soft-deleted, in one query (telemetry placement)."""
    return set(Room.objects.filter(pk__in=room_ids).values_list("pk", flat=True))
