import hashlib
import io
import json
import struct
from pathlib import Path

import pytest
from django.core.management import call_command
from PIL import Image

from core.labs.features.visual_models import surface_maps, textures
from core.labs.features.visual_models.application.reference import match_reference, seed_reference_models
from core.labs.features.visual_models.reference_models import (
    BOARDS,
    DESKTOPS,
    EMBEDDED_BATCH_3,
    FACILITIES,
    MATERIALS,
    RACK_ACCESSORIES_BATCH_4,
    RACK_DEVICE_UNITS,
    RACK_DEVICES,
    RACK_SHELL_CAP,
    RACK_SHELLS,
    REFERENCE_MODELS,
    adaptive_segments,
    build_glb,
    build_reference_asset,
)
from core.labs.features.visual_models.validation import validate_glb
from core.labs.models.resource.equipment.reference_data import EquipmentCategory
from core.labs.models.resource.location.station import StationType
from core.labs.models.visual_models import VisualModelAsset
from tests.factories import EquipmentCategoryFactory

from .test_library import MemoryStorage


def _bounds(content: bytes):
    length = struct.unpack_from("<I", content, 12)[0]
    data = json.loads(content[20 : 20 + length])
    nodes = data.get("nodes", [])
    meshes = data.get("meshes", [])
    accessors = data.get("accessors", [])
    low = [float("inf"), float("inf"), float("inf")]
    high = [float("-inf"), float("-inf"), float("-inf")]

    def rotate(q, v):
        # v + 2w(u x v) + 2u x (u x v), for the unit quaternion q = (u, w).
        x, y, z, w = q
        cx, cy, cz = y * v[2] - z * v[1], z * v[0] - x * v[2], x * v[1] - y * v[0]
        return (
            v[0] + 2 * (w * cx + y * cz - z * cy),
            v[1] + 2 * (w * cy + z * cx - x * cz),
            v[2] + 2 * (w * cz + x * cy - y * cx),
        )

    def walk(node_idx: int, place) -> None:
        node = nodes[node_idx]
        t = node.get("translation", (0.0, 0.0, 0.0))
        q = node.get("rotation")

        def here(v, place=place):
            v = rotate(q, v) if q else v
            return place((v[0] + t[0], v[1] + t[1], v[2] + t[2]))

        if "mesh" in node:
            for prim in meshes[node["mesh"]]["primitives"]:
                acc = accessors[prim["attributes"]["POSITION"]]
                lo, hi = acc["min"], acc["max"]
                for corner in ((a, b, c) for a in (lo[0], hi[0]) for b in (lo[1], hi[1]) for c in (lo[2], hi[2])):
                    p = here(corner)
                    for k in range(3):
                        low[k] = min(low[k], p[k])
                        high[k] = max(high[k], p[k])
        for child_idx in node.get("children", []):
            walk(child_idx, here)

    for root_idx in data["scenes"][data.get("scene", 0)]["nodes"]:
        walk(root_idx, lambda v: v)
    return data, low, high


@pytest.mark.parametrize("model", REFERENCE_MODELS, ids=lambda model: model.key)
def test_reference_models_are_valid_deterministic_and_stand_on_the_floor(model):
    content = build_glb(model)
    validate_glb(content)
    assert content == build_glb(model)
    data, low, high = _bounds(content)
    assert abs(low[1]) < 1e-6  # stands on y = 0
    assert abs(low[0] + high[0]) < 0.05
    if model.key in RACK_DEVICE_UNITS:
        assert low[2] == pytest.approx(-RACK_DEVICES[model.key][1], abs=0.001)
        assert 0 < high[2] <= 0.013
    else:
        assert abs(low[2] + high[2]) < 0.1
    used_materials = {prim["material"] for mesh in data["meshes"] for prim in mesh["primitives"]}
    assert len(used_materials) == len(data["materials"])
    assert len(content) < 512 * 1024


@pytest.mark.parametrize(
    ("key", "expected_surface_m"),
    [
        ("lab-workbench", 0.904),
        ("esd-corner-bench", 0.904),
        ("mobile-lab-cart", 0.878),
        ("fume-hood", 0.922),
        ("hil-test-rack", 0.983),
        ("embedded-test-rack", 0.857),
        ("cable-tray-overhead", 0.900),
        ("esd-assembly-table", 0.900),
        ("two-tier-instrument-bench", 0.900),
        ("sit-stand-engineering-desk", 1.080),
        ("vibration-isolation-table", 0.860),
        ("perforated-cleanroom-table", 0.900),
        ("mobile-tool-drawer-cabinet", 0.839),
        ("hil-operator-workstation", 0.743),
        ("mobile-hil-rack-cart-16u", 0.935),
    ],
)
def test_work_surface_models_align_with_their_deck_height(key, expected_surface_m):
    model = next(item for item in REFERENCE_MODELS if item.key == key)
    _data, low, high = _bounds(build_glb(model))
    assert model.surface * (high[1] - low[1]) == pytest.approx(expected_surface_m, abs=0.015)


def test_instrument_bench_shelves_match_layout_presets():
    model = next(item for item in REFERENCE_MODELS if item.key == "two-tier-instrument-bench")
    steelwork = model.build().meshes["light_grey"]
    surfaces = {
        tuple(round(value * 1000) for value in point)
        for point, normal in zip(steelwork.positions, steelwork.normals, strict=True)
        if normal == (0, 1, 0)
    }
    # Each deck sits 2 mm below its placement plane and 2 mm inside its edge.
    for height in (1198, 1498):
        assert {(x, height, z) for x in (-798, 798) for z in (-373, -115)} <= surfaces


def test_dry_cabinet_glazing_preserves_visibility_of_shelves():
    model = next(item for item in REFERENCE_MODELS if item.key == "electronics-dry-cabinet")
    data, _low, _high = _bounds(build_glb(model))
    glazing = next(material for material in data["materials"] if material["name"] == "cabinet_glazing")
    assert glazing["alphaMode"] == "BLEND"
    assert 0 < glazing["pbrMetallicRoughness"]["baseColorFactor"][3] < 0.5


