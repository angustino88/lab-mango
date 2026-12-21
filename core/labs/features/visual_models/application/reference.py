"""Seed the library with the built-in reference models and use them as catalog defaults.

Idempotent: identical bytes reuse the existing asset, and a default is only set on catalog rows that have no
model yet, so choices made by people are never overwritten.
"""

import re
from collections.abc import Iterable
from dataclasses import dataclass, field

from django.db import transaction

from core.labs.models.resource.equipment.reference_data import EquipmentCategory, EquipmentProductModel
from core.labs.models.resource.location.station import StationKind, StationType

from ..catalogue import BATCH_4_WORDS, RACK_PROFILES, SIZE_BY_KEY, STORAGE_PROFILES, profile_words
from ..contracts import AssetDetails, ModelStorage
from ..rack_models import sized_rack_shell_key
from ..reference_models import REFERENCE_MODELS, build_reference_asset
from . import store_detail_file, upsert_reference_asset
from .adapters import DjangoModelStorage

LICENSE = "Built-in Lab Mango reference model (original work, no third-party content)"

# Catalog name words → reference model key. Specific types come before general fallbacks.
STATION_TYPE_WORDS: tuple[tuple[frozenset[str], str], ...] = (
    *profile_words(RACK_PROFILES[:2] + STORAGE_PROFILES),
    # Embedded lab stations (batch 3): their phrases come before the single words they contain (hil, mobile,
    # cart, battery, dut, locker, rack).
    (frozenset({"tabletop rack", "benchtop rack", "6u rack", "6u open frame"}), "tabletop-rack-6u"),
    (frozenset({"hil rack cart", "mobile hil rack", "mobile rack", "16u rack"}), "mobile-hil-rack-cart-16u"),
    (
        frozenset({"hil operator workstation", "hil workstation", "hil desk", "operator desk"}),
        "hil-operator-workstation",
    ),
    (frozenset({"harness board", "harness test board", "ecu test board"}), "ecu-harness-test-board"),
    (frozenset({"battery test cabinet", "battery test station", "cell test cabinet"}), "battery-test-cabinet"),
    (frozenset({"pegboard", "tool wall", "tool board"}), "pegboard-tool-wall"),
    (frozenset({"cable rack", "harness rack", "cable cart"}), "cable-harness-rack"),
    (frozenset({"charging locker", "device locker", "dut locker"}), "device-charging-locker"),
    (frozenset({"control test panel", "din rail panel", "plc test panel", "test panel"}), "din-rail-test-panel"),
    # Facility enclosures: multi-word names first. The bare acronyms UPS, PDU and RPP follow the general
    # furniture words at the end, so "Lab bench with UPS" stays a workbench. CRAH (perimeter unit) has no
    # reference model; it is not mapped to the in-row cooler.
    (frozenset({"battery cabinet", "battery cabinets"}), "battery-cabinet"),
    (
        frozenset({"power distribution cabinet", "power distribution cabinets"}),
        "power-distribution-cabinet",
    ),
    (frozenset({"in row cooler", "in row coolers"}), "in-row-cooler"),
    (frozenset({"cdu", "cdus", "liquid cooling"}), "liquid-cooling-cdu"),
    (frozenset({"transfer switch", "transfer switches"}), "automatic-transfer-switch"),
    (frozenset({"load bank", "load banks"}), "load-bank"),
    (frozenset({"fan wall", "fan walls"}), "fan-wall"),
    (frozenset({"heat exchanger", "heat exchangers"}), "heat-exchanger"),
    (frozenset({"coolant manifold", "coolant manifolds"}), "coolant-manifold"),
    (frozenset({"telecom rectifier", "telecom rectifiers"}), "telecom-rectifier"),
    (frozenset({"plc control cabinet", "plc control cabinets"}), "plc-control-cabinet"),
    (frozenset({"instrument stack", "instrument stacks"}), "instrument-stack"),
    (frozenset({"timing reference", "timing references"}), "timing-reference"),
    (frozenset({"testbench", "embedded", "dut"}), "embedded-test-rack"),
    (frozenset({"hil", "simulator"}), "hil-test-rack"),
    (frozenset({"chamber", "climatic", "thermal", "environmental", "oven"}), "thermal-chamber"),
    (frozenset({"fume", "hood", "extraction", "exhaust"}), "fume-hood"),
    (frozenset({"flammable", "hazard", "safety", "battery"}), "safety-cabinet"),
    (
        frozenset({"12u open frame", "open frame rack 12u", "12u network rack", "12u server rack", "12u rack"}),
        "open-frame-rack-12u",
    ),
    (frozenset({"two tier instrument bench", "2 tier instrument bench"}), "two-tier-instrument-bench"),
    (frozenset({"esd assembly table", "esd assembly bench"}), "esd-assembly-table"),
    (frozenset({"sit stand desk", "sit stand engineering desk"}), "sit-stand-engineering-desk"),
    (frozenset({"anti vibration table", "vibration isolation table"}), "vibration-isolation-table"),
    (frozenset({"perforated cleanroom table", "perforated cleanroom workbench"}), "perforated-cleanroom-table"),
    (frozenset({"mobile tool drawer cabinet", "rolling tool cabinet"}), "mobile-tool-drawer-cabinet"),
    (frozenset({"electronics dry cabinet", "dry storage cabinet"}), "electronics-dry-cabinet"),
    (
        frozenset(
            {"ventilated locker", "ventilated equipment locker", "six compartment locker", "6 compartment locker"}
        ),
        "ventilated-equipment-locker",
    ),
    (frozenset({"drawer", "drawers", "parts", "smd", "component"}), "component-drawer-cabinet"),
    (frozenset({"cart", "trolley", "mobile", "rolling"}), "mobile-lab-cart"),
    (frozenset({"gantry", "bridge", "overhead", "cableway"}), "cable-tray-overhead"),
    (frozenset({"corner"}), "esd-corner-bench"),
    (frozenset({"chair", "stool", "seating"}), "lab-chair"),
    (frozenset({"network rack", "network racks", "800 mm rack", "800 mm racks"}), "network-rack-42u-800x1000"),
    (frozenset({"rack", "racks"}), "server-rack"),
    (frozenset({"table", "desk", "bench", "workbench", "workstation"}), "lab-workbench"),
    (frozenset({"cabinet", "enclosure", "locker"}), "storage-cabinet"),
    (frozenset({"shelf", "shelves", "shelving"}), "storage-shelving"),
    (frozenset({"ups", "upss"}), "modular-ups"),
    (frozenset({"pdu", "pdus", "rpp", "rpps"}), "power-distribution-cabinet"),
)
CATEGORY_WORDS: tuple[tuple[frozenset[str], str], ...] = (
    (frozenset({"kvm console", "rack kvm", "kvm drawer"}), "rack-kvm-console"),
    *BATCH_4_WORDS,
    # Embedded lab devices (batch 3): specific phrases before the general words further down.
    (frozenset({"hil io chassis", "hil i o chassis", "hil io"}), "hil-io-chassis"),
    (frozenset({"programmable power shelf", "power shelf"}), "programmable-power-shelf"),
    (frozenset({"can gateway", "bus gateway"}), "can-gateway"),
    (frozenset({"console server", "console servers"}), "serial-console-server"),
    (frozenset({"relay matrix", "switch matrix"}), "relay-switch-matrix"),
    (frozenset({"bench multimeter", "benchtop multimeter", "6 5 digit"}), "bench-digital-multimeter"),
    (frozenset({"usb oscilloscope", "pc oscilloscope"}), "usb-oscilloscope-module"),
    (frozenset({"can interface", "can fd interface", "bus interface"}), "multi-channel-can-interface"),
    (
        frozenset({"media converter", "automotive ethernet", "100base t1", "1000base t1"}),
        "automotive-ethernet-converter",
    ),
    (frozenset({"relay module", "relay board"}), "din-relay-module"),
    (frozenset({"power strip", "outlet strip", "switched outlets"}), "switched-bench-power-strip"),
    (frozenset({"serial hub", "console hub", "usb serial"}), "usb-serial-console-hub"),
    (frozenset({"battery emulator", "vehicle battery"}), "vehicle-battery-emulator"),
    (frozenset({"access point", "wireless router", "wifi router", "wi fi router"}), "wireless-test-router"),
    (frozenset({"remote io", "remote i o", "io module", "i o module", "fieldbus"}), "din-remote-io-module"),
    (frozenset({"sbc cluster", "board cluster", "compute cluster"}), "sbc-cluster-tray"),
    (frozenset({"thermocouple", "temperature logger"}), "thermocouple-data-logger"),
    (frozenset({"inspection camera", "microscope camera"}), "inspection-camera-arm"),
    (frozenset({"blade", "blades"}), "blade-chassis"),
    (frozenset({"tape library", "tape libraries"}), "tape-library"),
    (
        frozenset({"fiber patch panel", "fiber patch panels", "fibre patch panel", "fibre patch panels"}),
        "fiber-patch-panel",
    ),
    (frozenset({"patch panel", "patch panels"}), "copper-patch-panel"),
    (frozenset({"optical transport", "dwdm"}), "dwdm-shelf"),
    (frozenset({"gpu server", "gpu servers"}), "gpu-server"),
    (frozenset({"rack server", "rack servers"}), "rack-server"),
    (frozenset({"multi node chassis"}), "multi-node-chassis"),
    (frozenset({"optical router", "optical routers"}), "optical-router"),
    (frozenset({"spine switch", "spine switches"}), "spine-switch"),
    (frozenset({"nvme"}), "nvme-shelf"),
    (frozenset({"disk enclosure", "disk enclosures"}), "disk-enclosure"),
    (frozenset({"rack instrument", "rack instruments"}), "rack-instrument"),
    (frozenset({"rack battery", "rack batteries"}), "rack-battery"),
    (frozenset({"rectifier shelf", "rectifier shelves"}), "rectifier-shelf"),
    (
        frozenset({"workstation laptop", "workstation laptops", "16 inch laptop", "16 inch laptops"}),
        "workstation-laptop-16",
    ),
    (frozenset({"laptop", "laptops"}), "laptop-13"),
    (frozenset({"mini pc", "mini pcs"}), "mini-pc"),
    (frozenset({"compact workstation", "compact workstations"}), "compact-workstation"),
    (
        frozenset({"sff desktop", "sff desktops", "small form factor desktop", "small form factor desktops"}),
        "sff-desktop",
    ),
    (frozenset({"fpga", "fpgas"}), "fpga-development-kit"),
    (
        frozenset(
            {
                "motor control board",
                "motor control boards",
                "motor control development board",
                "motor control development boards",
            }
        ),
        "motor-control-development-board",
    ),
    (frozenset({"sensor development kit", "sensor development kits"}), "sensor-development-kit"),
    (frozenset({"esd parts bin", "stackable parts bin", "esd storage bin"}), "esd-parts-bin"),
    (frozenset({"instrument transit case", "instrument transport case"}), "instrument-transit-case"),
    (frozenset({"source measure unit"}), "source-measure-unit"),
    (frozenset({"rf shielded test box", "rf shielded box"}), "rf-shielded-test-box"),
    (frozenset({"handheld thermal camera", "thermal imaging camera"}), "handheld-thermal-camera"),
    (frozenset({"breakout box", "ecu breakout", "harness breakout"}), "can-bus-breakout-box"),
    (frozenset({"ac power source", "programmable ac source", "ac source"}), "programmable-ac-source"),
    (frozenset({"vector network analyzer", "network analyzer"}), "vector-network-analyzer"),
    (frozenset({"hot air rework", "preheater", "smd rework"}), "hot-air-rework-station"),
    (frozenset({"battery simulator", "cell simulator", "bms simulator"}), "battery-cell-simulator"),
    (frozenset({"fume extractor", "solder fume extractor"}), "esd-fume-extractor"),
    (frozenset({"edge gateway", "industrial pc", "fanless gateway"}), "industrial-edge-gateway"),
    (frozenset({"lidar", "radar sensor", "adas sensor"}), "automotive-radar-lidar-sensor"),
    (frozenset({"lcr meter", "lcr", "impedance analyzer", "impedance meter"}), "lcr-impedance-meter"),
    (frozenset({"power analyzer", "power quality analyzer", "power meter"}), "power-quality-analyzer"),
    (frozenset({"can logger", "bus logger", "automotive data logger", "can data logger"}), "protocol-can-logger"),
    (frozenset({"data acquisition", "daq", "switch unit", "data logger"}), "data-acquisition-mainframe"),
    (frozenset({"esd simulator", "esd gun", "esd generator", "electrostatic discharge"}), "esd-simulator-gun"),
    (
        frozenset({"hipot", "hipot tester", "insulation tester", "safety analyzer", "dielectric"}),
        "hipot-safety-tester",
    ),
    (
        frozenset({"rf signal generator", "vector signal generator", "signal generator", "microwave generator"}),
        "rf-signal-generator",
    ),
    (
        frozenset({"rf power amplifier", "rf amplifier", "power amplifier", "broadband amplifier"}),
        "rf-power-amplifier",
    ),
    (frozenset({"gnss simulator", "gps simulator", "gnss rf simulator"}), "gnss-rf-simulator"),
    (
        frozenset({"hv dc supply", "high voltage dc", "bidirectional dc supply", "regenerative dc"}),
        "high-voltage-dc-supply",
    ),
    (
        frozenset({"analytical balance", "lab balance", "precision scale", "microbalance"}),
        "precision-analytical-balance",
    ),
    (frozenset({"vibration shaker", "electrodynamic shaker", "shaker table"}), "benchtop-vibrating-shaker"),
    (frozenset({"pxie", "pxie chassis", "pxi chassis", "modular hil chassis"}), "pxie-modular-chassis"),
    (frozenset({"pcb mill", "pcb milling", "cnc pcb", "circuit board plotter"}), "pcb-milling-router"),
    (frozenset({"usb pd", "usb pd analyzer", "usb protocol analyzer", "usb4 analyzer"}), "usb-pd-protocol-analyzer"),
    (frozenset({"label printer", "cable printer", "wire marker", "heat shrink printer"}), "lab-label-printer"),
    (frozenset({"ultrasonic cleaner", "ultrasonic bath", "pcb cleaner"}), "benchtop-ultrasonic-cleaner"),
    (frozenset({"reflow oven", "smd reflow", "pcb reflow", "convection oven"}), "pcb-reflow-oven"),
    (frozenset({"decade box", "resistance decade", "resistor decade", "rtd simulator"}), "precision-decade-box"),
    (frozenset({"3d printer", "additive manufacturing", "fdm printer", "corexy printer"}), "engineering-3d-printer"),
    (frozenset({"oscilloscope", "scope", "mso", "dso"}), "oscilloscope"),
    (frozenset({"spectrum", "rf", "vna", "signal", "antenna"}), "rf-signal-analyzer"),
    (frozenset({"waveform", "generator", "awg", "function"}), "waveform-generator"),
    (frozenset({"load", "eload"}), "electronic-dc-load"),
    (frozenset({"multimeter", "dmm", "fluke"}), "fluke-multimeter"),
    (frozenset({"microscope", "optics", "inspection"}), "stereo-microscope"),
    (frozenset({"solder", "soldering", "rework", "hotair"}), "soldering-rework-station"),
    (frozenset({"ups", "pdu"}), "rack-ups-pdu"),
    (frozenset({"power", "psu", "supply", "battery"}), "dc-power-supply"),
    (frozenset({"networking", "network", "switch", "switches", "router", "ethernet", "lan"}), "network-switch"),
    (
        frozenset({"debugging", "debugger", "debug", "jtag", "swd", "logic", "probe", "trace"}),
        "logic-analyzer-debugger",
    ),
    (
        frozenset({"embedded", "board", "boards", "devkit", "dut", "ecu", "mcu", "fpga", "microcontroller", "target"}),
        "embedded-dev-kit",
    ),
    (frozenset({"furniture", "chair", "stool", "seating"}), "lab-chair"),
    (frozenset({"computing", "computer", "computers", "pc", "server", "servers", "workstation"}), "computer"),
    (frozenset({"display", "displays", "monitor", "monitors", "screen"}), "monitor"),
    (frozenset({"instrument", "instruments", "measurement", "test", "laboratory"}), "benchtop-instrument"),
)
# Specific hardware product model keywords (matched against "<manufacturer> <model name>").
PRODUCT_MODEL_WORDS: tuple[tuple[frozenset[str], str], ...] = (
    (frozenset({"gyc20", "gyc 20"}), "smart-key-cabinet-20"),
    (frozenset({"ds2278", "ds 2278"}), "barcode-scanner-stand"),
    (frozenset({"thinkpad p16", "precision 7680"}), "workstation-laptop-16"),
    (frozenset({"macbook air 13", "xps 13"}), "laptop-13"),
    (frozenset({"intel nuc", "mac mini"}), "mini-pc"),
    (frozenset({"mac studio"}), "compact-workstation"),
    (frozenset({"optiplex sff"}), "sff-desktop"),
    (frozenset({"vn1640a", "vn 1640a"}), "vector-vn1640a"),
    (frozenset({"vn5610a", "vn 5610a", "vn5610", "vn 5610"}), "vector-vn5610a"),
    (frozenset({"vn5650", "vn 5650", "vn5240", "vn 5240"}), "vector-vn5650"),
    (frozenset({"vn7640", "vn 7640"}), "vector-vn7640"),
    (frozenset({"vn4610", "vn 4610"}), "vector-vn4610"),
    (frozenset({"vn8914", "vn 8914"}), "vector-vn8914"),
    (frozenset({"keithley 2450", "keithley model 2450"}), "source-measure-unit"),
    (frozenset({"ts7124", "ts7124m"}), "rf-shielded-test-box"),
    (frozenset({"flir e8 pro"}), "handheld-thermal-camera"),
    (frozenset({"pcan usb fd", "pcanusbfd"}), "usb-can-fd-interface"),
    (frozenset({"da14531 00fxdevkt", "da14531mod 00devkt"}), "ble-development-kit"),
    (frozenset({"ppk2", "power profiler kit ii"}), "current-profiler"),
    (frozenset({"hb30a7ame", "st7300usbm"}), "industrial-usb-hub"),
    (frozenset({"sn390", "kit sn 390", "proskit sn 390"}), "pcb-assembly-holder"),
    (frozenset({"tdp0500", "tdp1000"}), "differential-probe"),
    (frozenset({"breakout box", "bob 32", "ecu breakout"}), "can-bus-breakout-box"),
    (frozenset({"chroma 61500", "chroma 61600", "ac6800", "ac source"}), "programmable-ac-source"),
    (frozenset({"znb", "zna", "e5080b", "pna", "vector network analyzer"}), "vector-network-analyzer"),
    (frozenset({"quick 861dw", "hot air", "preheater", "wtha 1"}), "hot-air-rework-station"),
    (frozenset({"bms simulator", "cell simulator", "41 752", "8700b"}), "battery-cell-simulator"),
    (frozenset({"zero smog", "fume extractor", "fa 430"}), "esd-fume-extractor"),
    (frozenset({"kvm console", "cl1000", "cl5708", "lcd kvm"}), "rack-kvm-console"),
    (frozenset({"neousys", "vecow", "advantech ark", "edge gateway"}), "industrial-edge-gateway"),
    (
        frozenset({"ouster", "hesai", "velodyne", "lidar", "continental ars", "radar sensor"}),
        "automotive-radar-lidar-sensor",
    ),
    (frozenset({"e4980a", "e4980al", "im3536", "im3533", "lcr meter"}), "lcr-impedance-meter"),
    (frozenset({"wt1800", "wt1800e", "wt5000", "wt3000", "yokogawa wt", "power analyzer"}), "power-quality-analyzer"),
    (frozenset({"daq970a", "daq973a", "34970a", "34972a"}), "data-acquisition-mainframe"),
    (frozenset({"nsg 438", "nsg 437", "em test dito", "ess b3011", "esd simulator", "esd gun"}), "esd-simulator-gun"),
    (frozenset({"chroma 19032", "chroma 19052", "st5520", "hal 104", "hipot"}), "hipot-safety-tester"),
    (frozenset({"smbv100b", "smbv100a", "n5182b", "n5172b", "smw200a", "rf signal generator"}), "rf-signal-generator"),
    (frozenset({"elmasonic", "branson cpx", "ultrasonic cleaner", "ultrasonic bath"}), "benchtop-ultrasonic-cleaner"),
    (frozenset({"protoflow", "ro300fc", "t 962", "reflow oven"}), "pcb-reflow-oven"),
    (frozenset({"time 1040", "prs 200", "decade box", "resistance decade"}), "precision-decade-box"),
    (
        frozenset({"bambu lab x1e", "x1e", "x1 carbon", "prusa core one", "ultimaker s7", "3d printer"}),
        "engineering-3d-printer",
    ),
    (frozenset({"mettler toledo xpr", "xpr205", "cubis ii", "analytical balance"}), "precision-analytical-balance"),
    (frozenset({"250w1000c", "bba150", "bba100", "rf power amplifier"}), "rf-power-amplifier"),
    (frozenset({"gss7000", "gss9000", "spirent gss", "gnss simulator"}), "gnss-rf-simulator"),
    (frozenset({"gl2400", "gl3200", "gl5350", "neovi ion", "can logger"}), "protocol-can-logger"),
    (frozenset({"ea psb", "psb 10000", "rp7900", "regatron topcon", "hv dc supply"}), "high-voltage-dc-supply"),
    (frozenset({"et 139", "tv 51110", "vibration shaker", "electrodynamic shaker"}), "benchtop-vibrating-shaker"),
    (frozenset({"pxie 1085", "pxie 1082", "pxie 1092", "40 923", "pxie chassis"}), "pxie-modular-chassis"),
    (frozenset({"protomat", "s104", "bantam tools", "pcb mill"}), "pcb-milling-router"),
    (frozenset({"voyager m310", "voyager m310e", "beagle usb", "usb pd analyzer"}), "usb-pd-protocol-analyzer"),
    (frozenset({"bbp37", "bmp71", "pt p950nw", "brady bbp", "label printer"}), "lab-label-printer"),
    (frozenset({"vt8012", "vt8012a", "vt8006", "vt1004", "vt2004", "vt6051", "vtsystem"}), "vector-vt-system"),
    (frozenset({"vn5620", "vn5620a", "vn5640"}), "vector-vn5620"),
    (
        frozenset({"vn1630", "vn1630a", "vn1640", "vn1610", "vn1611", "cancase", "cancasexl"}),
        "vector-vn1630a",
    ),
    (frozenset({"lauterbach", "trace32", "powerdebug", "powertrace"}), "lauterbach-powerdebug"),
    (frozenset({"segger", "jlink", "jtrace"}), "segger-jlink"),
    (frozenset({"saleae", "logic16", "logicpro"}), "logic-analyzer-debugger"),
    (frozenset({"raspberry", "rpi", "rpi4", "rpi5", "raspi"}), "raspberry-pi"),
    (frozenset({"nucleo", "stm32", "stm32h7", "stm32f4", "stmicroelectronics"}), "stm32-nucleo-board"),
    (frozenset({"adas", "ecu", "domain", "powertrain", "bosch"}), "automotive-ecu-dut"),
    (frozenset({"dp831", "dp831a", "dp832", "dp832a", "dp821", "dp811", "rigol"}), "rigol-dp831"),
    (frozenset({"toellner", "toe8952", "toe8951", "8952", "8951", "8950"}), "toellner-toe8952"),
    (frozenset({"itech", "it8512", "it8512a", "it8511", "dl3021", "dl3031", "eload"}), "electronic-dc-load"),
    (frozenset({"33522b", "33500b", "33600a", "dg4000", "dg4162", "awg", "waveform"}), "waveform-generator"),
    (frozenset({"fluke", "87v", "179", "289", "handheld"}), "fluke-multimeter"),
    (frozenset({"34461a", "34465a", "8846a", "truevolt", "dmm"}), "benchtop-instrument"),
    (frozenset({"e36312a", "e36313a", "nge100", "nge103"}), "dc-power-supply"),
    (frozenset({"microscope", "amscope", "leica", "trinocular"}), "stereo-microscope"),
    (frozenset({"weller", "wt2m", "wt1010", "hakko", "fx888d", "quick861dw"}), "soldering-rework-station"),
    (frozenset({"oscilloscope", "mso", "dso", "tektronix", "rto", "rtb", "mxo"}), "oscilloscope"),
    (frozenset({"spectrum", "vna", "fsw", "fsv", "fsva"}), "rf-signal-analyzer"),
    *BATCH_4_WORDS,
    (frozenset({"switch", "catalyst", "aruba", "netgear"}), "network-switch"),
    (frozenset({"ups", "smartups", "pdu", "apc"}), "rack-ups-pdu"),
    (frozenset({"monitor", "ultrasharp", "display", "thinkvision"}), "monitor"),
    (frozenset({"optiplex", "precision", "thinkstation", "thinkcentre", "desktop", "workstation"}), "computer"),
)


