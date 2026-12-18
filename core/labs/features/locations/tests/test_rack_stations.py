"""Rack stations: the kind and rack height come from the station type, rack shelves have a unit position, and
rack stations with no height or a non-rack model are flagged and can be repaired.

The scenario is the one seen on "Test Station 001": type "ST-TYPE-001 42U Test Rack", no rack height, a shelved
storage-cabinet model, and its only device placed through a bench.
"""

from decimal import Decimal
from io import StringIO
from typing import Any

import pytest
from django.core.exceptions import ValidationError
from django.core.management import call_command
from django.db import IntegrityError, transaction
from rest_framework.test import APIClient

from core.labs.features.benches.public import create_bench, update_bench
from core.labs.features.equipment.public import PlaceEquipmentInput, place_equipment, station_installed_totals
from core.labs.features.locations.public import (
    audit_rack_stations,
    audit_station_type_kinds,
    create_station,
    create_station_type,
    provision_station_type_kinds,
    update_station,
    update_station_type,
)
from core.labs.features.locations.rooms.queries.placement import review_room_placement
from core.labs.features.locations.stations.application.station_kind import classify_station_type
from core.labs.features.resource_mappings.queries import get_resource_mapping
from core.labs.features.visual_models.application import select_visual_model, store_asset
from core.labs.features.visual_models.application.reference import station_type_reference_key
from core.labs.features.visual_models.contracts import AssetDetails
from core.labs.features.visual_models.rack_models import is_rack_model, sized_rack_shell_key
from core.labs.features.visual_models.tests.test_library import glb
from core.labs.models import Bench, Room, RoomSlot, Station
from core.labs.models.resource.location.station import StationKind, StationType
from core.labs.models.visual_models import VisualModelAsset
from tests.factories import BenchFactory, ComputingEquipmentFactory, UserFactory, grant_labs_role

pytestmark = pytest.mark.django_db

RACK_TYPE_NAME = "ST-TYPE-001 42U Test Rack"


class MemoryStorage:
    def save(self, content: bytes) -> str:
        return "visual_models/test.glb"

    def delete(self, name: str) -> None:
        pass


def _reference_asset(key: str) -> VisualModelAsset:
    asset, _ = store_asset(glb(extras={"key": key}), AssetDetails(name=f"Reference · {key}"), storage=MemoryStorage())
    VisualModelAsset.objects.filter(pk=asset.pk).update(reference_key=key)
    asset.refresh_from_db()
    return asset


@pytest.fixture
def actor():
    return UserFactory.create(is_superuser=True)


@pytest.fixture
def rack_type(actor):
    return create_station_type(actor=actor, name=RACK_TYPE_NAME)


@pytest.fixture
def station(actor, rack_type):
    return create_station(
        actor=actor, sku="TS-001", name="Test Station 001", type_id=rack_type.pk, width_mm=600, depth_mm=1070
    )


def _mount(actor, station, unit, height):
    equipment = ComputingEquipmentFactory.create()
    return place_equipment(
        PlaceEquipmentInput(
            equipment_id=equipment.pk,
            station_id=station.pk,
            rack_unit=unit,
            rack_unit_height=height,
            rack_face="front",
        ),
        actor=actor,
    )


# --- Kind and rack height from the data ----------------------------------------------------------------------


@pytest.mark.parametrize(
    ("name", "expected"),
    [
        (RACK_TYPE_NAME, ("rack", 42)),
        ("48 U network rack", ("rack", 48)),
        ("HIL simulator", ("rack", None)),
        ("Rack 99U", ("rack", None)),  # outside 1..60: no height is better than a wrong one
        ("Lab workbench", ("table", None)),
        ("Safety cabinet 12U", ("cabinet", None)),  # units only for racks
        ("Wire shelving", ("shelf", None)),
        ("Test", ("generic", None)),
    ],
)
def test_classify_station_type_reads_kind_and_units_from_the_name(name, expected):
    assert classify_station_type(name) == expected


