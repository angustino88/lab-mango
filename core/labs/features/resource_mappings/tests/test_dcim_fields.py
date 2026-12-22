"""Room mapping carries what the DCIM floor plan draws: room size, slot kinds, layout, capacity, rack, conditions."""

from decimal import Decimal

import pytest
from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.utils import timezone
from rest_framework.test import APIClient

from core.labs.features.equipment.public import PlaceEquipmentInput, place_equipment
from core.labs.features.resource_mappings.queries import get_resource_mapping
from core.labs.models import Equipment, EquipmentManufacturer, EquipmentProductModel, EquipmentType, Room, Station
from core.labs.models.resource.equipment.assignment import EquipmentAssignment
from core.labs.models.resource.location.room_slot import RoomSlot
from tests.factories import ComputingEquipmentFactory, UserFactory, grant_labs_role

pytestmark = pytest.mark.django_db


def test_room_mapping_has_floor_plan_capacity_and_rack_rows():
    actor = UserFactory.create(is_superuser=True)
    room = Room.objects.create(sku="DCIM-R", name="DCIM room", length_m=Decimal("12.5"), width_m=Decimal("8"))
    aisle = RoomSlot.objects.create(room=room, row_index=0, col_index=0, slot_code="R1C1", slot_type="aisle")
    station = Station.objects.create(
        sku="DCIM-S", name="Rack", room=room, rack_units=42, power_capacity_w=5000, width_mm=600, depth_mm=1000
    )
    equipment = ComputingEquipmentFactory.create(power_draw_w=450)
    place_equipment(
        PlaceEquipmentInput(
            equipment_id=equipment.pk, station_id=station.pk, rack_unit=5, rack_unit_height=2, rack_face="front"
        ),
        actor=actor,
    )

    data = _mapping("rooms", room.pk)["data"]

    [room_row] = data["rooms"]
    assert (room_row["length_m"], room_row["width_m"], room_row["conditions"]) == (Decimal("12.5"), Decimal("8"), None)
    assert [(slot["id"], slot["slot_type"], slot["status"]) for slot in data["room_slots"]] == [
        (aisle.pk, "aisle", "usable")
    ]
    [station_row] = data["stations"]
    assert station_row["layout"]["width_mm"] == 600
    assert station_row["capacity"] | {} == {
        "bench_capacity": None,
        "rack_units": 42,
        "power_capacity_w": 5000,
        "power_reserved_w": 0,
        "max_load_kg": None,
        "network_port_capacity": None,
        "power_installed_w": 450.0,
        "load_installed_kg": 0.0,
        "installed_units": 1,
        "rack_units_used": 2,
    }
    assert [(item["equipment_id"], item["rack_unit"], item["rack_unit_height"]) for item in station_row["rack"]] == [
        (equipment.pk, 5, 2)
    ]
    assert station_row["conditions"] is None


def test_room_mapping_api_sends_enums_as_value_and_label():
    """ENU-1: slot kind and status, station kind and the rack face and mount come as {value, label}."""
    from core.labs.models import StationType

    actor = UserFactory.create(is_superuser=True)
    room = Room.objects.create(sku="ENU-R", name="Enum room")
    RoomSlot.objects.create(room=room, row_index=0, col_index=0, slot_code="R1C1", slot_type="aisle", status="blocked")
    rack_type = StationType.objects.create(name="Enum rack", kind="rack")
    station = Station.objects.create(sku="ENU-S", name="Rack", room=room, type=rack_type, rack_units=42)
    equipment = ComputingEquipmentFactory.create()
    place_equipment(
        PlaceEquipmentInput(
            equipment_id=equipment.pk, station_id=station.pk, rack_unit=5, rack_unit_height=1, rack_face="rear"
        ),
        actor=actor,
    )
    client = APIClient()
    client.force_authenticate(user=actor)

    response = client.get(f"/api/labs/rooms/{room.pk}/mapping")

    assert response.status_code == 200, response.content
    data = response.json()["data"]
    [slot] = data["room_slots"]
    assert (slot["slot_type"], slot["status"]) == (
        {"value": "aisle", "label": "Aisle"},
        {"value": "blocked", "label": "Blocked"},
    )
    [station_row] = data["stations"]
    assert station_row["type"]["kind"] == {"value": "rack", "label": "Rack"}
    [item] = station_row["rack"]
    assert item["rack_face"] == {"value": "rear", "label": "Rear"}
    assert item["mount_type"] == {"value": "rails", "label": "Rails"}
    assert item["zero_u_side"] is None


