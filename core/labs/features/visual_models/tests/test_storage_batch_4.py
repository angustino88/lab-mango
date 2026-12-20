"""Mechanical contracts for the fourth batch of storage models."""

import json
import struct

import pytest

from core.labs.features.visual_models.reference_models import REFERENCE_MODELS, build_reference_asset
from core.labs.features.visual_models.storage_spec import validate_storage_spec


@pytest.mark.parametrize(
    ("key", "compartments", "actuators"),
    [
        ("smart-key-cabinet-20", 20, 21),
        ("smart-key-cabinet-50", 10, 1),
        ("mechanical-key-cabinet-48", 1, 1),
        ("smart-asset-locker-12", 12, 12),
        ("laptop-charging-cart-16", 16, 3),
        ("esd-stackable-tote", 1, 2),
        ("esd-component-organizer", 24, 25),
        ("smd-reel-tower", 3, 0),
        ("rolling-hard-case", 1, 2),
        ("lithium-battery-safe-cabinet", 3, 2),
        ("esd-louvre-bin-wall", 22, 0),
        ("esd-garment-locker", 6, 6),
    ],
)
def test_storage_models_have_compartments_and_articulated_parts(key, compartments, actuators):
    model = next(item for item in REFERENCE_MODELS if item.key == key)
    content, spec = build_reference_asset(model)
    gltf = json.loads(content[20 : 20 + struct.unpack_from("<I", content, 12)[0]])
    nodes = {node["name"] for node in gltf["nodes"]}
    assert validate_storage_spec(spec, known_nodes=nodes) == spec
    assert len(spec["compartments"]) == compartments
    assert len(spec["actuators"]) == actuators


def test_twenty_key_cabinet_numbers_bays_and_opens_before_releasing_fobs():
    model = next(item for item in REFERENCE_MODELS if item.key == "smart-key-cabinet-20")
    spec = model.build().storage_spec
    assert spec is not None
    expected = [f"key_{i:02d}" for i in range(1, 21)]
    assert [c["id"] for c in spec["compartments"]] == expected
    door, *fobs = spec["actuators"]
    assert door["covers_compartments"] == expected
    for i, fob in enumerate(fobs, 1):
        assert fob["node"] == f"fob_{i:02d}"
        assert fob["requires"] == ["door"]
        assert (fob["kind"], fob["axis"], fob["travel_m"]) == ("detach", "y", 0.06)