@dataclass
class SeedReport:
    created: list[str] = field(default_factory=list)
    updated: list[str] = field(default_factory=list)
    existing: list[str] = field(default_factory=list)
    station_types: list[str] = field(default_factory=list)
    equipment_categories: list[str] = field(default_factory=list)
    product_models: list[str] = field(default_factory=list)


def match_reference(name: str, words: Iterable[tuple[frozenset[str], str]]) -> str | None:
    label = " " + " ".join(re.findall(r"[a-z0-9]+", name.lower())) + " "
    return next((key for aliases, key in words if any(f" {alias} " in label for alias in aliases)), None)


def category_size_mm(name: str) -> tuple[int, int, int] | None:
    """Typical size for a category name, from the batch-4 alias table (``BATCH_4_WORDS``) only.

    The category seed checks earlier alias tables first, so a name matching both (for example "KVM console
    keyboard") can be seeded with one model and sized from another. Used for placement estimates only.
    """
    key = match_reference(name, BATCH_4_WORDS)
    return SIZE_BY_KEY[key] if key else None


# Rack models below the sized 42U shells, by the units their rails hold.
SMALL_RACKS = ((6, "tabletop-rack-6u"), (12, "open-frame-rack-12u"), (16, "mobile-hil-rack-cart-16u"))
SMALL_RACK_KEYS = frozenset(key for _, key in SMALL_RACKS) | {"hil-test-rack"}
NAMED_RACK_CAPACITIES = {"wall-mount-rack-9u": 9, "two-post-relay-rack-45u": 45}


