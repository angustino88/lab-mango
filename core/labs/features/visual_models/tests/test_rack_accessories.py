import pytest

from core.labs.features.visual_models.rack_models import RACK_MODEL_KEYS
from core.labs.features.visual_models.reference_models import (
    RACK_ACCESSORIES_BATCH_4,
    RACK_DEVICES,
    REFERENCE_MODELS,
    U_PITCH,
    build_reference_asset,
)

from .test_reference_models import _bounds, _texture_sizes, _triangles

MODELS = {model.key: model for model in REFERENCE_MODELS}


@pytest.mark.parametrize("key", [key for key, _, _ in RACK_ACCESSORIES_BATCH_4])
def test_rack_accessory_budgets_and_decals(key):
    room, _ = build_reference_asset(MODELS[key])
    detail, _ = build_reference_asset(MODELS[key], detail="detail")
    room_data, _, _ = _bounds(room)
    detail_data, _, _ = _bounds(detail)
    assert 1000 <= _triangles(room_data) <= (6000 if key in RACK_MODEL_KEYS else 3000)
    assert (8000 if key in RACK_MODEL_KEYS else 4000) <= _triangles(detail_data) <= 40_000
    assert max(_texture_sizes(detail, detail_data)) == 2048


@pytest.mark.parametrize(
    ("key", "units", "size"),
    [
        ("wall-mount-rack-9u", 9, (0.6, 0.5, 0.45)),
        ("two-post-relay-rack-45u", 45, (0.52, 2.134, 0.38)),
    ],
)
def test_new_frames_have_rails_matching_the_rack_zone(key, units, size):
    assert key in RACK_MODEL_KEYS
    for level in ("room", "detail"):
        content, _ = build_reference_asset(MODELS[key], detail=level)
        gltf, low, high = _bounds(content)
        assert tuple(b - a for a, b in zip(low, high, strict=True)) == pytest.approx(size, abs=0.002)
        zone = gltf["asset"]["extras"]["labmango_rack"]
        assert zone["units"] == units
        assert zone["u_top_m"] - zone["u_bottom_m"] == pytest.approx(units * U_PITCH, abs=1e-6)
        rail = next(i for i, material in enumerate(gltf["materials"]) if material["name"] == "rail")
        mesh = next(p for p in gltf["meshes"][0]["primitives"] if p["material"] == rail)
        bounds = gltf["accessors"][mesh["attributes"]["POSITION"]]
        assert (bounds["min"][1], bounds["max"][1]) == pytest.approx((zone["u_bottom_m"], zone["u_top_m"]), abs=1e-6)


def test_wall_mount_rack_door_covers_bay_and_side_panels_detach():
    _, spec = build_reference_asset(MODELS["wall-mount-rack-9u"])
    (bay,) = spec["compartments"]
    assert bay["door_nodes"] == ["door_front"]
    door, left, right = spec["actuators"]
    assert (door["kind"], door["axis"], door["open_angle_deg"]) == ("hinge", "y", -110)
    assert door["covers_compartments"] == [bay["id"]]
    assert (left["kind"], left["axis"], left["travel_m"]) == ("detach", "x", -0.28)
    assert (right["kind"], right["axis"], right["travel_m"]) == ("detach", "x", 0.28)


@pytest.mark.parametrize(
    ("key", "kind", "node", "travel"),
    [
        ("rack-cantilever-shelf-1u", "shelf", None, None),
        ("rack-lockable-drawer-3u", "drawer", "drawer_01", 0.4),
        ("rack-keyboard-drawer-1u", "tray", "tray_keyboard", 0.45),
    ],
)
def test_rack_storage_follows_the_drawer(key, kind, node, travel):
    _, spec = build_reference_asset(MODELS[key])
    (compartment,) = spec["compartments"]
    assert compartment["kind"] == kind
    assert compartment["attach_to_node"] == node
    if travel is None:
        assert spec["actuators"] == []
    else:
        (actuator,) = spec["actuators"]
        assert (actuator["node"], actuator["kind"], actuator["axis"], actuator["travel_m"]) == (
            node,
            "slide",
            "z",
            travel,
        )
        assert actuator["compartment_id"] == compartment["id"]


def test_cable_manager_hinges_out_and_pdu_is_zero_u():
    _, spec = build_reference_asset(MODELS["rack-cable-manager-1u"])
    assert spec["compartments"] == []
    (cover,) = spec["actuators"]
    assert (cover["node"], cover["kind"], cover["axis"], cover["open_angle_deg"]) == ("cover", "hinge", "x", 105)
    assert RACK_DEVICES["rack-vertical-pdu-0u"][:2] == (0, 0.060)