def test_type_kind_is_read_from_the_name_unless_given(actor, rack_type):
    assert (rack_type.kind, rack_type.default_rack_units) == (StationKind.RACK, 42)
    explicit = create_station_type(actor=actor, name="Bay 7", kind="rack", default_rack_units=45)
    assert (explicit.kind, explicit.default_rack_units) == ("rack", 45)
    with pytest.raises(ValidationError):
        create_station_type(actor=actor, name="Desk", kind="table", default_rack_units=42)
    # Changing the kind away from rack drops the height; the database refuses a height on another kind.
    changed = update_station_type(type_id=explicit.pk, actor=actor, kind="table")
    assert changed.default_rack_units is None
    with pytest.raises(IntegrityError), transaction.atomic():
        StationType.objects.filter(pk=explicit.pk).update(default_rack_units=42)


def test_station_takes_the_type_rack_height_when_it_has_none(actor, rack_type, station):
    assert station.rack_units == 42
    own = create_station(actor=actor, sku="TS-002", name="Own height", type_id=rack_type.pk, rack_units=24)
    assert own.rack_units == 24  # a set height is never replaced
    plain = create_station(actor=actor, sku="TS-003", name="No type")
    assert plain.rack_units is None
    moved = update_station(station_id=plain.pk, actor=actor, type_id=rack_type.pk)
    assert moved.rack_units == 42
    table_type = create_station_type(actor=actor, name="Lab workbench")
    table = create_station(actor=actor, sku="TS-004", name="Table", type_id=table_type.pk)
    assert table.rack_units is None  # table stations behave as before


def test_rack_height_never_shrinks_below_mounted_equipment(actor, station):
    _mount(actor, station, 40, 2)
    with pytest.raises(ValidationError):
        update_station(station_id=station.pk, actor=actor, rack_units=24)


def test_station_and_type_api_expose_the_kind(actor, rack_type, station):
    user: Any = UserFactory()
    grant_labs_role(user, "coord")
    client = APIClient()
    client.force_authenticate(user=user)
    detail = client.get(f"/api/labs/stations/{station.pk}").json()["data"]
    assert detail["type"] == {"id": rack_type.pk, "name": RACK_TYPE_NAME}
    assert detail["kind"] == {"value": "rack", "label": "Rack"}
    assert detail["rack_units"] == 42
    type_detail = client.get(f"/api/labs/station-types/{rack_type.pk}").json()["data"]
    assert (type_detail["kind"]["value"], type_detail["default_rack_units"]) == ("rack", 42)
    created = client.post("/api/labs/station-types", {"name": "Bay 9 45U rack"}, format="json").json()["data"]
    assert (created["kind"]["value"], created["default_rack_units"]) == ("rack", 45)


# --- Reference models -----------------------------------------------------------------------------------------


def test_rack_types_default_to_a_sized_rack_shell():
    assert station_type_reference_key(RACK_TYPE_NAME, "rack", 42) == "server-rack-42u-600x1200"
    assert station_type_reference_key("48U Rack", "rack", 48) == "server-rack-48u-600x1200"
    assert station_type_reference_key("Network rack", "rack", 45) == "network-rack-45u-800x1000"
    assert station_type_reference_key("12U rack", "rack", 12) == "open-frame-rack-12u"
    # Small racks take the smallest frame that holds their units.
    assert station_type_reference_key("Bench rack", "rack", 4) == "tabletop-rack-6u"
    assert station_type_reference_key("Wall rack", "rack", 9) == "open-frame-rack-12u"
    assert station_type_reference_key("Test rack", "rack", 15) == "mobile-hil-rack-cart-16u"
    assert station_type_reference_key("Tabletop rack", "rack", None) == "tabletop-rack-6u"
    assert station_type_reference_key("HIL simulator", "rack", None) == "hil-test-rack"
    assert station_type_reference_key("Embedded testbench", "rack", None) == "server-rack-42u-600x1200"
    # Other kinds keep their word match.
    assert station_type_reference_key("Lab workbench", "table", None) == "lab-workbench"