@pytest.mark.parametrize(
    "key",
    [
        "power-quality-analyzer",
        "benchtop-ultrasonic-cleaner",
        "pcb-reflow-oven",
        "engineering-3d-printer",
        "precision-analytical-balance",
        "high-voltage-dc-supply",
        "pcb-milling-router",
        "lab-label-printer",
    ],
)
def test_smoked_glass_models_preserve_interior_visibility(key):
    model = next(item for item in REFERENCE_MODELS if item.key == key)
    data, _low, _high = _bounds(build_glb(model))
    glazing = next(material for material in data["materials"] if material["name"] == "smoked_glass")
    assert glazing["alphaMode"] == "BLEND"
    assert 0 < glazing["pbrMetallicRoughness"]["baseColorFactor"][3] < 0.5


@pytest.mark.parametrize(
    "key",
    [
        "benchtop-ultrasonic-cleaner",
        "precision-analytical-balance",
    ],
)
def test_water_bath_models_preserve_liquid_translucency(key):
    model = next(item for item in REFERENCE_MODELS if item.key == key)
    data, _low, _high = _bounds(build_glb(model))
    liquid = next(material for material in data["materials"] if material["name"] == "water_bath")
    assert liquid["alphaMode"] == "BLEND"
    assert 0 < liquid["pbrMetallicRoughness"]["baseColorFactor"][3] < 0.5


@pytest.mark.parametrize(
    ("name", "expected"),
    [
        ("Server rack", "server-rack"),
        ("12U Open-frame rack", "open-frame-rack-12u"),
        ("Open-frame rack 12U", "open-frame-rack-12u"),
        ("12U server rack", "open-frame-rack-12u"),
        ("42U open-frame rack", "server-rack"),
        ("Embedded test rack", "embedded-test-rack"),
        ("Workbench", "lab-workbench"),
        ("ESD work table", "lab-workbench"),
        ("ESD assembly table", "esd-assembly-table"),
        ("Perforated cleanroom table", "perforated-cleanroom-table"),
        ("Mobile tool drawer cabinet", "mobile-tool-drawer-cabinet"),
        ("Electronics dry cabinet", "electronics-dry-cabinet"),
        ("Two-tier instrument bench", "two-tier-instrument-bench"),
        ("Sit–stand engineering desk", "sit-stand-engineering-desk"),
        ("Anti-vibration table", "vibration-isolation-table"),
        ("ESD corner bench", "esd-corner-bench"),
        ("Chemical cabinet", "storage-cabinet"),
        ("Locker", "storage-cabinet"),
        ("Ventilated equipment locker", "ventilated-equipment-locker"),
        ("Flammable ventilated locker", "safety-cabinet"),
        ("Flammable safety cabinet", "safety-cabinet"),
        ("SMD component drawer cabinet", "component-drawer-cabinet"),
        ("Wall shelving", "storage-shelving"),
        ("Fume hood", "fume-hood"),
        ("HIL simulator rack", "hil-test-rack"),
        ("Thermal test chamber", "thermal-chamber"),
        ("Mobile instrument cart", "mobile-lab-cart"),
        ("Overhead power gantry", "cable-tray-overhead"),
        ("ESD lab stool", "lab-chair"),
        ("Tabletop rack", "tabletop-rack-6u"),
        ("Mobile HIL rack", "mobile-hil-rack-cart-16u"),
        ("HIL operator workstation", "hil-operator-workstation"),
        ("ECU harness test board", "ecu-harness-test-board"),
        ("Battery test cabinet", "battery-test-cabinet"),
        ("Pegboard", "pegboard-tool-wall"),
        ("Cable rack", "cable-harness-rack"),
        ("DUT charging locker", "device-charging-locker"),
        ("PLC test panel", "din-rail-test-panel"),
        ("Cleanroom airlock", None),
    ],
)
def test_station_type_names_match_reference_models(name, expected):
    from core.labs.features.visual_models.application.reference import STATION_TYPE_WORDS

    assert match_reference(name, STATION_TYPE_WORDS) == expected


