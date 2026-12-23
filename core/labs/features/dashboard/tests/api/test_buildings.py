"""GET /api/labs/dashboard/buildings[/{id}]: the site map and the building view."""

from datetime import UTC, datetime

import pytest
from django.utils import timezone
from rest_framework.test import APIClient

from core.labs.features.dashboard.queries import buildings as query
from core.labs.features.telemetry.public import CurrentConditions
from core.labs.models import (
    Bench,
    Building,
    City,
    Country,
    Equipment,
    ResourceLifecycleStatus,
    Room,
    Station,
    StationType,
)
from core.labs.models.resource.equipment.assignment import EquipmentAssignment
from core.labs.models.resource.location.station import StationKind
from tests.factories import (
    BenchFactory,
    ComputingEquipmentFactory,
    UserFactory,
    grant_labs_role,
)
from tests.factories import store_telemetry_level as _level

pytestmark = pytest.mark.django_db

URL = "/api/labs/dashboard/buildings"


@pytest.fixture
def client():
    user = UserFactory(username="map-reader")
    grant_labs_role(user, "member")
    api = APIClient()
    api.force_authenticate(user)
    return api


@pytest.fixture
def city():
    return City.objects.create(name="Ho Chi Minh City", country=Country.objects.create(code="VN", name="Vietnam"))


def _building(name, city=None, rooms=(), **fields):
    building = Building.objects.create(name=name, city=city, **fields)
    for index, floor in enumerate(rooms):
        Room.objects.create(sku=f"{name}-R{index}", name=f"{name} room {index}", building=building, floor=floor)
    return building


def _rack(room, sku, units=42):
    kind, _ = StationType.objects.get_or_create(name="Server rack", defaults={"kind": StationKind.RACK})
    return Station.objects.create(sku=sku, name=sku, room=room, type=kind, rack_units=units)


def _conditions(monkeypatch, power):
    now = datetime(2026, 12, 23, 8, tzinfo=UTC)
    rooms = {
        room_id: CurrentConditions(
            temperature_c=22.5, humidity_percent=45.0, power_w=value, observed_at=now, channel_count=1
        )
        for room_id, value in power.items()
    }
    monkeypatch.setattr(query, "current_conditions", lambda *, room_ids: {"rooms": rooms, "stations": {}})


def test_a_building_carries_its_place_and_its_worst_room(client, city):
    building = _building(
        "HCM-DC1", city, rooms=("1", "2", "2"), latitude="10.7769", longitude="106.7009", timezone="Asia/Ho_Chi_Minh"
    )
    calm, hot, _ = Room.objects.filter(building=building).order_by("sku")
    _level("ok", room=calm)
    # The room's own average is fine; one rack in it is not. The map must show the rack.
    _level("ok", room=hot)
    _level("critical", station=_rack(hot, "RACK-1"))

    row = client.get(URL).json()["data"][0]

    assert row["coordinates"] == {"latitude": 10.7769, "longitude": 106.7009}
    assert row["timezone"] == "Asia/Ho_Chi_Minh"
    assert row["city"]["name"] == "Ho Chi Minh City"
    assert row["country"]["name"] == "Vietnam"
    assert row["level"] == {"value": "critical", "label": "Critical"}
    assert (row["room_count"], row["critical_room_count"], row["warning_room_count"]) == (3, 1, 0)
    assert row["unknown_room_count"] == 1
    assert (row["station_count"], row["rack_count"], row["rack_units_total"]) == (1, 1, 42)


def test_an_empty_building_without_a_place_is_listed_as_unknown(client):
    _building("Annex")
    row = client.get(URL).json()["data"][0]
    assert row["coordinates"] is None
    assert row["timezone"] is None
    assert row["city"] is None
    assert row["country"] is None
    assert row["level"]["value"] == "unknown"
    assert row["room_count"] == 0
    assert row["power_w"] is None
    assert row["power_capacity_w"] is None
    assert row["power_usage_percent"] is None


def test_power_use_counts_only_rooms_with_a_reading_and_a_capacity(client, monkeypatch):
    building = _building("DC", rooms=("1", "1", "1"))
    both, unrated, unmetered = Room.objects.filter(building=building).order_by("sku")
    Room.objects.filter(pk__in=[both.pk, unmetered.pk]).update(power_capacity_w=10_000)
    _conditions(monkeypatch, {both.pk: 4_000.0, unrated.pk: 9_000.0})

    row = client.get(URL).json()["data"][0]

    assert row["power_w"] == 13_000.0
    assert row["power_capacity_w"] == 20_000.0
    assert row["power_usage_percent"] == 40.0
    assert row["observed_at"] == "2026-12-23T08:00:00Z"


def test_rack_units_shared_by_a_shelf_and_a_device_count_once(client):
    building = _building("DC", rooms=("1",))
    rack = _rack(Room.objects.get(building=building), "RACK-1")
    # A shelf in units 10-12 and a device in 12-13: four occupied units, not five.
    shelf = BenchFactory(sku="SHELF", name="Shelf")
    Bench.objects.filter(pk=shelf.pk).update(setup_location=rack, rack_unit=10, rack_unit_height=3, rack_face="front")
    device = ComputingEquipmentFactory()
    EquipmentAssignment.all_placements.create(
        equipment=device,
        station=rack,
        bench=None,
        assigned_at=timezone.now(),
        rack_unit=12,
        rack_unit_height=2,
        rack_face="front",
        rack_mount_type="rails",
    )
    assert client.get(URL).json()["data"][0]["rack_units_used"] == 4
    placement = EquipmentAssignment.all_placements.filter(equipment=device)
    placement.update(rack_mount_type="zero_u", rack_zero_u_side="left")  # beside the units, not in them
    assert client.get(URL).json()["data"][0]["rack_units_used"] == 3
    placement.update(rack_mount_type="rails", rack_zero_u_side="", unassigned_at=timezone.now())
    assert client.get(URL).json()["data"][0]["rack_units_used"] == 3
    placement.update(unassigned_at=None)
    assert client.get(URL).json()["data"][0]["rack_units_used"] == 4
    Equipment.objects.filter(pk=device.pk).update(deleted_at=timezone.now())
    assert client.get(URL).json()["data"][0]["rack_units_used"] == 3