def station_type_reference_key(name: str, kind: str, default_rack_units: int | None) -> str | None:
    """The default model for a station type. A rack-kind type gets a sized rack shell (from its units, and 800 mm
    wide for a network rack), never a storage cabinet or bench model; the small frames and HIL cabinet stay."""
    key = match_reference(name, STATION_TYPE_WORDS)
    if kind != StationKind.RACK or key in SMALL_RACK_KEYS:
        return key
    if key in NAMED_RACK_CAPACITIES and (
        default_rack_units is None or default_rack_units <= NAMED_RACK_CAPACITIES[key]
    ):
        return key
    if default_rack_units is not None:
        # The smallest frame that holds the units: 6U tabletop, 12U open frame, 16U mobile cart.
        small = next((small_key for units, small_key in SMALL_RACKS if default_rack_units <= units), None)
        if small:
            return small
    network = key is not None and key.startswith("network-rack")
    return sized_rack_shell_key(
        units=default_rack_units, width_mm=800 if network else None, depth_mm=1000 if network else None
    )


def _assign_defaults(model, words, asset_ids: dict[str, int], *, select_related: tuple[str, ...] = ()) -> list[str]:
    assigned = []
    with transaction.atomic():
        qs = model.objects.select_for_update().filter(visual_model__isnull=True).order_by("pk")
        if select_related:
            qs = qs.select_related(*select_related)
        for row in qs:
            label = f"{row.manufacturer.name} {row.name}" if select_related else row.name
            if model is StationType:
                key = station_type_reference_key(row.name, row.kind, row.default_rack_units)
            else:
                key = match_reference(label, words)
            if key is None:
                continue
            # Filtered again on the update so a choice saved meanwhile is kept.
            if model.objects.filter(pk=row.pk, visual_model__isnull=True).update(visual_model_id=asset_ids[key]):
                assigned.append(f"{label} → {key}")
    return assigned


