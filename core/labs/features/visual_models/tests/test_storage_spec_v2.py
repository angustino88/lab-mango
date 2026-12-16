import pytest

from core.labs.features.visual_models.reference_models import REFERENCE_MODELS, build_reference_asset
from core.labs.features.visual_models.storage_spec import InvalidStorageSpec, validate_storage_spec

BAY = {
    "id": "bay",
    "label": "Bay",
    "kind": "locker",
    "width_mm": 480,
    "height_mm": 1800,
    "depth_mm": 900,
    "attach_to_node": None,
    "surface_origin_m": [0, 0.1, 0],
    "door_nodes": ["door"],
}
DOOR = {"node": "door", "kind": "hinge", "axis": "y", "open_angle_deg": -110, "covers_compartments": ["bay"]}


def spec(version: int, *actuators: dict, compartments: list | None = None) -> dict:
    return {
        "schema_version": version,
        "compartments": [BAY] if compartments is None else compartments,
        "actuators": [DOOR, *actuators],
    }


def test_version_1_is_unchanged_and_refuses_version_2_fields():
    assert validate_storage_spec(spec(1))["schema_version"] == 1
    with pytest.raises(InvalidStorageSpec, match="kind"):
        validate_storage_spec(spec(1, {"node": "panel", "kind": "detach", "axis": "x", "travel_m": 0.4}))
    with pytest.raises(InvalidStorageSpec, match="schema_version 2"):
        validate_storage_spec(spec(1, {**DOOR, "node": "lid", "covers_compartments": [], "snap_deg": [90]}))
    with pytest.raises(InvalidStorageSpec, match="1 or 2"):
        validate_storage_spec({**spec(1), "schema_version": 3})


def test_version_2_detach_snap_and_requires():
    normalized = validate_storage_spec(
        spec(
            2,
            {"node": "panel_left", "kind": "detach", "axis": "x", "travel_m": -0.35},
            {"node": "drawer", "kind": "slide", "axis": "z", "travel_m": 0.4},
            {
                "node": "screen",
                "kind": "hinge",
                "axis": "x",
                "open_angle_deg": -100,
                "snap_deg": [-180, -90, -90],
                "requires": ["drawer"],
            },
        )
    )
    assert normalized["schema_version"] == 2
    panel, drawer, screen = normalized["actuators"][1:]
    assert panel == {"node": "panel_left", "kind": "detach", "axis": "x", "travel_m": -0.35, "requires": []}
    assert drawer["requires"] == []
    # A hinge that covers no compartment; snap angles deduplicated, nearest first.
    assert screen["covers_compartments"] == [] and screen["snap_deg"] == [-90.0, -180.0]
    assert screen["requires"] == ["drawer"]


@pytest.mark.parametrize(
    ("actuator", "message"),
    [
        ({"node": "panel", "kind": "detach", "axis": "x", "travel_m": 0}, "travel_m"),
        ({"node": "lid", "kind": "hinge", "axis": "x", "open_angle_deg": 100, "snap_deg": [-90]}, "same way"),
        ({"node": "lid", "kind": "hinge", "axis": "x", "open_angle_deg": 100, "snap_deg": []}, "snap_deg"),
        ({"node": "lid", "kind": "hinge", "axis": "x", "open_angle_deg": 100, "requires": ["nope"]}, "unknown"),
        ({"node": "lid", "kind": "hinge", "axis": "x", "open_angle_deg": 100, "requires": ["lid"]}, "itself"),
    ],
)
def test_version_2_refuses_bad_actuators(actuator, message):
    with pytest.raises(InvalidStorageSpec, match=message):
        validate_storage_spec(spec(2, actuator))


def test_version_2_allows_moving_parts_without_compartments():
    lid = {"node": "lid", "kind": "hinge", "axis": "x", "open_angle_deg": -110}
    normalized = validate_storage_spec({"schema_version": 2, "actuators": [lid]})
    assert normalized["compartments"] == [] and normalized["actuators"][0]["node"] == "lid"
    with pytest.raises(InvalidStorageSpec, match="compartments or actuators"):
        validate_storage_spec({"schema_version": 2, "compartments": [], "actuators": []})
    with pytest.raises(InvalidStorageSpec, match="non-empty"):
        validate_storage_spec({"schema_version": 1, "compartments": [], "actuators": [lid]})


def test_rack_shells_declare_side_panels_that_lift_off():
    model = next(item for item in REFERENCE_MODELS if item.key == "server-rack-42u-600x1200")
    _content, normalized = build_reference_asset(model)
    assert normalized["schema_version"] == 2
    panels = {a["node"]: a for a in normalized["actuators"] if a["kind"] == "detach"}
    assert panels["panel_left"]["travel_m"] < 0 < panels["panel_right"]["travel_m"]
    legacy = next(item for item in REFERENCE_MODELS if item.key == "server-rack")
    assert build_reference_asset(legacy)[1].get("schema_version", 1) == 1
