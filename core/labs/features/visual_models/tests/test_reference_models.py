import io
import json
import struct

import pytest
from django.core.management import call_command

from core.labs.features.visual_models.application.reference import match_reference, seed_reference_models
from core.labs.features.visual_models.reference_models import REFERENCE_MODELS, build_glb
from core.labs.features.visual_models.validation import validate_glb
from core.labs.models.resource.equipment.reference_data import EquipmentCategory
from core.labs.models.resource.location.station import StationType
from core.labs.models.visual_models import VisualModelAsset
from tests.factories import EquipmentCategoryFactory

from .test_library import MemoryStorage


def _bounds(content: bytes):
    length = struct.unpack_from("<I", content, 12)[0]
    data = json.loads(content[20 : 20 + length])
    positions = [a for a in data["accessors"] if "min" in a]
    low = [min(a["min"][k] for a in positions) for k in range(3)]
    high = [max(a["max"][k] for a in positions) for k in range(3)]
    return data, low, high


@pytest.mark.parametrize("model", REFERENCE_MODELS, ids=lambda model: model.key)
def test_reference_models_are_valid_deterministic_and_stand_on_the_floor(model):
    content = build_glb(model)
    validate_glb(content)
    assert content == build_glb(model)
    data, low, high = _bounds(content)
    assert abs(low[1]) < 1e-6  # stands on y = 0
    assert abs(low[0] + high[0]) < 0.05 and abs(low[2] + high[2]) < 0.1  # centred
    assert len(data["meshes"][0]["primitives"]) == len(data["materials"])
    assert len(content) < 512 * 1024


@pytest.mark.parametrize(
    ("key", "expected_surface_m"),
    [
        ("lab-workbench", 0.904),
        ("esd-corner-bench", 0.904),
        ("mobile-lab-cart", 0.878),
        ("fume-hood", 0.922),
        ("hil-test-rack", 0.983),
        ("embedded-test-rack", 0.908),
        ("cable-tray-overhead", 0.900),
        ("esd-assembly-table", 0.900),
        ("two-tier-instrument-bench", 0.900),
        ("sit-stand-engineering-desk", 1.080),
        ("vibration-isolation-table", 0.860),
        ("perforated-cleanroom-table", 0.900),
        ("mobile-tool-drawer-cabinet", 0.839),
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
    assert storage.saved == len(REFERENCE_MODELS)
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
