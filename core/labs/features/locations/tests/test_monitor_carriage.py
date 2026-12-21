"""Monitor carriages of the embedded test rack: a monitor-only tier, listed only once a monitor is on the bench."""

import pytest
from django.utils import timezone
from rest_framework.test import APIClient

from core.labs.features.equipment.queries.bench_layout import rack_compartment_surfaces
from core.labs.features.resource_mappings.queries import list_bench_mappings
from core.labs.features.visual_models.application import store_asset
from core.labs.features.visual_models.contracts import AssetDetails
from core.labs.features.visual_models.reference_models import (
    REFERENCE_MODELS,
    build_reference_asset,
    embedded_test_rack,
)
from core.labs.features.visual_models.storage_spec import InvalidStorageSpec, validate_storage_spec
from core.labs.features.visual_models.tests.test_library import MemoryStorage
from core.labs.models import Bench, Equipment, EquipmentAssignment, Room, Station, StationSlot, StationType
from tests.factories import (
    ComputingEquipmentFactory,
    EquipmentCategoryFactory,
    EquipmentKindFactory,
    UserFactory,
    grant_labs_role,
)

pytestmark = pytest.mark.django_db

CARRIAGES = ["monitor_left", "monitor_right"]


@pytest.fixture
def test_rack_asset():
    model = next(item for item in REFERENCE_MODELS if item.key == "embedded-test-rack")
    content, spec = build_reference_asset(model)
    asset, _ = store_asset(
        content,
        AssetDetails(name=model.name, surface=model.surface),
        storage=MemoryStorage(),
        reference_key=model.key,
        storage_spec=spec,
    )
    return asset


@pytest.fixture
def rack_bench(test_rack_asset):
    rack_type = StationType.objects.create(name="Embedded test rack", kind="rack", default_rack_units=42)
    room = Room.objects.create(sku="LAB-ROOM", name="Lab")
    rack = Station.objects.create(sku="ETR-1", name="Test Rack", room=room, type=rack_type, visual_model=test_rack_asset)
    slot = StationSlot.objects.create(station=rack, position_index=1, slot_code="S1")
    return Bench.objects.create(sku="ETR-BN", name="Test Rack Bench", setup_location=rack, station_slot=slot)


@pytest.fixture
def client():
    api = APIClient()
    api.force_authenticate(user=grant_labs_role(UserFactory(), "coord"))
    return api


def assign(bench, equipment):
    EquipmentAssignment.objects.create(equipment=equipment, bench=bench, assigned_at=timezone.now())
    return equipment


def monitor(sku="MON-1"):
    display = EquipmentCategoryFactory(name="Display", definition="Monitors and displays")
    return Equipment.objects.create(sku=sku, name="Monitor", kind=EquipmentKindFactory(name="Monitor", category=display))


def layout(client, bench):
    response = client.get(f"/api/labs/benches/{bench.pk}/layout")
    assert response.status_code == 200, response.data
    return response.json()["data"]


def save(client, bench, previous, equipment, position):
    item = next(row for row in previous["items"] if row["equipment_id"] == equipment.pk)
    body = {
        "version": previous["version"],
        "revision": previous["revision"],
        "items": [{"equipment_id": equipment.pk, "assignment_id": item["assignment_id"], "position": position}],
    }
    return client.put(f"/api/labs/benches/{bench.pk}/layout", body, format="json")


def test_the_carriages_hold_displays_and_slide_with_their_carriage():
    model = next(item for item in REFERENCE_MODELS if item.key == "embedded-test-rack")
    _, spec = build_reference_asset(model)
    carriages = [c for c in spec["compartments"] if c["id"] in CARRIAGES]
    assert [(c["holds"], c["attach_to_node"], c["width_mm"]) for c in carriages] == [
        ("Display", "monitor_left_screen", 620),
        ("Display", "monitor_right_screen", 620),
    ]
    # They come last, so the other tiers keep their levels whether or not the carriages are shown.
    assert [c["id"] for c in spec["compartments"][-2:]] == CARRIAGES
    slides = {
        a["node"]: (a["compartment_id"], a["group"], a["exclusive"])
        for a in spec["actuators"]
        if a["node"] in CARRIAGES
    }
    # Both carriages move together, and they and the keyboard tray stay out while other drawers open.
    assert slides == {
        "monitor_left": ("monitor_left", "monitors", False),
        "monitor_right": ("monitor_right", "monitors", False),
    }
    keyboard = next(a for a in spec["actuators"] if a["node"] == "keyboard_tray")
    assert keyboard["exclusive"] is False and "group" not in keyboard