@pytest.mark.parametrize(
    ("name", "expected"),
    [
        ("Vector VN1630A", "vector-vn1630a"),
        ("Vector VN1640", "vector-vn1630a"),
        ("Vector VN1640A", "vector-vn1640a"),
        ("Vector VN5610A", "vector-vn5610a"),
        ("Vector VN 5610", "vector-vn5610a"),
        ("Vector VN5650", "vector-vn5650"),
        ("Vector VN7640", "vector-vn7640"),
        ("Vector VN 4610", "vector-vn4610"),
        ("Vector VN8914 + VN8970", "vector-vn8914"),
        ("Keithley Model 2450", "source-measure-unit"),
        ("Rohde & Schwarz TS7124M", "rf-shielded-test-box"),
        ("FLIR E8 Pro", "handheld-thermal-camera"),
        ("Vector CANcaseXL", "vector-vn1630a"),
        ("Vector VN5620", "vector-vn5620"),
        ("Vector VT8012A HIL Chassis", "vector-vt-system"),
        ("Automotive ECU Breakout Box", "can-bus-breakout-box"),
        ("Chroma 61500 AC Source", "programmable-ac-source"),
        ("Rohde & Schwarz ZNB 20", "vector-network-analyzer"),
        ("Weller WTHA 1 Hot Air", "hot-air-rework-station"),
        ("Pickering BMS Simulator", "battery-cell-simulator"),
        ("Weller Zero Smog EL", "esd-fume-extractor"),
        ("ATEN CL1000 LCD KVM", "rack-kvm-console"),
        ("Neousys Nuvo-9000 Edge Gateway", "industrial-edge-gateway"),
        ("Ouster OS1-128 LiDAR", "automotive-radar-lidar-sensor"),
        ("Keysight E4980A Precision LCR Meter", "lcr-impedance-meter"),
        ("Yokogawa WT1800E Power Analyzer", "power-quality-analyzer"),
        ("Keysight DAQ970A Data Acquisition", "data-acquisition-mainframe"),
        ("Teseq NSG 438 ESD Simulator", "esd-simulator-gun"),
        ("Chroma 19032 Electrical Safety Analyzer", "hipot-safety-tester"),
        ("Rohde & Schwarz SMBV100B Vector Signal Generator", "rf-signal-generator"),
        ("Elma Elmasonic P 60 H Ultrasonic Cleaner", "benchtop-ultrasonic-cleaner"),
        ("LPKF ProtoFlow S Reflow Oven", "pcb-reflow-oven"),
        ("Time Electronics 1040 Resistance Decade Box", "precision-decade-box"),
        ("Bambu Lab X1E 3D Printer", "engineering-3d-printer"),
        ("Mettler Toledo XPR205 Analytical Balance", "precision-analytical-balance"),
        ("Rohde & Schwarz BBA150 RF Power Amplifier", "rf-power-amplifier"),
        ("Spirent GSS7000 GNSS Simulator", "gnss-rf-simulator"),
        ("Vector GL2400 CAN Data Logger", "protocol-can-logger"),
        ("EA-PSB 10000 Bidirectional HV DC Supply", "high-voltage-dc-supply"),
        ("TIRA TV 51110 Vibration Shaker", "benchtop-vibrating-shaker"),
        ("NI PXIe-1085 Modular HIL Chassis", "pxie-modular-chassis"),
        ("LPKF ProtoMat S104 PCB Mill", "pcb-milling-router"),
        ("Teledyne LeCroy Voyager M310e USB PD Analyzer", "usb-pd-protocol-analyzer"),
        ("Brady BBP37 Industrial Label Printer", "lab-label-printer"),
        ("Lauterbach TRACE32 PowerDebug", "lauterbach-powerdebug"),
        ("SEGGER J-Link PRO", "segger-jlink"),
        ("Saleae Logic Pro 16", "logic-analyzer-debugger"),
        ("PEAK-System PCAN-USB FD", "usb-can-fd-interface"),
        ("PEAK-System PCAN-PCI", None),
        ("Unrelated vendor model 004023", None),
        ("Renesas DA14531-00FXDEVKT-P", "ble-development-kit"),
        ("Renesas DA14531", None),
        ("Nordic Semiconductor Power Profiler Kit II", "current-profiler"),
        ("StarTech HB30A7AME", "industrial-usb-hub"),
        ("Pro's Kit SN-390", "pcb-assembly-holder"),
        ("Tektronix TDP0500", "differential-probe"),
        ("Raspberry Pi 5", "raspberry-pi"),
        ("STMicroelectronics NUCLEO-H743ZI2", "stm32-nucleo-board"),
        ("Bosch ADAS ECU Gen4", "automotive-ecu-dut"),
        ("Rigol DP831", "rigol-dp831"),
        ("Toellner TOE 8952", "toellner-toe8952"),
        ("ITECH IT8512A+ Electronic Load", "electronic-dc-load"),
        ("Keysight 33522B Waveform Generator", "waveform-generator"),
        ("Fluke 87V Multimeter", "fluke-multimeter"),
        ("Keysight 34461A Benchtop DMM", "benchtop-instrument"),
        ("AmScope Trinocular Stereo Microscope", "stereo-microscope"),
        ("Weller WT2M Soldering Station", "soldering-rework-station"),
        ("Tektronix MSO54", "oscilloscope"),
        ("Dell OptiPlex 7010", "computer"),
        ("Dell UltraSharp Monitor", "monitor"),
        ("Generic Bracket X1", None),
    ],
)
def test_product_model_names_match_reference_models(name, expected):
    from core.labs.features.visual_models.application.reference import PRODUCT_MODEL_WORDS

    assert match_reference(name, PRODUCT_MODEL_WORDS) == expected


@pytest.mark.parametrize(
    ("name", "expected"),
    [
        ("Computing", "computer"),
        ("Display", "monitor"),
        ("Debugging", "logic-analyzer-debugger"),
        ("Networking", "network-switch"),
        ("Power", "dc-power-supply"),
        ("Furniture", "lab-chair"),
        ("ESD parts bin", "esd-parts-bin"),
        ("Instrument transport case", "instrument-transit-case"),
        ("Instrument", "benchtop-instrument"),
        ("Oscilloscope", "oscilloscope"),
        ("RF spectrum analyzer", "rf-signal-analyzer"),
        ("Vector network analyzer", "vector-network-analyzer"),
        ("RF shielded test box", "rf-shielded-test-box"),
        ("Source-measure unit", "source-measure-unit"),
        ("Thermal imaging camera", "handheld-thermal-camera"),
        ("ECU breakout box", "can-bus-breakout-box"),
        ("Programmable AC source", "programmable-ac-source"),
        ("Hot air rework", "hot-air-rework-station"),
        ("Battery simulator", "battery-cell-simulator"),
        ("Solder fume extractor", "esd-fume-extractor"),
        ("Rack KVM console", "rack-kvm-console"),
        ("Industrial edge gateway", "industrial-edge-gateway"),
        ("ADAS LiDAR sensor", "automotive-radar-lidar-sensor"),
        ("LCR impedance analyzer", "lcr-impedance-meter"),
        ("Power quality analyzer", "power-quality-analyzer"),
        ("Data acquisition unit", "data-acquisition-mainframe"),
        ("ESD simulator gun", "esd-simulator-gun"),
        ("Hipot safety analyzer", "hipot-safety-tester"),
        ("RF signal generator", "rf-signal-generator"),
        ("Ultrasonic PCB cleaner", "benchtop-ultrasonic-cleaner"),
        ("SMD reflow oven", "pcb-reflow-oven"),
        ("Precision decade box", "precision-decade-box"),
        ("Engineering 3D printer", "engineering-3d-printer"),
        ("Analytical balance", "precision-analytical-balance"),
        ("RF power amplifier", "rf-power-amplifier"),
        ("GNSS RF simulator", "gnss-rf-simulator"),
        ("CAN data logger", "protocol-can-logger"),
        ("High voltage DC supply", "high-voltage-dc-supply"),
        ("Electrodynamic vibration shaker", "benchtop-vibrating-shaker"),
        ("PXIe modular chassis", "pxie-modular-chassis"),
        ("CNC PCB mill", "pcb-milling-router"),
        ("USB PD protocol analyzer", "usb-pd-protocol-analyzer"),
        ("Industrial label printer", "lab-label-printer"),
        ("Soldering rework", "soldering-rework-station"),
        ("Rack UPS", "rack-ups-pdu"),
        ("ECU dev board", "embedded-dev-kit"),
        ("Sample", None),
    ],
)
def test_equipment_category_names_match_reference_models(name, expected):
    from core.labs.features.visual_models.application.reference import CATEGORY_WORDS

    assert match_reference(name, CATEGORY_WORDS) == expected


