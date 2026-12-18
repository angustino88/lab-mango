"""Keep the reference model registry, category defaults and bench sizes in step."""

import pytest

from core.labs.features.equipment.surface_geometry import (
    compartment_surfaces,
    dimensions_source,
    equipment_footprint,
    equipment_height_mm,
    fits_surface,
    overlap_warnings,
)
from core.labs.features.visual_models.application.reference import (
    CATEGORY_WORDS,
    PRODUCT_MODEL_WORDS,
    match_reference,
    station_type_reference_key,
)
from core.labs.features.visual_models.catalogue import BATCH_4_PROFILES
from core.labs.features.visual_models.reference_models import REFERENCE_MODELS, build_reference_asset
from core.labs.models.resource.location.station import StationKind


@pytest.mark.parametrize("profile", BATCH_4_PROFILES, ids=lambda profile: profile.key)
def test_batch_4_category_matches_registered_model_and_dimensions(profile):
    assert profile.key in {model.key for model in REFERENCE_MODELS}
    width, depth, height = profile.size_mm
    for label in (*profile.labels, profile.key):
        assert match_reference(label, CATEGORY_WORDS) == profile.key
        assert match_reference(label, PRODUCT_MODEL_WORDS) == profile.key
        assert equipment_footprint({}, label) == {"width": width, "depth": depth}
        assert equipment_height_mm({}, label) == height
        assert dimensions_source({}, label) == "category_typical"


@pytest.mark.parametrize(
    ("label", "units", "key"),
    [
        ("9U wall mount network cabinet", 9, "wall-mount-rack-9u"),
        ("45U two-post relay rack", 45, "two-post-relay-rack-45u"),
        ("Wall mount rack", 12, "open-frame-rack-12u"),
    ],
)
def test_named_rack_stations_keep_their_model(label, units, key):
    assert station_type_reference_key(label, StationKind.RACK, units) == key


def test_keyboard_and_mouse_fit_together_on_embedded_test_rack_tray():
    model = next(model for model in REFERENCE_MODELS if model.key == "embedded-test-rack")
    _, spec = build_reference_asset(model)
    compartment = next(item for item in spec["compartments"] if item["id"] == "keyboard_tray")
    surface = compartment_surfaces([compartment])[0]
    devices = []
    for equipment_id, name, x in [(1, "Keyboard", 240), (2, "Mouse", 510)]:
        footprint = equipment_footprint({}, name)
        position = {"level": 0, "x_mm": x, "y_mm": 80, "rotation_deg": 0}
        assert fits_surface(surface, footprint, position)
        assert equipment_height_mm({}, name) <= compartment["height_mm"]
        devices.append({"equipment_id": equipment_id, "footprint_mm": footprint, "position": position})
    assert overlap_warnings(devices) == []


def test_rack_kvm_defaults_take_precedence_over_the_desktop_switch():
    assert match_reference("Rack KVM Switch", CATEGORY_WORDS) == "rack-kvm-console"
    assert match_reference("ATEN CL5708 KVM switch", PRODUCT_MODEL_WORDS) == "rack-kvm-console"


@pytest.mark.parametrize("label", ["Zebra DS2278-SR", "Zebra DS 2278"])
def test_zebra_ds2278_maps_to_docked_scanner(label):
    assert match_reference(label, PRODUCT_MODEL_WORDS) == "barcode-scanner-stand"
    assert match_reference("Zebra ZD421 label printer", PRODUCT_MODEL_WORDS) == "lab-label-printer"