def test_a_monitor_folds_flat_in_the_rack_and_stands_up_when_its_carriage_is_out():
    """A rack console drawer: pushed in, the monitor lies flat inside the rail; pulled out, it stands on its hinge
    in front of the cabinet, as in the rack's original design: under the control buttons, above the keyboard tray.
    """
    carriages = {name: (pivot, part) for name, pivot, part in embedded_test_rack().parts if name in CARRIAGES}
    _, spec = build_reference_asset(next(item for item in REFERENCE_MODELS if item.key == "embedded-test-rack"))
    actuators = {a["node"]: a for a in spec["actuators"]}
    crossbar_bottom = 0.08 + 1.54 - 0.032  # orange boxes, 64 mm tall around 1.540 m above the carcass base
    keyboard_lip_top = 0.08 + 0.95
    rail_cap_bottom = 0.08 + 1.365
    cabinet_front = 0.35
    for carriage in (c for c in spec["compartments"] if c["id"] in CARRIAGES):
        pivot, part = carriages[carriage["id"]]
        [(screen, hinge, tilt)] = part.parts
        assert carriage["attach_to_node"] == screen
        assert tilt.rest_rotation_deg == (-90.0, 0.0, 0.0)
        assert actuators[screen] == {
            "node": screen,
            "kind": "hinge",
            "axis": "x",
            "open_angle_deg": 90.0,
            "covers_compartments": [],
            "requires": [carriage["id"]],
            "linked": True,
        }
        hinge_y = pivot[1] + hinge[1]
        # Folded: 60 mm of monitor on its back plate, under the rail's top cap, and inside the cabinet.
        assert hinge_y + 0.060 < rail_cap_bottom
        assert pivot[2] + hinge[2] + carriage["height_mm"] / 2000 <= cabinet_front + 1e-9
        # Standing, out: the panel's back on the plate, in front of the cabinet, clear above and below.
        assert carriage["surface_origin_m"][2] - carriage["depth_mm"] / 2000 == pytest.approx(0.0)
        assert pivot[2] + actuators[carriage["id"]]["travel_m"] + hinge[2] > cabinet_front
        floor = hinge_y + carriage["surface_origin_m"][1]
        assert floor - keyboard_lip_top > 0.14  # room to see and reach the keyboard tray (rack.glb leaves 160 mm)
        assert floor + carriage["height_mm"] / 1000 < crossbar_bottom


def test_linked_needs_requires_and_schema_version_2():
    base = {
        "schema_version": 2,
        "compartments": [],
        "actuators": [
            {"node": "carriage", "kind": "slide", "axis": "z", "travel_m": 0.25},
            {"node": "screen", "kind": "hinge", "axis": "x", "open_angle_deg": 90, "requires": ["carriage"]},
        ],
    }
    linked = {**base["actuators"][1], "linked": True}
    assert validate_storage_spec({**base, "actuators": [base["actuators"][0], linked]})["actuators"][1]["linked"]
    assert "linked" not in validate_storage_spec(base)["actuators"][1]
    for bad in ({**linked, "requires": []}, {**linked, "linked": "yes"}):
        with pytest.raises(InvalidStorageSpec):
            validate_storage_spec({**base, "actuators": [base["actuators"][0], bad]})
    with pytest.raises(InvalidStorageSpec):
        validate_storage_spec(
            {
                "schema_version": 1,
                "compartments": [],
                "actuators": [{"node": "door", "kind": "hinge", "axis": "y", "open_angle_deg": 90, "linked": False}],
            }
        )