@pytest.mark.django_db
def test_seed_adds_models_once_and_only_fills_empty_defaults():
    rack = StationType.objects.create(name="Server rack")
    airlock = StationType.objects.create(name="Cleanroom airlock")
    storage = MemoryStorage()
    chosen = seed_reference_models(storage=storage, assign_defaults=False)
    assert len(chosen.created) == len(REFERENCE_MODELS) and not chosen.station_types
    rack.refresh_from_db()
    assert rack.visual_model_id is None

    custom = VisualModelAsset.objects.get(name="Reference · Monitor")
    bench = StationType.objects.create(name="Workbench", visual_model=custom)  # someone's choice

    report = seed_reference_models(storage=storage)
    assert not report.created and len(report.existing) == len(REFERENCE_MODELS)
    detail_files = VisualModelAsset.objects.exclude(detail_sha256="").count()
    assert storage.saved == len(REFERENCE_MODELS) + detail_files
    assert report.station_types == ["Server rack → server-rack"]
    for row in (rack, bench, airlock):
        row.refresh_from_db()
    assert rack.visual_model is not None
    assert rack.visual_model.name == "Reference · Server rack 42U"
    assert bench.visual_model_id == custom.pk
    assert airlock.visual_model_id is None
    assert seed_reference_models(storage=storage).station_types == []


@pytest.mark.django_db
def test_command_sets_equipment_category_defaults(monkeypatch):
    from core.labs.features.visual_models.application import reference

    monkeypatch.setattr(reference, "DjangoModelStorage", MemoryStorage)
    expected = {
        "Computing": "computer",
        "Display": "monitor",
        "Debugging": "logic-analyzer-debugger",
        "Networking": "network-switch",
        "Power": "dc-power-supply",
        "Furniture": "lab-chair",
        "Sample": None,
    }
    for name in expected:
        EquipmentCategoryFactory.create(name=name, definition=name)
    out = io.StringIO()
    call_command("seed_reference_models", stdout=out)
    assert f"Added {len(REFERENCE_MODELS)} model(s)" in out.getvalue()
    names = {model.name: model.key for model in REFERENCE_MODELS}
    for name, key in expected.items():
        category = EquipmentCategory.objects.get(name=name)
        assert (names[category.visual_model.name] if category.visual_model else None) == key, name


@pytest.mark.parametrize(
    ("key", "expected_compartments", "expected_actuators"),
    [
        ("component-drawer-cabinet", 7, 7),
        ("mobile-tool-drawer-cabinet", 7, 6),
        ("storage-cabinet", 5, 4),
        ("storage-shelving", 5, 0),
        ("electronics-dry-cabinet", 6, 2),
        ("safety-cabinet", 4, 2),
        ("ventilated-equipment-locker", 6, 6),
        ("embedded-test-rack", 9, 9),
        ("battery-test-cabinet", 3, 2),
        ("battery-cabinet", 1, 1),
        ("power-distribution-cabinet", 1, 1),
        ("device-charging-locker", 16, 16),
        ("esd-parts-bin", 1, 0),
        ("fume-hood", 2, 3),
        ("instrument-transit-case", 1, 1),
        ("pegboard-tool-wall", 6, 0),
    ],
)
def test_storage_reference_models_have_articulated_nodes_and_valid_storage_spec(
    key, expected_compartments, expected_actuators
):
    from core.labs.features.visual_models.reference_models import build_reference_asset
    from core.labs.features.visual_models.storage_spec import extract_storage_spec_from_glb

    model = next(item for item in REFERENCE_MODELS if item.key == key)
    content, spec = build_reference_asset(model)
    extracted = extract_storage_spec_from_glb(content)
    assert extracted == spec
    assert len(spec["compartments"]) == expected_compartments
    assert len(spec["actuators"]) == expected_actuators
    data, _low, _high = _bounds(content)
    node_names = {node["name"] for node in data["nodes"]}
    for actuator in spec["actuators"]:
        assert actuator["node"] in node_names
    for comp in spec["compartments"]:
        assert set(comp["door_nodes"]) <= node_names
        if comp["attach_to_node"] is not None:
            assert comp["attach_to_node"] in node_names


def test_validate_storage_spec_rejects_malformed_specs():
    from core.labs.features.visual_models.storage_spec import InvalidStorageSpec, validate_storage_spec

    base_comp = {
        "id": "drawer_1",
        "label": "Drawer 1",
        "kind": "drawer",
        "width_mm": 500,
        "depth_mm": 400,
        "height_mm": 120,
        "attach_to_node": "drawer_1",
        "surface_origin_m": [0.0, 0.012, 0.0],
        "door_nodes": [],
    }
    with pytest.raises(InvalidStorageSpec):
        validate_storage_spec({"schema_version": 2, "compartments": [base_comp], "actuators": []})
    with pytest.raises(InvalidStorageSpec):
        validate_storage_spec(
            {"schema_version": 1, "compartments": [base_comp], "actuators": []},
            known_nodes={"root"},
        )
    with pytest.raises(InvalidStorageSpec):
        validate_storage_spec(
            {
                "schema_version": 1,
                "compartments": [{**base_comp, "door_nodes": ["missing_door"]}],
                "actuators": [
                    {"node": "drawer_1", "kind": "slide", "axis": "z", "travel_m": 0.3, "compartment_id": "drawer_1"}
                ],
            }
        )