def seed_reference_models(*, storage: ModelStorage | None = None, assign_defaults: bool = True) -> SeedReport:
    storage = storage or DjangoModelStorage()
    report = SeedReport()
    asset_ids: dict[str, int] = {}
    for model in REFERENCE_MODELS:
        details = AssetDetails(name=model.name, license=LICENSE, surface=model.surface)
        content, spec = build_reference_asset(model)
        asset, status = upsert_reference_asset(model.key, content, details, storage=storage, storage_spec=spec)
        detail_content, _ = build_reference_asset(model, detail="detail")
        if store_detail_file(asset.pk, detail_content, storage=storage, bump_version=status == "existing"):
            status = "updated" if status == "existing" else status
        asset_ids[model.key] = asset.pk
        if status == "created":
            report.created.append(model.name)
        elif status == "updated":
            report.updated.append(model.name)
        else:
            report.existing.append(model.name)
    if assign_defaults:
        report.station_types = _assign_defaults(StationType, STATION_TYPE_WORDS, asset_ids)
        report.equipment_categories = _assign_defaults(EquipmentCategory, CATEGORY_WORDS, asset_ids)
        report.product_models = _assign_defaults(
            EquipmentProductModel, PRODUCT_MODEL_WORDS, asset_ids, select_related=("manufacturer",)
        )
    return report