def test_group_and_exclusive_need_schema_version_2_and_valid_values():
    slide = {"node": "carriage", "kind": "slide", "axis": "z", "travel_m": 0.25}
    spec = {"schema_version": 2, "compartments": [], "actuators": [{**slide, "group": "monitors", "exclusive": False}]}
    assert validate_storage_spec(spec)["actuators"][0] == {
        **slide,
        "compartment_id": None,
        "requires": [],
        "group": "monitors",
        "exclusive": False,
    }
    assert (
        "exclusive" not in validate_storage_spec({**spec, "actuators": [{**slide, "exclusive": True}]})["actuators"][0]
    )
    hinge = {"node": "door", "kind": "hinge", "axis": "y", "open_angle_deg": 90}
    for bad in ({**slide, "group": "Monitors!"}, {**slide, "exclusive": "no"}, {**hinge, "exclusive": False}):
        with pytest.raises(InvalidStorageSpec):
            validate_storage_spec({**spec, "actuators": [bad]})
    with pytest.raises(InvalidStorageSpec):
        validate_storage_spec({"schema_version": 1, "compartments": [], "actuators": [{**slide, "group": "monitors"}]})


def test_holds_must_be_a_category_name():
    base = {
        "schema_version": 1,
        "compartments": [
            {
                "id": "carriage",
                "label": "Carriage",
                "kind": "tray",
                "width_mm": 600,
                "depth_mm": 250,
                "height_mm": 450,
                "attach_to_node": None,
                "surface_origin_m": [0, 0, 0],
                "door_nodes": [],
            }
        ],
        "actuators": [],
    }
    assert "holds" not in validate_storage_spec(base)["compartments"][0]
    held = {**base, "compartments": [{**base["compartments"][0], "holds": " Display "}]}
    assert validate_storage_spec(held)["compartments"][0]["holds"] == "Display"
    with pytest.raises(InvalidStorageSpec):
        validate_storage_spec({**base, "compartments": [{**base["compartments"][0], "holds": ""}]})


def test_the_carriage_tiers_appear_only_once_a_monitor_is_on_the_bench(rack_bench, client):
    pc = assign(rack_bench, ComputingEquipmentFactory())
    before = layout(client, rack_bench)
    ids = [s["compartment_id"] for s in before["surfaces"]]
    assert not set(CARRIAGES) & set(ids)
    assert {s["holds"] for s in before["surfaces"]} == {None}
    mapping = list_bench_mappings(bench_id=rack_bench.pk)["data"]["benches"]
    assert not set(CARRIAGES) & {
        s["compartment_id"] for s in next(b for b in mapping if b["id"] == rack_bench.pk)["surfaces"]
    }

    screen = assign(rack_bench, monitor())
    after = layout(client, rack_bench)
    carriages = [s for s in after["surfaces"] if s["compartment_id"] in CARRIAGES]
    assert [(s["holds"], s["level"]) for s in carriages] == [("Display", len(ids)), ("Display", len(ids) + 1)]
    # The other tiers keep their levels.
    assert [s for s in after["surfaces"] if s["compartment_id"] not in CARRIAGES] == before["surfaces"]
    assert {i["equipment_id"]: i["category"] for i in after["items"]}[screen.pk] == "Display"
    mapping = list_bench_mappings(bench_id=rack_bench.pk)["data"]["benches"]
    shown = {s["compartment_id"] for s in next(b for b in mapping if b["id"] == rack_bench.pk)["surfaces"]}
    assert set(CARRIAGES) <= shown

    # Only the monitor may go on a carriage.
    level = carriages[0]["level"]
    position = {"x_mm": 300, "y_mm": 125, "rotation_deg": 0, "level": level}
    refused = save(client, rack_bench, after, pc, position)
    assert refused.status_code == 422, refused.data
    assert refused.json()["error"]["code"] == "wrong_tier"
    saved = save(client, rack_bench, after, screen, position)
    assert saved.status_code == 200, saved.data
    reopened = {i["equipment_id"]: i for i in layout(client, rack_bench)["items"]}
    assert reopened[screen.pk]["position"] == position
    assert reopened[screen.pk]["is_out_of_bounds"] is False


