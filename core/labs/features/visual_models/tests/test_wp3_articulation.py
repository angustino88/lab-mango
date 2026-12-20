import pytest

from core.labs.features.visual_models.reference_models import REFERENCE_MODELS, build_reference_asset
from core.labs.features.visual_models.storage_spec import extract_storage_spec_from_glb

from .test_reference_models import _bounds


@pytest.mark.parametrize("key", ["laptop-13", "workstation-laptop-16"])
def test_notebook_lid_pivot_folds_screen_toward_base(key):
    model = next(model for model in REFERENCE_MODELS if model.key == key)
    content, spec = build_reference_asset(model)
    assert extract_storage_spec_from_glb(content) == spec
    assert not spec["compartments"]
    (actuator,) = spec["actuators"]
    assert (actuator["node"], actuator["kind"], actuator["axis"], actuator["open_angle_deg"]) == (
        "lid",
        "hinge",
        "x",
        90.0,
    )
    data, low, high = _bounds(content)
    lid = next(node for node in data["nodes"] if node["name"] == "lid")
    _, height, depth = lid["translation"]
    assert height == pytest.approx(0.023)
    assert depth - low[2] == pytest.approx(0.005)
    # A positive quarter-turn places the local +Y screen extent along +Z, within the base.
    assert depth + high[1] - height <= high[2]


@pytest.mark.parametrize(
    ("key", "kind", "node_names"),
    [
        ("lab-workbench", "slide", ("drawer_1", "drawer_2", "drawer_3")),
        ("esd-corner-bench", "slide", ("drawer_1", "drawer_2", "drawer_3")),
        ("hil-operator-workstation", "slide", ("drawer_1", "drawer_2", "drawer_3")),
        ("thermal-chamber", "hinge", ("chamber_door",)),
        ("rf-shielded-test-box", "slide", ("rf_drawer",)),
    ],
)
def test_new_mechanisms_link_to_usable_storage(key, kind, node_names):
    model = next(model for model in REFERENCE_MODELS if model.key == key)
    content, spec = build_reference_asset(model)
    assert extract_storage_spec_from_glb(content) == spec
    data, _, _ = _bounds(content)
    assert set(node_names) <= {node["name"] for node in data["nodes"]}
    assert [a["node"] for a in spec["actuators"]] == list(node_names)
    assert {a["kind"] for a in spec["actuators"]} == {kind}
    if kind == "slide":
        assert [c["attach_to_node"] for c in spec["compartments"]] == list(node_names)
        assert all(c["surface_origin_m"][1] > 0 for c in spec["compartments"])
    else:
        (chamber,) = spec["compartments"]
        assert chamber["door_nodes"] == list(node_names)
        assert spec["actuators"][0]["covers_compartments"] == [chamber["id"]]