def test_sized_shell_follows_the_station_size():
    assert sized_rack_shell_key(units=42, width_mm=600, depth_mm=1070) == "server-rack-42u-600x1070"
    assert sized_rack_shell_key(units=44, width_mm=800, depth_mm=1180) == "network-rack-45u-800x1200"
    assert sized_rack_shell_key() == "server-rack-42u-600x1200"
    assert is_rack_model("server-rack-42u-600x1200") is True
    assert is_rack_model("embedded-test-rack") is False
    assert is_rack_model("") is None  # uploaded models are trusted


def test_a_cabinet_model_on_a_rack_returns_a_warning(actor, rack_type, station):
    cabinet = _reference_asset("embedded-test-rack")
    shell = _reference_asset("server-rack-42u-600x1070")
    warned = select_visual_model("station-types", rack_type.pk, cabinet.pk, actor=actor)
    assert warned.visual_model_id == cabinet.pk  # saved, not refused
    assert len(warned.warnings) == 1 and "not a rack model" in warned.warnings[0]
    inherited = select_visual_model("stations", station.pk, None, actor=actor)
    assert inherited.warnings  # the station shows the type's cabinet
    fine = select_visual_model("stations", station.pk, shell.pk, actor=actor)
    assert fine.warnings == ()
    table_type = create_station_type(actor=actor, name="Lab workbench")
    assert select_visual_model("station-types", table_type.pk, cabinet.pk, actor=actor).warnings == ()


# --- Placement review -----------------------------------------------------------------------------------------


@pytest.fixture
def placed_room(actor, rack_type):
    room = Room.objects.create(
        sku="LR-001", name="Lab Room 001", layout_rows=1, layout_columns=2, width_m=Decimal("6"), length_m=Decimal("6")
    )
    slots = [
        RoomSlot.objects.create(
            room=room,
            row_index=0,
            col_index=col,
            slot_code=f"S{col}",
            x_mm=1500 + col * 2000,
            y_mm=3000,
            width_mm=600,
            depth_mm=1200,
        )
        for col in range(2)
    ]
    no_height = Station.objects.create(sku="TS-NOU", name="No height", type=rack_type, room=room, slot=slots[0])
    ok = Station.objects.create(sku="TS-OK", name="OK", type=rack_type, room=room, slot=slots[1], rack_units=42)
    return room, no_height, ok


def _codes(result, station):
    entry = next(item for item in result["stations"] if item["station_id"] == station.pk)
    return {finding["code"] for finding in entry["findings"]}


def test_review_flags_a_rack_without_units_and_a_non_rack_model(actor, placed_room):
    room, no_height, ok = placed_room
    result = review_room_placement(room_id=room.pk)
    assert "rack_without_units" in _codes(result, no_height)
    assert "rack_without_units" not in _codes(result, ok)
    cabinet = _reference_asset("embedded-test-rack")
    select_visual_model("stations", ok.pk, cabinet.pk, actor=actor)
    assert "rack_model_not_rack" in _codes(review_room_placement(room_id=room.pk), ok)


# --- Rack shelves ---------------------------------------------------------------------------------------------


def _shelf(actor, station, unit, height=2, **extra):
    return create_bench(
        actor=actor,
        sku=extra.pop("sku", f"SHELF-{unit}"),
        name=extra.pop("name", f"Shelf {unit}"),
        setup_location_id=station.pk,
        rack_unit=unit,
        rack_unit_height=height,
        rack_face="front",
        **extra,
    )


def test_a_shelf_fits_inside_the_rack_and_clear_of_equipment_and_shelves(actor, station):
    shelf = _shelf(actor, station, 10)
    assert (shelf.rack_unit, shelf.rack_unit_height, shelf.rack_face) == (10, 2, "front")
    with pytest.raises(ValidationError, match="42 U"):
        _shelf(actor, station, 42)
    with pytest.raises(ValidationError, match="another shelf"):
        _shelf(actor, station, 11)
    _mount(actor, station, 20, 2)
    with pytest.raises(ValidationError, match="mounted equipment"):
        _shelf(actor, station, 21)
    with pytest.raises(ValidationError, match="rack shelf"):
        _mount(actor, station, 9, 2)  # reaches unit 10, the shelf's bottom
    _mount(actor, station, 12, 1)  # right above the shelf