def test_a_carriage_draws_its_monitor_as_the_stand_less_vesa_model(rack_bench, client):
    from core.labs.features.visual_models.public import visual_render_assets

    assign(rack_bench, monitor())
    # Until the VESA monitor is in the library, the tier names no model and the monitor keeps its own.
    assert {s["mount_visual_model_id"] for s in layout(client, rack_bench)["surfaces"]} == {None}
    model = next(item for item in REFERENCE_MODELS if item.key == "vesa-monitor")
    content, spec = build_reference_asset(model)
    vesa, _ = store_asset(
        content,
        AssetDetails(name=model.name, surface=model.surface),
        storage=MemoryStorage(),
        reference_key=model.key,
        storage_spec=spec,
    )
    mounts = {s["compartment_id"]: s["mount_visual_model_id"] for s in layout(client, rack_bench)["surfaces"]}
    assert mounts == {**dict.fromkeys(mounts), "monitor_left": vesa.pk, "monitor_right": vesa.pk}
    mapping = list_bench_mappings(bench_id=rack_bench.pk)["data"]["benches"]
    tiers = next(b for b in mapping if b["id"] == rack_bench.pk)["surfaces"]
    assert {s["mount_visual_model_id"] for s in tiers if s["compartment_id"] in CARRIAGES} == {vesa.pk}
    # Sending the rack's model sends the model its carriages hang, so a room scene can draw it.
    rack_model = rack_bench.station_slot.station.visual_model_id
    assert {asset["id"] for asset in visual_render_assets({rack_model})} == {rack_model, vesa.pk}


def test_mount_model_must_be_a_model_key():
    compartment = {
        "id": "carriage",
        "label": "Carriage",
        "kind": "tray",
        "width_mm": 600,
        "depth_mm": 250,
        "height_mm": 400,
        "attach_to_node": None,
        "surface_origin_m": [0, 0, 0],
        "door_nodes": [],
    }
    spec = {"schema_version": 1, "compartments": [compartment], "actuators": []}
    assert "mount_model" not in validate_storage_spec(spec)["compartments"][0]
    mounted = {**spec, "compartments": [{**compartment, "mount_model": "vesa-monitor"}]}
    assert validate_storage_spec(mounted)["compartments"][0]["mount_model"] == "vesa-monitor"
    for bad in ("", "VESA monitor", 7):
        with pytest.raises(InvalidStorageSpec):
            validate_storage_spec({**spec, "compartments": [{**compartment, "mount_model": bad}]})


def test_a_rack_without_a_monitor_lists_no_carriage(rack_bench):
    rack = rack_bench.station_slot.station
    assert not set(CARRIAGES) & {s["compartment_id"] for s in rack_compartment_surfaces(rack)}
    assert set(CARRIAGES) <= {s["compartment_id"] for s in rack_compartment_surfaces(rack, {"Display"})}


def test_storage_lists_a_carriage_once_a_monitor_is_stored_and_takes_only_monitors(test_rack_asset, client):
    from core.labs.features.equipment.public import PlaceEquipmentInput, place_equipment

    room = Room.objects.create(sku="STORE", name="Store")
    cabinet = Station.objects.create(sku="ETR-S", name="Test Rack Store", room=room, visual_model=test_rack_asset)
    url = f"/api/labs/stations/{cabinet.pk}/storage-layout"
    actor = grant_labs_role(UserFactory(), "coord")
    pc = ComputingEquipmentFactory()
    place_equipment(
        PlaceEquipmentInput(equipment_id=pc.pk, station_id=cabinet.pk, storage_compartment=""), actor=actor
    )
    data = client.get(url).json()["data"]
    assert not set(CARRIAGES) & {c["id"] for c in data["compartments"]}

    screen = monitor("MON-2")
    place_equipment(
        PlaceEquipmentInput(equipment_id=screen.pk, station_id=cabinet.pk, storage_compartment=""), actor=actor
    )
    data = client.get(url).json()["data"]
    assert set(CARRIAGES) <= {c["id"] for c in data["compartments"]}
    pc_item = next(i for i in data["items"] if i["equipment_id"] == pc.pk)
    body = {
        "version": data["version"],
        "revision": data["revision"],
        "items": [
            {
                "equipment_id": pc.pk,
                "assignment_id": pc_item["assignment_id"],
                "compartment_id": "monitor_left",
                "position": None,
            }
        ],
    }
    refused = client.put(url, body, format="json")
    assert refused.status_code == 422, refused.data
    assert refused.json()["error"]["code"] == "wrong_compartment"