@pytest.mark.django_db
def test_seed_upgrades_legacy_reference_asset_in_place_preserving_fk():
    from core.labs.features.visual_models.application.reference import LICENSE

    storage = MemoryStorage()
    old_bytes = b"glTF" + struct.pack("<II", 2, 20)
    # Create a legacy-looking asset (no reference_key, empty storage_spec, different sha256) bound to a StationType.
    legacy = VisualModelAsset.objects.create(
        name="Reference · ESD component drawer cabinet",
        file="legacy_drawer.glb",
        sha256="0" * 64,
        size=len(old_bytes),
        license=LICENSE,
        rotation=0,
        surface=1.0,
        storage_spec={},
        version=1,
    )
    station_type = StationType.objects.create(name="Drawer Cabinet", visual_model=legacy)

    report = seed_reference_models(storage=storage, assign_defaults=False)
    assert "Reference · ESD component drawer cabinet" in report.updated
    legacy.refresh_from_db()
    station_type.refresh_from_db()
    assert station_type.visual_model_id == legacy.pk
    assert legacy.reference_key == "component-drawer-cabinet"
    assert legacy.version == 2
    assert len(legacy.storage_spec["compartments"]) == 7

    # Second run is a clean idempotent no-op.
    second = seed_reference_models(storage=storage, assign_defaults=False)
    assert not second.created and not second.updated and len(second.existing) == len(REFERENCE_MODELS)
    legacy.refresh_from_db()
    assert legacy.version == 2


def test_original_rack_digest():
    import hashlib

    model = next(m for m in REFERENCE_MODELS if m.key == "server-rack")
    assert (
        hashlib.sha256(build_glb(model)).hexdigest()
        == "c59813ba724bc094d2a1b236842adf0fff7c5f0dbcce9cf85e792b89f8bdb842"
    )


@pytest.mark.parametrize(
    "model",
    [
        m
        for m in REFERENCE_MODELS
        if m.key in RACK_SHELLS.keys() | RACK_DEVICE_UNITS.keys() | FACILITIES.keys() | BOARDS.keys() | DESKTOPS.keys()
    ],
    ids=lambda m: m.key,
)
def test_dcim_dimensions_and_nodes(model):
    from core.labs.features.visual_models.reference_models import build_reference_asset
    from core.labs.features.visual_models.storage_spec import extract_storage_spec_from_glb

    content, spec = build_reference_asset(model)
    data, low, high = _bounds(content)
    size = [hi - lo for hi, lo in zip(high, low, strict=True)]
    assert extract_storage_spec_from_glb(content) == spec
    # Inspect the PNGs embedded in the binary GLB chunk, including decals attached to moving parts.
    offset = 28 + struct.unpack_from("<I", content, 12)[0]
    resolutions = {}
    for image in data["images"]:
        view = data["bufferViews"][image["bufferView"]]
        start = offset + view.get("byteOffset", 0)
        with Image.open(io.BytesIO(content[start : start + view["byteLength"]])) as png:
            assert png.format == "PNG"
            resolutions[image["name"]] = max(png.size)
            png.verify()
    # Batch 4 keeps room decals compact and redraws them at 2048 px in the close-up.
    expected_edge = 1024 if model.key in {key for key, _, _ in RACK_ACCESSORIES_BATCH_4} else 2048
    assert max(resolutions.values()) in {expected_edge, 2048}
    if model.key in RACK_DEVICE_UNITS:
        assert resolutions["face"] == expected_edge
    if model.key in BOARDS:
        assert resolutions["silk"] == 2048
    if "laptop" in model.key:
        assert resolutions["desktop"] == resolutions["keyboard"] == 2048
    names = {node.get("name") for node in data["nodes"]}
    for actuator in spec.get("actuators", []):
        assert actuator["node"] in names
    if model.key in RACK_SHELLS:
        w, u, d = RACK_SHELLS[model.key]
        assert size == pytest.approx([w, u * 0.04445 + 2 * RACK_SHELL_CAP, d], abs=0.001)
        zone = data["asset"]["extras"]["labmango_rack"]
        assert zone == {
            "schema_version": 1,
            "units": u,
            "u_bottom_m": pytest.approx(RACK_SHELL_CAP),
            "u_top_m": pytest.approx(RACK_SHELL_CAP + u * 0.04445),
        }
        assert {"door_front", "panel_left", "panel_right"} <= names
        assert len(spec["actuators"]) == (3 if w == 0.8 else 2) + 2  # doors, then the two side panels
        rail = next(i for i, m in enumerate(data["materials"]) if m["name"] == "rail")
        prim = next(p for p in data["meshes"][0]["primitives"] if p["material"] == rail)
        bounds = data["accessors"][prim["attributes"]["POSITION"]]
        start, end = bounds["min"][1], bounds["max"][1]
        assert start == pytest.approx(zone["u_bottom_m"], abs=1e-6)
        assert end == pytest.approx(zone["u_top_m"], abs=1e-6)
    elif model.key in RACK_DEVICE_UNITS:
        assert size[:2] == pytest.approx([0.4826, RACK_DEVICE_UNITS[model.key] * 0.04445 - 0.0008], abs=0.0001)
    else:
        assert size == pytest.approx((FACILITIES | DESKTOPS | BOARDS)[model.key], abs=0.001)
    if model.key not in RACK_SHELLS:
        assert "labmango_rack" not in data["asset"].get("extras", {})


def test_dcim_catalog_aliases():
    from core.labs.features.visual_models.application.reference import (
        CATEGORY_WORDS,
        PRODUCT_MODEL_WORDS,
        STATION_TYPE_WORDS,
    )

    for table in (STATION_TYPE_WORDS, CATEGORY_WORDS, PRODUCT_MODEL_WORDS):
        for aliases, key in table:
            if (
                key
                in RACK_SHELLS.keys() | RACK_DEVICE_UNITS.keys() | FACILITIES.keys() | BOARDS.keys() | DESKTOPS.keys()
            ):
                for alias in aliases:
                    assert match_reference(alias, table) == key
    assert match_reference("rack", STATION_TYPE_WORDS) == "server-rack"