@pytest.fixture
def furnished_room():
    """A room with a rack-mounted unit, two units stored in a cabinet, and units that must not be listed."""
    actor = UserFactory.create(is_superuser=True)
    room = Room.objects.create(sku="STO-R", name="Storage room")
    other_room = Room.objects.create(sku="STO-O", name="Other room")
    rack = Station.objects.create(sku="STO-RACK", name="Rack", room=room, rack_units=42)
    cabinet = Station.objects.create(sku="STO-CAB", name="Cabinet", room=room)
    elsewhere = Station.objects.create(sku="STO-ELSE", name="Elsewhere", room=other_room)
    units = {
        name: ComputingEquipmentFactory.create(name=name)
        for name in ("mounted", "stored", "loose", "removed", "deleted", "outside")
    }

    def place(name, station, **extra):
        place_equipment(PlaceEquipmentInput(equipment_id=units[name].pk, station_id=station.pk, **extra), actor=actor)

    place("mounted", rack, rack_unit=5, rack_unit_height=2, rack_face="front")
    for name, station in (
        ("stored", cabinet),
        ("loose", rack),
        ("removed", cabinet),
        ("deleted", cabinet),
        ("outside", elsewhere),
    ):
        place(name, station)
    placements = EquipmentAssignment.all_placements
    placements.filter(equipment=units["stored"]).update(
        storage_compartment="drawer_1", layout_x_mm=120, layout_y_mm=80, layout_rotation_deg=90
    )
    placements.filter(equipment=units["removed"]).update(unassigned_at=timezone.now())
    Equipment.objects.filter(pk=units["deleted"].pk).update(deleted_at=timezone.now())
    return {"actor": actor, "room": room, "rack": rack, "cabinet": cabinet, "units": units}


def _mapping(resource_type, resource_id, **options):
    result = get_resource_mapping(resource_type=resource_type, resource_id=resource_id, **options)
    assert result is not None
    return result


def _client_for(user):
    client = APIClient()
    client.force_authenticate(user=user)
    return client


def test_room_mapping_lists_equipment_stored_directly_in_a_station(furnished_room):
    """A unit in a cabinet, or standing in a rack with no rack unit, is on no bench but is still in the station."""
    units, room = furnished_room["units"], furnished_room["room"]

    response = _client_for(furnished_room["actor"]).get(f"/api/labs/rooms/{room.pk}/mapping")

    assert response.status_code == 200, response.content
    data = response.json()["data"]
    rows = {row["id"]: row for row in data["equipment"]}
    # The mounted unit is in the station's rack list only, so nothing is listed twice.
    assert set(rows) == {units["stored"].pk, units["loose"].pk}
    stored, loose = rows[units["stored"].pk], rows[units["loose"].pk]
    assert (stored["bench_id"], stored["bench_assignment"]) == (None, None)
    assert stored["station_placement"] == {
        "station_id": furnished_room["cabinet"].pk,
        "compartment_id": "drawer_1",
        "position": {"x_mm": 120, "y_mm": 80, "rotation_deg": 90},
    }
    assert loose["station_placement"] == {
        "station_id": furnished_room["rack"].pk,
        "compartment_id": None,
        "position": None,
    }
    stations = {row["id"]: row for row in data["stations"]}
    assert [item["equipment_id"] for item in stations[furnished_room["rack"].pk]["rack"]] == [units["mounted"].pk]
    assert stations[furnished_room["cabinet"].pk]["storage_items_count"] == 1


def test_station_mapping_lists_only_its_own_stored_equipment(furnished_room):
    cabinet, units = furnished_room["cabinet"], furnished_room["units"]

    data = _mapping("stations", cabinet.pk)["data"]

    assert [row["id"] for row in data["equipment"]] == [units["stored"].pk]