def test_the_database_refuses_overlapping_shelves(actor, station):
    _shelf(actor, station, 5)
    other = BenchFactory.create(setup_location=station)
    with pytest.raises(IntegrityError), transaction.atomic():
        Bench.objects.filter(pk=other.pk).update(rack_unit=6, rack_unit_height=1, rack_face="rear")
    with pytest.raises(IntegrityError), transaction.atomic():
        Bench.objects.filter(pk=other.pk).update(rack_unit=1)  # half a position


def test_a_shelf_needs_a_rack_height_and_moves_clear_it(actor, station):
    plain = create_station(actor=actor, sku="NO-U", name="No height")
    with pytest.raises(ValidationError, match="rack height"):
        _shelf(actor, plain, 1)
    shelf = _shelf(actor, station, 3)
    moved = update_bench(bench_id=shelf.pk, actor=actor, setup_location_id=plain.pk)
    assert (moved.rack_unit, moved.rack_unit_height, moved.rack_face) == (None, None, "")
    _shelf(actor, station, 30)
    with pytest.raises(ValidationError, match="shelf"):
        update_station(station_id=station.pk, actor=actor, rack_units=24)


def test_benches_on_tables_are_unchanged(actor):
    table_type = create_station_type(actor=actor, name="Lab workbench")
    table = create_station(actor=actor, sku="TBL", name="Table", type_id=table_type.pk)
    bench = create_bench(actor=actor, sku="TB-1", name="Table bench", setup_location_id=table.pk)
    assert (bench.rack_unit, bench.rack_face) == (None, "")


def test_shelf_equipment_counts_toward_rack_load_power_and_units(actor, station):
    shelf = _shelf(actor, station, 10, sku="TB-001", name="Test Bench 001")
    device = ComputingEquipmentFactory.create(power_draw_w=350, weight_kg=Decimal("12.5"))
    place_equipment(PlaceEquipmentInput(equipment_id=device.pk, bench_id=shelf.pk), actor=actor)
    _mount(actor, station, 1, 2)
    totals = station_installed_totals(station_ids=[station.pk])[station.pk]
    assert totals["power_w"] >= 350 and totals["weight_kg"] >= 12.5
    mapping = get_resource_mapping(resource_type="stations", resource_id=station.pk)
    assert mapping is not None
    data = mapping["data"]
    assert data["stations"][0]["type"]["kind"] == "rack"
    assert data["stations"][0]["capacity"]["rack_units_used"] == 4  # 2 U mounted + 2 U shelf
    bench_row = next(row for row in data["benches"] if row["id"] == shelf.pk)
    assert bench_row["rack"] == {"rack_unit": 10, "rack_unit_height": 2, "rack_face": "front"}


def test_bench_api_writes_a_shelf_position_all_or_nothing(actor, station):
    user: Any = UserFactory(is_superuser=True)
    client = APIClient()
    client.force_authenticate(user=user)
    created = client.post(
        "/api/labs/benches",
        {
            "sku": "API-SHELF",
            "name": "API shelf",
            "setup_location_id": station.pk,
            "rack_unit": 7,
            "rack_unit_height": 1,
            "rack_face": "rear",
        },
        format="json",
    )
    assert created.status_code == 201, created.json()
    assert created.json()["data"]["rack_unit"] == 7
    half = client.post(
        "/api/labs/benches",
        {"sku": "API-HALF", "name": "Half", "setup_location_id": station.pk, "rack_unit": 9},
        format="json",
    )
    assert half.status_code in (400, 422)


def test_a_type_created_by_name_alone_reads_its_kind_from_the_name(actor):
    """The reference-data API and the workbook import send only a name: "42U Test Rack" is still a 42 U rack."""
    user: Any = UserFactory(is_superuser=True)
    client = APIClient()
    client.force_authenticate(user=user)
    response = client.post(
        "/api/labs/locations/reference-data/station-types",
        {"name": RACK_TYPE_NAME},
        format="json",
        HTTP_IDEMPOTENCY_KEY="type-kind-1",
    )
    assert response.status_code == 201, response.content
    created = StationType.objects.get(name=RACK_TYPE_NAME)
    assert (created.kind, created.default_rack_units) == (StationKind.RACK, 42)
    station = create_station(actor=actor, sku="TS-010", name="From reference data", type_id=created.pk)
    assert station.rack_units == 42
    # A kind someone chose is kept: only a new, name-only generic type is read from its name.
    explicit = create_station_type(actor=actor, name="Spare rack shelf", kind="generic")
    assert explicit.kind == StationKind.GENERIC