@pytest.mark.parametrize("status", [ResourceLifecycleStatus.RETIRED, ResourceLifecycleStatus.PLANNED])
def test_only_racks_in_service_offer_space(client, status):
    room = Room.objects.get(building=_building("DC", rooms=("1",)))
    _rack(room, "LIVE")
    idle = _rack(room, "IDLE")
    shelf = BenchFactory(sku="SHELF", name="Shelf")
    Bench.objects.filter(pk=shelf.pk).update(setup_location=idle, rack_unit=1, rack_unit_height=4, rack_face="front")
    EquipmentAssignment.all_placements.create(
        equipment=ComputingEquipmentFactory(),
        station=idle,
        bench=None,
        assigned_at=timezone.now(),
        rack_unit=10,
        rack_unit_height=2,
        rack_face="front",
        rack_mount_type="rails",
    )
    assert _space(client) == (2, 2, 84, 6)
    Station.objects.filter(pk=idle.pk).update(lifecycle_status=status)
    assert _space(client) == (1, 1, 42, 0)


def test_a_table_with_rack_units_is_not_rack_space(client):
    room = Room.objects.get(building=_building("DC", rooms=("1",)))
    table = StationType.objects.create(name="Table", kind=StationKind.TABLE)
    Station.objects.create(sku="T", name="T", room=room, type=table, rack_units=20)
    assert _space(client) == (1, 0, 0, 0)


def _space(client):
    row = client.get(URL).json()["data"][0]
    return row["station_count"], row["rack_count"], row["rack_units_total"], row["rack_units_used"]


def test_real_readings_reach_the_building(client):
    room = Room.objects.get(building=_building("DC", rooms=("1",)))
    Room.objects.filter(pk=room.pk).update(power_capacity_w=10_000)
    _level("ok", station=_rack(room, "A"), metric_id="power_w", value=1500)
    _level("ok", station=_rack(room, "B"), metric_id="power_w", value=2500)
    _level("ok", room=room, metric_id="temperature_c", value=24)
    data = client.get(f"{URL}/{room.building_id}").json()["data"]
    assert (data["power_w"], data["power_usage_percent"], data["level"]["value"]) == (4000.0, 40.0, "ok")
    assert data["floors"][0]["rooms"][0]["temperature_c"] == 24.0


def test_floors_are_stacked_top_first_and_spellings_of_one_floor_meet(client):
    building = _building("DC", rooms=("1", "Level 3", "B1", "3F", "Annex", "", "G"))
    Room.objects.create(
        sku="OLD", name="Old", building=building, floor="9", lifecycle_status=ResourceLifecycleStatus.RETIRED
    )
    Room.objects.create(sku="GONE", name="Gone", building=building, floor="8", deleted_at=timezone.now())

    floors = client.get(f"{URL}/{building.pk}").json()["data"]["floors"]

    assert [(floor["number"], floor["name"], len(floor["rooms"])) for floor in floors] == [
        (3, "Level 3", 2),
        (1, "Level 1", 1),
        (0, "Ground floor", 1),
        (-1, "Basement 1", 1),
        (None, "Annex", 1),
        (None, "Floor not recorded", 1),
    ]


def test_a_missing_building_is_not_found(client):
    assert client.get(f"{URL}/999999").status_code == 404


def test_an_unknown_query_key_is_refused(client):
    assert client.get(f"{URL}?sort=level").status_code == 400


def test_queries_do_not_grow_with_the_data(client, city, django_assert_max_num_queries):
    def add(prefix, count):
        for index in range(count):
            building = _building(f"{prefix}{index}", city, rooms=("1", "2"))
            for room in Room.objects.filter(building=building):
                rack = _rack(room, f"RACK-{room.pk}")
                _level("warning", station=rack)
                bench = BenchFactory(sku=f"BENCH-{room.pk}", name="Bench", setup_location=rack)
                _level("ok", bench=bench)
        return building

    building = add("A", 3)
    with django_assert_max_num_queries(16) as small:
        assert client.get(URL).status_code == 200
    add("B", 5)
    with django_assert_max_num_queries(len(small)):
        assert len(client.get(URL).json()["data"]) == 8
    with django_assert_max_num_queries(14):
        assert client.get(f"{URL}/{building.pk}").status_code == 200


def test_the_dashboard_room_list_names_building_and_floor(client):
    building = _building("DC", rooms=("2F",))
    Room.objects.create(sku="LOOSE", name="Loose room")
    placed, loose = client.get("/api/labs/dashboard/rooms").json()["data"]
    assert placed["building"] == {"id": building.pk, "name": "DC"}
    assert placed["floor_name"] == "Level 2"
    assert loose["building"] is None
    assert loose["floor_name"] is None