@pytest.mark.parametrize(
    ("name", "key"),
    [
        ("Laptops", "laptop-13"),
        ("Workstation laptops", "workstation-laptop-16"),
        ("Patch panels", "copper-patch-panel"),
        ("Fiber patch panels", "fiber-patch-panel"),
        ("Mini PCs", "mini-pc"),
        ("GPU servers", "gpu-server"),
        ("Rack servers", "rack-server"),
        ("Disk enclosures", "disk-enclosure"),
        ("Tape libraries", "tape-library"),
        ("Spine switches", "spine-switch"),
        ("Rack batteries", "rack-battery"),
    ],
)
def test_dcim_category_plurals(name, key):
    from core.labs.features.visual_models.application.reference import CATEGORY_WORDS

    assert match_reference(name, CATEGORY_WORDS) == key


@pytest.mark.parametrize(
    ("name", "key"),
    [
        ("UPS room", "modular-ups"),
        ("PDU", "power-distribution-cabinet"),
        ("Lab bench with UPS", "lab-workbench"),
        ("UPS rack", "server-rack"),
        ("Battery cabinets", "battery-cabinet"),
        ("In-row coolers", "in-row-cooler"),
        ("CRAH unit", None),
        ("Network racks", "network-rack-42u-800x1000"),
    ],
)
def test_dcim_station_type_order(name, key):
    from core.labs.features.visual_models.application.reference import STATION_TYPE_WORDS

    assert match_reference(name, STATION_TYPE_WORDS) == key


def test_only_generated_rack_shells_carry_a_rack_zone():
    legacy = next(m for m in REFERENCE_MODELS if m.key == "server-rack")
    data, _, _ = _bounds(build_glb(legacy))
    assert "extras" not in data["asset"]


# --- Batch 3: embedded lab devices, stations and embedded racks ---------------------------------------------


def _triangles(data) -> int:
    return sum(
        data["accessors"][prim["indices"]]["count"] // 3 for mesh in data["meshes"] for prim in mesh["primitives"]
    )


def _texture_sizes(content: bytes, data) -> list[int]:
    offset = 28 + struct.unpack_from("<I", content, 12)[0]
    sizes = []
    for image in data.get("images", []):
        view = data["bufferViews"][image["bufferView"]]
        start = offset + view.get("byteOffset", 0)
        with Image.open(io.BytesIO(content[start : start + view["byteLength"]])) as png:
            sizes.append(max(png.size))
    return sizes


BATCH_3_KEYS = [key for key, _name, _build in EMBEDDED_BATCH_3] + ["hil-operator-workstation"]


def test_batch_3_adds_at_least_twenty_original_models():
    keys = {model.key for model in REFERENCE_MODELS}
    assert len(BATCH_3_KEYS) >= 20 and set(BATCH_3_KEYS) <= keys
    names = [model.name for model in REFERENCE_MODELS if model.key in BATCH_3_KEYS]
    # Original designs: no vendor or product names in the library names.
    for word in ("vector", "keysight", "fluke", "rigol", "segger", "raspberry", "nucleo", "dspace"):
        assert not any(word in name.lower() for name in names)


@pytest.mark.parametrize("key", BATCH_3_KEYS)
def test_batch_3_models_are_detailed_and_textured(key):
    model = next(item for item in REFERENCE_MODELS if item.key == key)
    content = build_glb(model)
    data, _low, _high = _bounds(content)
    assert _triangles(data) >= 1000
    sizes = _texture_sizes(content, data)
    assert sizes and max(sizes) >= 1024


@pytest.mark.parametrize(
    ("key", "units"), [("open-frame-rack-12u", 12), ("tabletop-rack-6u", 6), ("mobile-hil-rack-cart-16u", 16)]
)
def test_small_racks_record_a_rack_zone_that_matches_their_rails(key, units):
    from core.labs.features.visual_models.rack_models import RACK_MODEL_KEYS

    model = next(item for item in REFERENCE_MODELS if item.key == key)
    data, _low, _high = _bounds(build_glb(model))
    zone = data["asset"]["extras"]["labmango_rack"]
    assert zone["units"] == units
    assert zone["u_top_m"] - zone["u_bottom_m"] == pytest.approx(units * 0.04445, abs=1e-6)
    rail = next(i for i, m in enumerate(data["materials"]) if m["name"] == "rail")
    prim = next(p for p in data["meshes"][0]["primitives"] if p["material"] == rail)
    bounds = data["accessors"][prim["attributes"]["POSITION"]]
    assert bounds["min"][1] == pytest.approx(zone["u_bottom_m"], abs=1e-6)
    assert bounds["max"][1] == pytest.approx(zone["u_top_m"], abs=1e-6)
    assert key in RACK_MODEL_KEYS


@pytest.mark.parametrize(
    ("name", "expected"),
    [
        ("Bench multimeter", "bench-digital-multimeter"),
        ("USB oscilloscope", "usb-oscilloscope-module"),
        ("CAN FD interface", "multi-channel-can-interface"),
        ("Automotive Ethernet media converter", "automotive-ethernet-converter"),
        ("Relay board", "din-relay-module"),
        ("Power strip", "switched-bench-power-strip"),
        ("USB serial hub", "usb-serial-console-hub"),
        ("Vehicle battery emulator", "vehicle-battery-emulator"),
        ("Wireless router", "wireless-test-router"),
        ("Remote I/O module", "din-remote-io-module"),
        ("SBC cluster", "sbc-cluster-tray"),
        ("Thermocouple logger", "thermocouple-data-logger"),
        ("Inspection camera", "inspection-camera-arm"),
        ("HIL I/O chassis", "hil-io-chassis"),
        ("Power shelf", "programmable-power-shelf"),
        ("CAN gateway", "can-gateway"),
        ("Console server", "serial-console-server"),
        ("Relay matrix", "relay-switch-matrix"),
        # General words still reach the older models.
        ("Multimeter", "fluke-multimeter"),
        ("Data logger", "data-acquisition-mainframe"),
        ("Router", "network-switch"),
    ],
)
def test_batch_3_category_names_match_reference_models(name, expected):
    from core.labs.features.visual_models.application.reference import CATEGORY_WORDS

    assert match_reference(name, CATEGORY_WORDS) == expected