def test_classify_station_types_lists_then_repairs_types_stored_as_generic(actor):
    stored = StationType.objects.bulk_create([StationType(name=RACK_TYPE_NAME), StationType(name="Misc")])
    rack_type = stored[0]
    StationType.objects.filter(pk=rack_type.pk).update(kind=StationKind.GENERIC, default_rack_units=None)
    station = Station.objects.create(sku="TS-011", name="Test Station 001", type=rack_type)
    own = Station.objects.create(sku="TS-012", name="Own height", type=rack_type, rack_units=24)

    listed = audit_station_type_kinds()
    assert [(row.name, row.kind, row.default_rack_units) for row in listed] == [(RACK_TYPE_NAME, "rack", 42)]
    rack_type.refresh_from_db()
    assert rack_type.kind == StationKind.GENERIC  # listing changes nothing

    out = StringIO()
    call_command("classify_station_types", "--fix", stdout=out)
    rack_type.refresh_from_db()
    station.refresh_from_db()
    own.refresh_from_db()
    assert (rack_type.kind, rack_type.default_rack_units) == (StationKind.RACK, 42)
    assert station.rack_units == 42
    assert own.rack_units == 24  # a set height is never replaced
    assert "kind set to rack, 42 U" in out.getvalue()
    out = StringIO()
    call_command("classify_station_types", stdout=out)
    assert "Every station type" in out.getvalue()


def test_startup_provisioning_repairs_stored_types_once(actor):
    """No command to run: provisioning repairs the stored types, and only once, so a later hand-set kind stays."""
    rack_type = StationType.objects.bulk_create([StationType(name=RACK_TYPE_NAME)])[0]
    station = Station.objects.create(sku="TS-013", name="Test Station 001", type=rack_type)

    call_command("provision_reference_data", stdout=StringIO())
    rack_type.refresh_from_db()
    station.refresh_from_db()
    assert (rack_type.kind, rack_type.default_rack_units, station.rack_units) == (StationKind.RACK, 42, 42)

    update_station_type(type_id=rack_type.pk, actor=actor, kind="generic")
    provision_station_type_kinds(using="default")
    rack_type.refresh_from_db()
    assert rack_type.kind == StationKind.GENERIC  # chosen after the repair: kept


# --- Audit and repair ------------------------------------------------------------------------------------------


def test_audit_lists_then_repairs_test_station_001(actor, rack_type):
    cabinet = _reference_asset("embedded-test-rack")
    _reference_asset("server-rack-42u-600x1070")
    station = Station.objects.create(
        sku="TS-001", name="Test Station 001", type=rack_type, width_mm=600, depth_mm=1070, visual_model=cabinet
    )
    bench = BenchFactory.create(name="Test Bench 001", setup_location=station)

    listed = audit_rack_stations(place_shelves=True)
    assert [row.station_id for row in listed] == [station.pk]
    assert len(listed[0].problems) == 3 and not listed[0].fixes
    station.refresh_from_db()
    assert station.rack_units is None  # listing changes nothing

    out = StringIO()
    call_command("audit_rack_stations", "--fix", "--place-shelves", stdout=out)
    station.refresh_from_db()
    bench.refresh_from_db()
    assert station.rack_units == 42
    assert station.visual_model.reference_key == "server-rack-42u-600x1070"
    assert (bench.rack_unit, bench.rack_unit_height) == (1, 2)
    assert "rack_units set to 42" in out.getvalue()
    out = StringIO()
    call_command("audit_rack_stations", "--place-shelves", stdout=out)
    assert "Every rack station" in out.getvalue()
