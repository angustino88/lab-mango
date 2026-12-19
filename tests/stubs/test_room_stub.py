"""The stub DCIM room: every station, bench and device lands where room.json says, and a rerun changes nothing."""

import pytest

from core.labs.features.equipment.public import get_bench_layout, get_station_storage_layout
from core.labs.features.resource_mappings.queries import get_resource_mapping
from core.labs.features.visual_models.tests.test_library import MemoryStorage
from core.labs.models import Bench, Equipment, EquipmentAssignment, Room, RoomSlot, Station
from core.users.public import StubIdentitiesDisabled
from tools.stubs import room as room_stub

pytestmark = pytest.mark.django_db

SPEC = room_stub.load_spec()


@pytest.fixture(scope="module")
def storage():
    return MemoryStorage()


@pytest.fixture(autouse=True)
def only_the_rooms_models(monkeypatch):
    """Build only the models this room uses: the whole library takes minutes and is tested elsewhere."""
    from core.labs.features.visual_models.application import reference

    keys = room_stub.reference_keys(SPEC)
    monkeypatch.setattr(reference, "REFERENCE_MODELS", [m for m in reference.REFERENCE_MODELS if m.key in keys])


@pytest.fixture
def seeded(stub_env, storage):
    return room_stub.seed(storage=storage)


def _station(key):
    return Station.objects.get(sku=room_stub._sku(key))


def _bench(key):
    return Bench.objects.get(sku=room_stub._sku(f"{key}-bench"))


def test_the_room_has_its_walls_door_window_and_floor_tiles(seeded):
    room = Room.objects.get(sku=room_stub._sku(SPEC["room"]["key"]))
    assert (float(room.width_m), float(room.length_m), float(room.usable_height_m)) == (9.0, 7.0, 3.0)
    openings = [opening["kind"] for wall in room.geometry["walls"] for opening in wall["openings"]]
    assert sorted(openings) == ["door", "window"]
    assert [tile["kind"] for tile in room.floor_tiles["tiles"]] == ["perforated"] * 5


def test_every_station_stands_on_its_slot_with_its_model(seeded):
    for spec in SPEC["stations"]:
        station = _station(spec["key"])
        slot = RoomSlot.objects.get(pk=station.slot_id)
        assert (slot.x_mm, slot.y_mm, station.orientation_degrees) == (*spec["at"], spec["orientation"])
        assert station.visual_model.reference_key == spec["model"]


def test_every_room_slot_stands_on_the_plan_so_the_room_is_drawn_to_scale(seeded):
    room = Room.objects.get(sku=room_stub._sku(SPEC["room"]["key"]))
    slots = RoomSlot.objects.filter(room=room)
    assert slots.count() == len(SPEC["stations"]) + len(SPEC["spare_slots"])
    assert not slots.filter(x_mm__isnull=True).exists()
    assert not slots.filter(y_mm__isnull=True).exists()
    spares = {(slot.x_mm, slot.y_mm) for slot in slots.filter(stations__isnull=True)}
    assert spares == {tuple(spare["at"]) for spare in SPEC["spare_slots"]}


def test_no_bench_or_storage_layout_has_a_warning(seeded):
    warnings = {
        station.sku: get_station_storage_layout(station_id=station.pk)["warnings"]
        for station in Station.objects.filter(sku__startswith="STUB-ROOM-")
    } | {
        bench.sku: get_bench_layout(bench_id=bench.pk)["warnings"]
        for bench in Bench.objects.filter(sku__startswith="STUB-ROOM-")
    }
    assert {sku: found for sku, found in warnings.items() if found} == {}


def test_the_test_rack_holds_its_devices_on_its_tiers_and_monitor_carriages(seeded):
    layout = get_bench_layout(bench_id=_bench("etr").pk)
    skus = dict(Equipment.objects.values_list("pk", "sku"))
    by_level: dict[int, list[str]] = {}
    for item in layout["items"]:
        by_level.setdefault(item["position"]["level"], []).append(skus[item["equipment_id"]])
    assert len(layout["items"]) == len(SPEC["stations"][0]["bench"]["items"])
    # Levels follow the rack model's compartments: 7 and 8 are the two monitor carriages.
    assert by_level[7] == [room_stub._sku("etr-monitor-left")]
    assert by_level[8] == [room_stub._sku("etr-monitor-right")]
    assert {surface["compartment_id"] for surface in layout["surfaces"]} >= {"monitor_left", "monitor_right"}
    assert not any(item["is_out_of_bounds"] for item in layout["items"])


def test_benches_storage_and_racks_hold_what_the_file_lists(seeded):
    for spec in SPEC["stations"]:
        if "bench" in spec:
            layout = get_bench_layout(bench_id=_bench(spec["key"]).pk)
            assert len(layout["items"]) == len(spec["bench"]["items"])
            assert all(item["position"] is not None for item in layout["items"])
        if "storage" in spec:
            storage = get_station_storage_layout(station_id=_station(spec["key"]).pk)
            assert sorted(item["compartment_id"] for item in storage["items"]) == sorted(
                item["compartment"] for item in spec["storage"]
            )
        if "rack" in spec:
            mounted = EquipmentAssignment.all_placements.filter(
                station=_station(spec["key"]), unassigned_at__isnull=True, rack_unit__isnull=False
            )
            assert sorted(mounted.values_list("rack_unit", flat=True)) == sorted(item["unit"] for item in spec["rack"])


def test_the_room_read_sends_every_model_it_draws(seeded):
    room = Room.objects.get(sku=room_stub._sku(SPEC["room"]["key"]))
    mapping = get_resource_mapping(resource_type="rooms", resource_id=room.pk, page_size=200)
    assert mapping is not None
    sent = {asset["id"] for asset in mapping["data"]["visual_models"]}
    drawn = {row["visual_model_id"] for row in mapping["data"]["stations"] + mapping["data"]["equipment"]}
    assert None not in drawn
    assert drawn <= sent


def test_a_second_seed_changes_nothing(seeded, storage):
    versions = {bench.pk: bench.layout_version for bench in Bench.objects.filter(sku__startswith="STUB-ROOM-")}
    placements = EquipmentAssignment.all_placements.count()
    again = room_stub.seed(storage=storage)
    assert again.created == []
    assert EquipmentAssignment.all_placements.count() == placements
    assert {bench.pk: bench.layout_version for bench in Bench.objects.filter(pk__in=versions)} == versions


def test_it_refuses_outside_local_stub_mode(storage):
    with pytest.raises(StubIdentitiesDisabled):
        room_stub.seed(storage=storage)