# --- Two detail levels: a light room file and a close-up file -------------------------------------------------


def test_adaptive_segments_keep_room_counts_and_smooth_large_circles_in_detail():
    assert adaptive_segments(12, 0.05, "room") == 12
    assert adaptive_segments(12, 0.0001, "detail") == 12  # too small to need more
    assert 12 < adaptive_segments(12, 0.005, "detail") < adaptive_segments(12, 0.02, "detail") <= 64
    assert adaptive_segments(12, 1.0, "detail") == 64
    assert adaptive_segments(80, 1.0, "detail") == 80  # never fewer than asked


def test_room_level_is_the_default_and_keeps_the_legacy_rack_file():
    model = next(item for item in REFERENCE_MODELS if item.key == "server-rack")
    content, _spec = build_reference_asset(model)
    assert content == build_reference_asset(model, detail="room")[0] == build_glb(model)
    assert hashlib.sha256(content).hexdigest() == "c59813ba724bc094d2a1b236842adf0fff7c5f0dbcce9cf85e792b89f8bdb842"
    with pytest.raises(ValueError):
        build_reference_asset(model, detail="ultra")


@pytest.mark.parametrize("model", REFERENCE_MODELS, ids=lambda model: model.key)
def test_detail_file_is_valid_deterministic_and_within_budget(model):
    room, room_spec = build_reference_asset(model)
    detail, detail_spec = build_reference_asset(model, detail="detail")
    validate_glb(detail)
    assert detail == build_reference_asset(model, detail="detail")[0]
    assert detail_spec == room_spec  # same compartments and actuators at both levels
    assert len(detail) <= 2 * 1024 * 1024
    room_data, room_low, room_high = _bounds(room)
    detail_data, detail_low, detail_high = _bounds(detail)
    assert _triangles(room_data) <= _triangles(detail_data) <= 40_000
    # Same outline, within 0.5 mm: the close-up must not move or resize the model in the room.
    assert all(abs(a - b) < 0.0005 for a, b in zip(room_low + room_high, detail_low + detail_high, strict=True))
    room_rack = room_data["asset"].get("extras", {}).get("labmango_rack")
    assert detail_data["asset"].get("extras", {}).get("labmango_rack") == room_rack
    # Decals are level-aware: the close-up draws every room decal again with its long edge at 2048 px, and its
    # own close-up decals at 2048 px too.
    room_decals, detail_decals = _decal_sizes(room, room_data), _decal_sizes(detail, detail_data)
    assert set(room_decals) <= set(detail_decals)
    assert all(max(size) >= textures.DETAIL_DECAL_LONG_EDGE for size in detail_decals.values())
    for name, (width, height) in room_decals.items():
        scale = textures.detail_scale((width, height))
        assert detail_decals[name] == (round(width * scale), round(height * scale)), name
        assert max(detail_decals[name]) == max(textures.DETAIL_DECAL_LONG_EDGE, width, height), name


def _decal_sizes(content: bytes, data) -> dict[str, tuple[int, int]]:
    """Pixel size of each procedural decal, by image name; the tiling surface maps are left out."""
    offset = 28 + struct.unpack_from("<I", content, 12)[0]
    surface_names = {f"{kind}_{suffix}" for kind in surface_maps.SURFACES for suffix in ("normal", "orm")}
    sizes = {}
    for image in data.get("images", []):
        if image["name"] in surface_names:
            continue
        view = data["bufferViews"][image["bufferView"]]
        start = offset + view.get("byteOffset", 0)
        with Image.open(io.BytesIO(content[start : start + view["byteLength"]])) as png:
            sizes[image["name"]] = png.size
    return sizes


# --- Close-up finish and hardware (detail level only) ---------------------------------------------------------

ROOM_SHA256 = json.loads((Path(__file__).parent / "room_level_sha256.json").read_text())


def _gltf(content: bytes) -> dict:
    return json.loads(content[20 : 20 + struct.unpack_from("<I", content, 12)[0]])


def test_room_files_keep_their_bytes():
    """Close-up work must not touch the room level: every room file is pinned. Update the list on purpose only."""
    assert set(ROOM_SHA256) == {model.key for model in REFERENCE_MODELS}
    changed = [
        model.key
        for model in REFERENCE_MODELS
        if hashlib.sha256(build_glb(model)).hexdigest() != ROOM_SHA256[model.key]
    ]
    assert changed == []


def test_surface_maps_are_seamless_deterministic_pngs():
    for kind in surface_maps.SURFACES:
        normal, orm = surface_maps.surface_maps(kind)
        surface_maps.surface_maps.cache_clear()
        assert (normal, orm) == surface_maps.surface_maps(kind)
        with Image.open(io.BytesIO(normal)) as image:
            assert image.mode == "RGB" and image.size == (128, 128)
            # Flat areas point straight out of the surface: blue dominates.
            assert sum(pixel[2] for pixel in image.getdata()) / (128 * 128) > 200
        with Image.open(io.BytesIO(orm)) as image:
            assert {pixel[2] for pixel in image.getdata()} == {255}  # metallic factor kept as is
    field = surface_maps.height_field(surface_maps.SURFACES["powder_coat"])
    # The tile wraps: the jump across the seam is no bigger than between neighbours inside the tile.
    seam = max(abs(row[0] - row[-1]) for row in field)
    inside = max(abs(row[i] - row[i + 1]) for row in field for i in range(len(row) - 1))
    assert seam <= inside + 1e-9
    assert set(surface_maps.SURFACE_OF_MATERIAL) <= set(MATERIALS)