def test_dashboard_reader_sees_station_contents_without_power_and_weight(furnished_room):
    room, mounted = furnished_room["room"], furnished_room["units"]["mounted"]
    Equipment.objects.filter(pk=mounted.pk).update(power_draw_w=450)
    member = _client_for(grant_labs_role(UserFactory.create(), "member"))

    response = member.get(f"/api/labs/dashboard/rooms/{room.pk}/layout")

    assert response.status_code == 200, response.content
    seen = response.json()["data"]
    operator = _client_for(furnished_room["actor"]).get(f"/api/labs/rooms/{room.pk}/mapping").json()["data"]
    assert seen["equipment"] == operator["equipment"]
    seen_rack, full_rack = (
        next(row for row in data["stations"] if row["id"] == furnished_room["rack"].pk) for data in (seen, operator)
    )
    assert [item["equipment_id"] for item in seen_rack["rack"]] == [mounted.pk]
    assert (seen_rack["storage_items_count"], seen_rack["capacity"]["rack_units_used"]) == (1, 2)
    withheld = {"power_installed_w", "load_installed_kg"}
    assert withheld <= full_rack["capacity"].keys() and not withheld & seen_rack["capacity"].keys()
    assert (full_rack["rack"][0]["power_draw_w"], seen_rack["rack"][0]["power_draw_w"]) == (450, None)
    assert "licenses" not in seen and "license_assignments" not in seen


def test_equipment_of_a_deleted_station_is_not_listed(furnished_room):
    room, cabinet, units = furnished_room["room"], furnished_room["cabinet"], furnished_room["units"]
    Station.objects.filter(pk=cabinet.pk).update(deleted_at=timezone.now())

    data = _mapping("rooms", room.pk)["data"]

    assert [row["id"] for row in data["equipment"]] == [units["loose"].pk]


def test_units_are_sent_at_their_real_size(furnished_room):
    room, units = furnished_room["room"], furnished_room["units"]

    def read():
        data = _mapping("rooms", room.pk)["data"]
        rack = next(row for row in data["stations"] if row["id"] == furnished_room["rack"].pk)
        stored = next(row for row in data["equipment"] if row["id"] == units["stored"].pk)
        return rack["rack"][0]["size_mm"], stored["footprint_mm"], stored["height_mm"]

    # Nothing recorded: a mounted unit has no size, a stored one a typical size for its category.
    assert read() == (None, {"width": 180, "depth": 360}, 350)
    for name, size in (("mounted", (482, 700, 88)), ("stored", (300, 150, 60))):
        Equipment.objects.filter(pk=units[name].pk).update(
            dimensions=dict(zip(("width_mm", "length_mm", "height_mm"), size, strict=True))
        )
    assert read() == ({"width": 482, "depth": 700, "height": 88}, {"width": 300, "depth": 150}, 60)

    # A height on its own is known too; the product model fills in what the unit does not record.
    mounted = Equipment.objects.filter(pk=units["mounted"].pk)
    mounted.update(dimensions={"height_mm": 44})
    assert read()[0] == {"width": None, "depth": None, "height": 44}
    maker = EquipmentManufacturer.objects.create(name="Size maker")
    maker.categories.add(units["mounted"].kind.category)
    product_model = EquipmentProductModel.objects.create(
        manufacturer=maker,
        equipment_type=EquipmentType.objects.create(kind=units["mounted"].kind, name="Size type"),
        name="SIZE-1",
        width_mm=440,
        depth_mm=300,
        height_mm=50,
    )
    mounted.update(dimensions={}, product_model=product_model)
    assert read()[0] == {"width": 440, "depth": 300, "height": 50}


def test_paging_reaches_every_stored_unit_once(furnished_room):
    room, units = furnished_room["room"], furnished_room["units"]
    seen: list[int] = []
    cursors: dict[str, str] = {}
    for _ in range(3):
        page = _mapping("rooms", room.pk, page_size=1, cursors=cursors)
        seen += [row["id"] for row in page["data"]["equipment"]]
        cursor = page["meta"]["pagination"]["equipment"].get("next_cursor")
        if not cursor:
            break
        cursors = {"equipment": cursor}

    assert sorted(seen) == sorted([units["stored"].pk, units["loose"].pk])


def test_station_contents_query_count_does_not_grow_with_items(furnished_room):
    room, cabinet, actor = furnished_room["room"], furnished_room["cabinet"], furnished_room["actor"]

    def count():
        with CaptureQueriesContext(connection) as queries:
            get_resource_mapping(resource_type="rooms", resource_id=room.pk, page_size=100, floorplan_only=True)
        return len(queries)

    count()  # Warm process-wide caches before counting SQL.
    before = count()
    for _ in range(8):
        unit = ComputingEquipmentFactory.create()
        place_equipment(PlaceEquipmentInput(equipment_id=unit.pk, station_id=cabinet.pk), actor=actor)
    assert count() == before
