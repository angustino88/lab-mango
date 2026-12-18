"""Geometry and articulation of the fourth batch's desk peripherals."""

import pytest

from core.labs.features.visual_models.reference_models import (
    DESK_PERIPHERALS,
    REFERENCE_MODELS,
    _keyboard_layout,
    build_reference_asset,
)

from .test_reference_models import _bounds, _texture_sizes, _triangles

DESK_MODELS = {model.key: model for model in REFERENCE_MODELS if model.key in {row[0] for row in DESK_PERIPHERALS}}


@pytest.mark.parametrize(
    ("key", "dimensions_mm"),
    [
        ("full-size-keyboard", (440, 35, 135)),
        ("compact-keyboard", (355, 35, 130)),
        ("optical-mouse", (66, 38, 120)),
        ("usb-c-power-adapter", (66, 30, 66)),
        ("desktop-power-brick", (150, 35, 70)),
        ("wall-plug-dc-adapter", (48, 40, 75)),
        ("usb-c-dock", (200, 28, 80)),
        ("multiport-gan-charger", (72, 32, 72)),
        ("monitor-webcam", (95, 44, 25)),  # clip adds 14 mm to the camera head
        ("barcode-scanner-stand", (82, 184, 114)),
        ("desktop-rfid-reader", (100, 20, 70)),
        ("desktop-kvm-switch", (220, 45, 110)),
        ("portable-monitor", (360, 230, 10)),
        ("dual-monitor-arm", (900, 480, 300)),
        ("desktop-ups-tower", (100, 230, 370)),
        ("cable-extension-reel", (290, 330, 200)),
        ("din-rail-power-supply", (63, 125, 114)),
    ],
)
def test_desk_model_dimensions_and_detail(key, dimensions_mm):
    room, _ = build_reference_asset(DESK_MODELS[key])
    room_data, low, high = _bounds(room)
    assert tuple((b - a) * 1000 for a, b in zip(low, high, strict=True)) == pytest.approx(dimensions_mm, abs=2)
    assert 1000 <= _triangles(room_data) <= 3000
    detail, _ = build_reference_asset(DESK_MODELS[key], detail="detail")
    detail_data, _, _ = _bounds(detail)
    assert 2000 <= _triangles(detail_data) <= 20_000
    assert max(_texture_sizes(detail, detail_data)) == 2048


@pytest.mark.parametrize(("compact", "keys"), [(False, 104), (True, 87)])
def test_keyboard_has_ansi_layout(compact, keys):
    layout = list(_keyboard_layout(compact))
    assert len(layout) == keys
    by_label = {label: column for label, column, *_ in layout if label in {"Q", "W", "E"}}
    assert by_label["Q"] + 1 == by_label["W"] == by_label["E"] - 1


def test_dual_monitor_arm_mounts_follow_the_nested_heads():
    content, spec = build_reference_asset(DESK_MODELS["dual-monitor-arm"], detail="detail")
    model, _, _ = _bounds(content)
    indices = {node["name"]: index for index, node in enumerate(model["nodes"])}
    for side in ("left", "right"):
        shoulder, elbow, head = (f"{part}_{side}" for part in ("arm", "elbow", "head"))
        assert indices[elbow] in model["nodes"][indices[shoulder]]["children"]
        assert indices[head] in model["nodes"][indices[elbow]]["children"]
        display = next(item for item in spec["compartments"] if item["id"] == f"display_{side}")
        assert display["attach_to_node"] == head
        assert display["holds"] == "Display"
        assert display["mount_model"] == "vesa-monitor"


def test_mouse_shell_meets_lower_moulding_around_the_full_perimeter():
    mouse = DESK_MODELS["optical-mouse"].build()
    shell = mouse.meshes["moulded_slate"]
    base = mouse.meshes["moulded_charcoal"]
    edges: dict[tuple[int, int], int] = {}
    for a, b, c in zip(shell.indices[::3], shell.indices[1::3], shell.indices[2::3], strict=True):
        for start, end in ((a, b), (b, c), (c, a)):
            edge = (min(start, end), max(start, end))
            edges[edge] = edges.get(edge, 0) + 1
    rim = {shell.positions[i] for edge, incidence in edges.items() if incidence == 1 for i in edge}
    assert rim
    assert all(incidence <= 2 for incidence in edges.values())
    assert rim == {position for position in base.positions if position[1] == 0.008}


def test_webcam_shutter_parks_off_the_lens_and_closes_over_it():
    webcam = DESK_MODELS["monitor-webcam"].build()
    _, pivot, shutter = next(part for part in webcam.parts if part[0] == "shutter")
    assert webcam.storage_spec is not None
    motion = next(actuator for actuator in webcam.storage_spec["actuators"] if actuator["node"] == "shutter")
    assert motion["kind"] == "slide" and motion["axis"] == "x"
    plate = shutter.meshes["moulded_charcoal"]
    left = pivot[0] + min(x for x, _, _ in plate.positions)
    right = pivot[0] + max(x for x, _, _ in plate.positions)
    lens_radius = 0.008
    assert right < -lens_radius
    assert left + motion["travel_m"] < -lens_radius and right + motion["travel_m"] > lens_radius