def sized(equipment, width, depth, height):
    equipment.dimensions = {"width_mm": width, "length_mm": depth, "height_mm": height}
    equipment.save(update_fields=["dimensions"])
    return equipment


def test_a_27_inch_monitor_hangs_on_a_carriage_without_its_stand_and_a_32_inch_does_not(rack_bench, client):
    # Recorded with their stands: the depth and height are the stand's, the width is the panel's.
    wide = assign(rack_bench, sized(monitor("MON-27"), 614, 230, 520))
    huge = assign(rack_bench, sized(monitor("MON-32"), 727, 245, 610))
    data = layout(client, rack_bench)
    left = next(s for s in data["surfaces"] if s["compartment_id"] == "monitor_left")
    position = {"x_mm": 310, "y_mm": 125, "rotation_deg": 0, "level": left["level"]}

    saved = save(client, rack_bench, data, wide, position)
    assert saved.status_code == 200, saved.data
    refused = save(client, rack_bench, layout(client, rack_bench), huge, position)
    assert refused.status_code == 422, refused.data
    assert refused.json()["error"]["code"] == "out_of_bounds"


def test_a_device_taller_than_its_tier_is_saved_with_a_height_warning(rack_bench, client):
    tower = assign(rack_bench, sized(ComputingEquipmentFactory(), 210, 520, 450))
    data = layout(client, rack_bench)
    clear = {s["compartment_id"]: s["clear_height_mm"] for s in data["surfaces"]}
    assert clear["bay_base"] == 385 and clear["shelf_top_pc"] == 370 and clear["keyboard_tray"] == 55
    bay = next(s for s in data["surfaces"] if s["compartment_id"] == "bay_base")
    position = {"x_mm": 550, "y_mm": 275, "rotation_deg": 0, "level": bay["level"]}

    # Heights are often a category's typical size, so a tall device is flagged, never refused (as in storage).
    saved = save(client, rack_bench, data, tower, position)
    assert saved.status_code == 200, saved.data
    after = layout(client, rack_bench)
    assert after["warnings"] == [{"code": "height_exceeded", "equipment_ids": [tower.pk]}]
    item = next(i for i in after["items"] if i["equipment_id"] == tower.pk)
    assert (item["position"], item["is_out_of_bounds"]) == (position, False)

    # Lying on its side (210 tall) it fits under the tray above.
    sized(tower, 450, 520, 210)
    assert layout(client, rack_bench)["warnings"] == []


def test_a_monitor_on_a_carriage_has_no_height_warning(rack_bench, client):
    screen = assign(rack_bench, sized(monitor("MON-H"), 614, 230, 520))
    data = layout(client, rack_bench)
    left = next(s for s in data["surfaces"] if s["compartment_id"] == "monitor_left")
    position = {"x_mm": 310, "y_mm": 125, "rotation_deg": 0, "level": left["level"]}
    assert save(client, rack_bench, data, screen, position).status_code == 200
    assert layout(client, rack_bench)["warnings"] == []


def test_a_table_tier_has_no_clear_height(client):
    room = Room.objects.create(sku="ROOM-T", name="Table room")
    table = Station.objects.create(sku="TBL-1", name="Table", room=room)
    slot = StationSlot.objects.create(station=table, position_index=1, slot_code="S1")
    bench = Bench.objects.create(sku="TBL-BN", name="Table bench", setup_location=table, station_slot=slot)
    assert {s["clear_height_mm"] for s in layout(client, bench)["surfaces"]} == {None}


def test_storage_warns_a_device_taller_than_its_compartment_but_not_a_monitor_on_a_carriage():
    from core.labs.features.equipment.surface_geometry import storage_layout_warnings

    model = next(item for item in REFERENCE_MODELS if item.key == "embedded-test-rack")
    _, spec = build_reference_asset(model)
    compartments = {c["id"]: c for c in spec["compartments"]}
    footprint = {"width": 210, "depth": 300}
    items = [
        {"equipment_id": 1, "compartment_id": "bay_base", "height_mm": 450, "footprint_mm": footprint, "position": None},
        {"equipment_id": 2, "compartment_id": "monitor_left", "height_mm": 520, "footprint_mm": footprint, "position": None},
    ]
    assert storage_layout_warnings(items, compartments) == [{"code": "height_exceeded", "equipment_ids": [1]}]