def test_planar_tangents_are_unit_length_and_orthogonal_to_the_normal():
    for normal in ((1, 0, 0), (0, -1, 0), (0, 0, 1), (0.6, 0.8, 0), (0, 0.6, -0.8)):
        tx, ty, tz, w = surface_maps.planar_tangent(normal)
        assert abs(tx * tx + ty * ty + tz * tz - 1) < 1e-5
        assert abs(tx * normal[0] + ty * normal[1] + tz * normal[2]) < 1e-5
        assert w in (-1.0, 1.0)


def test_detail_level_gives_plain_materials_a_tiling_finish_and_exact_bounds():
    model = next(item for item in REFERENCE_MODELS if item.key == "server-rack-42u-600x1200")
    room = _gltf(build_glb(model))
    detail_bytes = build_reference_asset(model, detail="detail")[0]
    detail = _gltf(detail_bytes)
    assert all("normalTexture" not in material for material in room["materials"])
    frame = next(material for material in detail["materials"] if material["name"] == "frame")
    assert {"normalTexture", "occlusionTexture"} <= set(frame)
    assert frame["pbrMetallicRoughness"]["metallicRoughnessTexture"]["index"] == frame["occlusionTexture"]["index"]
    glass = next(material for material in detail["materials"] if material["name"] == "smoked_glass")
    assert "normalTexture" not in glass
    # Surface maps repeat; decals keep the clamped sampler.
    assert detail["samplers"][1]["wrapS"] == detail["samplers"][1]["wrapT"] == 10497
    frame_index = detail["materials"].index(frame)
    primitives = [p for mesh in detail["meshes"] for p in mesh["primitives"] if p["material"] == frame_index]
    assert primitives and all({"TEXCOORD_0", "TANGENT"} <= set(p["attributes"]) for p in primitives)
    offset = 28 + struct.unpack_from("<I", detail_bytes, 12)[0]
    for primitive in primitives:
        accessor = detail["accessors"][primitive["attributes"]["POSITION"]]
        view = detail["bufferViews"][accessor["bufferView"]]
        start = offset + view["byteOffset"]
        values = struct.unpack_from(f"<{accessor['count'] * 3}f", detail_bytes, start)
        # The glTF validator wants the stored float32 values, not rounded ones.
        assert accessor["min"] == [min(values[k::3]) for k in range(3)]
        assert accessor["max"] == [max(values[k::3]) for k in range(3)]


def _mesh_names(content: bytes) -> dict[str, int]:
    data = _gltf(content)
    return {
        mesh["name"]: sum(data["accessors"][p["indices"]]["count"] // 3 for p in mesh["primitives"])
        for mesh in data["meshes"]
    }


def test_rack_shell_close_up_has_rail_holes_hinges_and_ventilated_doors():
    model = next(item for item in REFERENCE_MODELS if item.key == "server-rack-48u-600x1200")
    room = _mesh_names(build_glb(model))
    detail = _mesh_names(build_reference_asset(model, detail="detail")[0])
    # 48 U x 3 holes x 4 rails, 12 triangles a hole, on the shell itself.
    shell = next(iter(room))
    assert detail[shell] - room[shell] >= 48 * 3 * 4 * 12
    # Hinge knuckles and one ventilation bar per unit on each door.
    for door in ("door_front", "door_rear"):
        assert detail[door] - room[door] >= 47 * 12
    for panel in ("panel_left", "panel_right"):
        assert detail[panel] > room[panel]


@pytest.mark.parametrize("key", ["rack-server", "fiber-patch-panel", "modular-ups", "battery-cabinet"])
def test_it_and_facility_close_ups_add_hardware(key):
    model = next(item for item in REFERENCE_MODELS if item.key == key)
    room = _triangles(_gltf(build_glb(model)))
    detail = _triangles(_gltf(build_reference_asset(model, detail="detail")[0]))
    assert detail >= room + 300


@pytest.mark.parametrize("level", ["room", "detail"])
def test_kvm_console_folds_into_one_unit_with_screen_attached_to_drawer(level):
    model = next(item for item in REFERENCE_MODELS if item.key == "rack-kvm-console")
    content, spec = build_reference_asset(model, detail=level)
    data, low, high = _bounds(content)
    assert high[0] - low[0] == pytest.approx(0.4826, abs=1e-6)
    assert high[1] - low[1] == pytest.approx(0.04365, abs=1e-6)
    nodes = {node["name"]: index for index, node in enumerate(data["nodes"])}
    drawer = data["nodes"][nodes["drawer"]]
    screen = data["nodes"][nodes["drawer_screen"]]
    assert nodes["drawer_screen"] in drawer["children"]
    assert screen["rotation"] == pytest.approx([2**-0.5, 0, 0, 2**-0.5])
    actuators = {actuator["node"]: actuator for actuator in spec["actuators"]}
    assert actuators["drawer"]["axis"] == "z"
    assert actuators["drawer"]["travel_m"] == pytest.approx(0.48)
    assert actuators["drawer_screen"]["axis"] == "x"
    assert actuators["drawer_screen"]["open_angle_deg"] == -105
    assert actuators["drawer_screen"]["requires"] == ["drawer"]
    assert actuators["drawer_screen"]["linked"] is True
    assert "legends" in _decal_sizes(content, data)


def test_detached_rack_side_panels_carry_their_service_decals():
    model = next(item for item in REFERENCE_MODELS if item.key == "server-rack-42u-600x1200")
    content, spec = build_reference_asset(model, detail="detail")
    data = _gltf(content)
    nodes = {node["name"]: node for node in data["nodes"]}
    for name in ("panel_left", "panel_right"):
        panel = data["meshes"][nodes[name]["mesh"]]
        materials = {data["materials"][p["material"]]["name"] for p in panel["primitives"]}
        assert "tex_service" in materials
        assert any(a["kind"] == "detach" and a["node"] == name for a in spec["actuators"])
