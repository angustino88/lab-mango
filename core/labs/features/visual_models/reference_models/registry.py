"""The library: ``REFERENCE_MODELS`` and the functions that build each model's files."""

from collections.abc import Callable
from dataclasses import dataclass
from functools import partial
from typing import Any

from ..storage_spec import validate_storage_spec
from .additional_lab import (
    automotive_radar_lidar_sensor,
    battery_cell_simulator,
    can_bus_breakout_box,
    esd_fume_extractor,
    hot_air_rework_station,
    industrial_edge_gateway,
    programmable_ac_source,
    rack_kvm_console,
    vector_network_analyzer,
)
from .automotive_lab import (
    _ASSEMBLY_TABLE_SIZE,
    _TIERED_BENCH_HEIGHT,
    automotive_ecu_dut,
    ble_development_kit,
    current_profiler,
    differential_probe,
    electronic_dc_load,
    electronics_dry_cabinet,
    embedded_test_rack,
    esd_assembly_table,
    esd_parts_bin,
    fluke_multimeter,
    handheld_thermal_camera,
    industrial_usb_hub,
    instrument_transit_case,
    lauterbach_powerdebug,
    mobile_tool_drawer_cabinet,
    open_frame_rack_12u,
    pcb_assembly_holder,
    perforated_cleanroom_table,
    raspberry_pi,
    rf_shielded_test_box,
    rigol_dp831,
    segger_jlink,
    sit_stand_engineering_desk,
    source_measure_unit,
    stereo_microscope,
    stm32_nucleo_board,
    toellner_toe8952,
    two_tier_instrument_bench,
    usb_can_fd_interface,
    vector_vn1630a,
    vector_vn5620,
    vector_vt_system,
    ventilated_equipment_locker,
    vibration_isolation_table,
    waveform_generator,
)
from .batch_2 import (
    benchtop_vibrating_shaker,
    gnss_rf_simulator,
    high_voltage_dc_supply,
    lab_label_printer,
    pcb_milling_router,
    precision_analytical_balance,
    protocol_can_logger,
    pxie_modular_chassis,
    rf_power_amplifier,
    usb_pd_protocol_analyzer,
)
from .builder import Builder, detail_level
from .core_models import (
    _STANDARD_RACK_DEVICES,
    BOARDS,
    DESKTOPS,
    FACILITIES,
    RACK_SHELLS,
    benchtop_instrument,
    computer_model,
    computer_tower,
    development_board,
    facility,
    lab_workbench,
    monitor,
    rack_device,
    server_rack,
    storage_cabinet,
    storage_shelving,
    vesa_monitor,
)
from .desk_peripherals import DESK_PERIPHERALS
from .embedded_batch_3 import (
    automotive_ethernet_converter,
    bench_digital_multimeter,
    din_relay_module,
    din_remote_io_module,
    inspection_camera_arm,
    multi_channel_can_interface,
    sbc_cluster_tray,
    switched_bench_power_strip,
    thermocouple_data_logger,
    usb_oscilloscope_module,
    usb_serial_console_hub,
    vehicle_battery_emulator,
    wireless_test_router,
)
from .embedded_lab import (
    dc_power_supply,
    embedded_dev_kit,
    hil_test_rack,
    logic_analyzer_debugger,
    network_switch,
    oscilloscope,
    rack_ups_pdu,
    rf_signal_analyzer,
    soldering_rework_station,
    thermal_chamber,
)
from .lab_furniture import (
    cable_tray_overhead,
    component_drawer_cabinet,
    esd_corner_bench,
    fume_hood,
    lab_chair,
    mobile_lab_cart,
    safety_cabinet,
)
from .precision_test import (
    benchtop_ultrasonic_cleaner,
    data_acquisition_mainframe,
    engineering_3d_printer,
    esd_simulator_gun,
    hipot_safety_tester,
    lcr_impedance_meter,
    pcb_reflow_oven,
    power_quality_analyzer,
    precision_decade_box,
    rf_signal_generator,
)
from .rack_accessories import RACK_ACCESSORIES_BATCH_4
from .stations import (
    _HIL_DESK_HEIGHT,
    _HIL_DESK_SURFACE,
    battery_test_cabinet,
    cable_harness_rack,
    device_charging_locker,
    din_rail_test_panel,
    ecu_harness_test_board,
    hil_operator_workstation,
    mobile_hil_rack_cart,
    pegboard_tool_wall,
    tabletop_rack_6u,
)
from .storage_batch_4 import STORAGE_BATCH_4
from .vector_interfaces import (
    vector_vn1640a,
    vector_vn4610,
    vector_vn5610a,
    vector_vn5650,
    vector_vn7640,
    vector_vn8914,
)

EMBEDDED_BATCH_3: tuple[tuple[str, str, Callable[[], Builder]], ...] = (
    ("bench-digital-multimeter", "Bench digital multimeter 6½ digit", bench_digital_multimeter),
    ("usb-oscilloscope-module", "USB oscilloscope module 4 channel", usb_oscilloscope_module),
    ("multi-channel-can-interface", "Four-channel CAN FD interface", multi_channel_can_interface),
    ("automotive-ethernet-converter", "Automotive Ethernet media converter", automotive_ethernet_converter),
    ("din-relay-module", "Eight-channel DIN relay module", din_relay_module),
    ("switched-bench-power-strip", "Switched bench power strip", switched_bench_power_strip),
    ("usb-serial-console-hub", "Serial console hub 8 port", usb_serial_console_hub),
    ("vehicle-battery-emulator", "Vehicle battery emulator", vehicle_battery_emulator),
    ("wireless-test-router", "Wireless test access point", wireless_test_router),
    ("din-remote-io-module", "DIN remote I/O node", din_remote_io_module),
    ("sbc-cluster-tray", "Single-board computer cluster", sbc_cluster_tray),
    ("thermocouple-data-logger", "Thermocouple data logger", thermocouple_data_logger),
    ("inspection-camera-arm", "Bench inspection camera", inspection_camera_arm),
    ("tabletop-rack-6u", "Tabletop open-frame rack 6U", tabletop_rack_6u),
    ("mobile-hil-rack-cart-16u", "Mobile HIL rack cart 16U", mobile_hil_rack_cart),
    ("ecu-harness-test-board", "ECU harness test board", ecu_harness_test_board),
    ("battery-test-cabinet", "Battery test cabinet", battery_test_cabinet),
    ("pegboard-tool-wall", "Pegboard tool wall", pegboard_tool_wall),
    ("cable-harness-rack", "Cable and harness rack", cable_harness_rack),
    ("device-charging-locker", "DUT charging locker", device_charging_locker),
    ("din-rail-test-panel", "DIN-rail control test panel", din_rail_test_panel),
)


@dataclass(frozen=True)
class ReferenceModel:
    key: str
    name: str
    build: Callable[[], Builder]
    surface: float = 1.0  # work-surface height as a fraction of model height


def _dcim_name(key: str) -> str:
    """Keep common equipment acronyms legible in library filters."""
    terms = {"gpu", "pc", "plc", "cdu", "ups", "dwdm", "fpga", "sff"}
    words = key.split("-")
    words[0] = words[0].capitalize()
    return "Reference · " + " ".join(
        "NVMe"
        if word.lower() == "nvme"
        else word.upper()
        if word.lower() in terms or word in {"42u", "45u", "48u"}
        else word
        for word in words
    )


REFERENCE_MODELS: tuple[ReferenceModel, ...] = (
    ReferenceModel("server-rack", "Reference · Server rack 42U", server_rack),
    *(
        ReferenceModel(key, _dcim_name(key), partial(server_rack, dimensions))
        for key, dimensions in RACK_SHELLS.items()
    ),
    *(
        ReferenceModel(key, _dcim_name(key), partial(build, key))
        for table, build in (
            (_STANDARD_RACK_DEVICES, rack_device),
            (FACILITIES, facility),
            (DESKTOPS, computer_model),
            (BOARDS, development_board),
        )
        for key in table
    ),
    ReferenceModel("lab-workbench", "Reference · Lab workbench", lab_workbench, surface=round(0.904 / 1.74, 3)),
    ReferenceModel("storage-cabinet", "Reference · Storage cabinet", storage_cabinet),
    ReferenceModel("storage-shelving", "Reference · Storage shelving", storage_shelving),
    ReferenceModel("benchtop-instrument", "Reference · Benchtop instrument", benchtop_instrument),
    ReferenceModel("computer", "Reference · Desktop computer", computer_tower),
    ReferenceModel("monitor", "Reference · Monitor", monitor),
    ReferenceModel("vesa-monitor", "Reference · Monitor (VESA mount)", vesa_monitor),
    # Embedded systems lab components
    ReferenceModel("dc-power-supply", "Reference · Programmable DC power supply", dc_power_supply),
    ReferenceModel("oscilloscope", "Reference · Mixed-signal oscilloscope", oscilloscope),
    ReferenceModel("logic-analyzer-debugger", "Reference · JTAG debugger & logic analyzer", logic_analyzer_debugger),
    ReferenceModel("embedded-dev-kit", "Reference · Embedded dev board & DUT rig", embedded_dev_kit),
    ReferenceModel("network-switch", "Reference · Managed network switch 1U", network_switch),
    ReferenceModel("hil-test-rack", "Reference · HIL test cabinet", hil_test_rack, surface=round(0.983 / 2.07, 3)),
    ReferenceModel("soldering-rework-station", "Reference · Soldering & rework station", soldering_rework_station),
    ReferenceModel("thermal-chamber", "Reference · Environmental test chamber", thermal_chamber),
    ReferenceModel("rack-ups-pdu", "Reference · Rack UPS & power distribution", rack_ups_pdu),
    ReferenceModel("rf-signal-analyzer", "Reference · RF spectrum & signal analyzer", rf_signal_analyzer),
    # Specific automotive & embedded hardware reference models
    ReferenceModel("vector-vn1630a", "Reference · Vector VN1630A CAN/LIN interface", vector_vn1630a),
    ReferenceModel("vector-vn1640a", "Reference · Vector VN1640A CAN FD/LIN interface", vector_vn1640a),
    ReferenceModel("vector-vn5610a", "Reference · Vector VN5610A Ethernet/CAN interface", vector_vn5610a),
    ReferenceModel("vector-vn5620", "Reference · Vector VN5620 Ethernet/CAN interface", vector_vn5620),
    ReferenceModel("vector-vn5650", "Reference · Vector VN5650 multi-channel Ethernet interface", vector_vn5650),
    ReferenceModel("vector-vn4610", "Reference · Vector VN4610 V2X interface", vector_vn4610),
    ReferenceModel("vector-vn7640", "Reference · Vector VN7640 multi-bus interface", vector_vn7640),
    ReferenceModel("vector-vn8914", "Reference · Vector VN8914 real-time interface", vector_vn8914),
    ReferenceModel("vector-vt-system", "Reference · Vector VT System HIL chassis", vector_vt_system),
    ReferenceModel("lauterbach-powerdebug", "Reference · Lauterbach TRACE32 PowerDebug", lauterbach_powerdebug),
    ReferenceModel("segger-jlink", "Reference · SEGGER J-Link PRO debugger", segger_jlink),
    ReferenceModel("raspberry-pi", "Reference · Raspberry Pi SBC", raspberry_pi),
    ReferenceModel("stm32-nucleo-board", "Reference · STM32 Nucleo-144 dev board", stm32_nucleo_board),
    ReferenceModel("automotive-ecu-dut", "Reference · Automotive ADAS ECU DUT", automotive_ecu_dut),
    ReferenceModel("rigol-dp831", "Reference · Rigol DP831 DC power supply", rigol_dp831),
    ReferenceModel("toellner-toe8952", "Reference · Toellner TOE 8952 DC power supply", toellner_toe8952),
    ReferenceModel("electronic-dc-load", "Reference · ITECH IT8512A+ DC electronic load", electronic_dc_load),
    ReferenceModel("waveform-generator", "Reference · Keysight 33522B waveform generator", waveform_generator),
    ReferenceModel("fluke-multimeter", "Reference · Fluke 87V digital multimeter", fluke_multimeter),
    ReferenceModel("stereo-microscope", "Reference · Trinocular PCB stereo microscope", stereo_microscope),
    ReferenceModel(
        "embedded-test-rack",
        "Reference · Mobile embedded test rack",
        embedded_test_rack,
        surface=round(0.857 / 1.98, 3),
    ),
    # Embedded bench interfaces, fixtures, and measurement accessories.
    ReferenceModel("usb-can-fd-interface", "Reference · USB CAN FD interface", usb_can_fd_interface),
    ReferenceModel("ble-development-kit", "Reference · Bluetooth LE development kit", ble_development_kit),
    ReferenceModel("current-profiler", "Reference · Embedded current profiler", current_profiler),
    ReferenceModel("industrial-usb-hub", "Reference · Industrial seven-port USB hub", industrial_usb_hub),
    ReferenceModel("pcb-assembly-holder", "Reference · PCB assembly holder", pcb_assembly_holder),
    ReferenceModel("differential-probe", "Reference · Active differential probe", differential_probe),
    ReferenceModel("source-measure-unit", "Reference · Benchtop source-measure unit", source_measure_unit),
    ReferenceModel("rf-shielded-test-box", "Reference · RF shielded test box", rf_shielded_test_box),
    ReferenceModel("handheld-thermal-camera", "Reference · Handheld thermal camera", handheld_thermal_camera),
    ReferenceModel("can-bus-breakout-box", "Reference · Automotive ECU breakout box", can_bus_breakout_box),
    ReferenceModel("programmable-ac-source", "Reference · Programmable AC/DC power source 4U", programmable_ac_source),
    ReferenceModel("vector-network-analyzer", "Reference · Vector network analyzer (VNA)", vector_network_analyzer),
    ReferenceModel(
        "hot-air-rework-station", "Reference · Hot-air SMD rework station & preheater", hot_air_rework_station
    ),
    ReferenceModel(
        "battery-cell-simulator", "Reference · Multi-channel BMS battery simulator 2U", battery_cell_simulator
    ),
    ReferenceModel("esd-fume-extractor", "Reference · Benchtop solder fume extractor", esd_fume_extractor),
    ReferenceModel("rack-kvm-console", "Reference · 1U rackmount KVM console", rack_kvm_console),
    ReferenceModel(
        "industrial-edge-gateway", "Reference · Fanless industrial edge PC & DIN gateway", industrial_edge_gateway
    ),
    ReferenceModel(
        "automotive-radar-lidar-sensor",
        "Reference · Automotive LiDAR & radar sensor DUT",
        automotive_radar_lidar_sensor,
    ),
    # Precision test, EMC compliance, thermal & prototyping lab equipment.
    ReferenceModel("lcr-impedance-meter", "Reference · Precision LCR & impedance analyzer", lcr_impedance_meter),
    ReferenceModel(
        "power-quality-analyzer", "Reference · Precision multi-channel power analyzer", power_quality_analyzer
    ),
    ReferenceModel(
        "data-acquisition-mainframe", "Reference · Modular data acquisition (DAQ) unit", data_acquisition_mainframe
    ),
    ReferenceModel("esd-simulator-gun", "Reference · IEC 61000-4-2 ESD immunity simulator", esd_simulator_gun),
    ReferenceModel("hipot-safety-tester", "Reference · AC/DC Hipot & insulation safety analyzer", hipot_safety_tester),
    ReferenceModel("rf-signal-generator", "Reference · RF & microwave vector signal generator", rf_signal_generator),
    ReferenceModel(
        "benchtop-ultrasonic-cleaner", "Reference · Digital ultrasonic PCB cleaner", benchtop_ultrasonic_cleaner
    ),
    ReferenceModel("pcb-reflow-oven", "Reference · Benchtop SMD reflow oven", pcb_reflow_oven),
    ReferenceModel("precision-decade-box", "Reference · Precision resistance decade box", precision_decade_box),
    ReferenceModel("engineering-3d-printer", "Reference · Enclosed engineering 3D printer", engineering_3d_printer),
    # Batch 2: Analytical, RF/GNSS, EV HV, vibration, PXIe HIL & prototyping lab equipment.
    ReferenceModel(
        "precision-analytical-balance",
        "Reference · Precision analytical lab balance",
        precision_analytical_balance,
    ),
    ReferenceModel("rf-power-amplifier", "Reference · Broadband RF power amplifier 3U", rf_power_amplifier),
    ReferenceModel("gnss-rf-simulator", "Reference · Multi-constellation GNSS RF simulator", gnss_rf_simulator),
    ReferenceModel("protocol-can-logger", "Reference · Automotive multi-bus data logger", protocol_can_logger),
    ReferenceModel(
        "high-voltage-dc-supply", "Reference · Bidirectional HV DC power supply 3U", high_voltage_dc_supply
    ),
    ReferenceModel(
        "benchtop-vibrating-shaker",
        "Reference · Electrodynamic vibration shaker",
        benchtop_vibrating_shaker,
    ),
    ReferenceModel("pxie-modular-chassis", "Reference · PXIe 8-slot modular HIL chassis 4U", pxie_modular_chassis),
    ReferenceModel("pcb-milling-router", "Reference · Benchtop CNC PCB prototyping mill", pcb_milling_router),
    ReferenceModel(
        "usb-pd-protocol-analyzer",
        "Reference · USB-C PD & USB4 protocol analyzer",
        usb_pd_protocol_analyzer,
    ),
    ReferenceModel("lab-label-printer", "Reference · Industrial cable & lab label printer", lab_label_printer),
    # Lab furniture components
    ReferenceModel("perforated-cleanroom-table", "Reference · Perforated cleanroom table", perforated_cleanroom_table),
    ReferenceModel(
        "mobile-tool-drawer-cabinet",
        "Reference · Mobile tool drawer cabinet",
        mobile_tool_drawer_cabinet,
        surface=0.839 / 0.857,
    ),
    ReferenceModel("electronics-dry-cabinet", "Reference · Electronics dry cabinet", electronics_dry_cabinet),
    ReferenceModel("open-frame-rack-12u", "Reference · 12U open-frame rack", open_frame_rack_12u),
    ReferenceModel("esd-assembly-table", "Reference · ESD assembly table", esd_assembly_table),
    ReferenceModel(
        "two-tier-instrument-bench",
        "Reference · Two-tier instrument bench",
        two_tier_instrument_bench,
        surface=_ASSEMBLY_TABLE_SIZE[2] / _TIERED_BENCH_HEIGHT,
    ),
    ReferenceModel("sit-stand-engineering-desk", "Reference · Sit–stand engineering desk", sit_stand_engineering_desk),
    ReferenceModel("vibration-isolation-table", "Reference · Vibration isolation table", vibration_isolation_table),
    ReferenceModel("esd-parts-bin", "Reference · ESD parts bin", esd_parts_bin),
    ReferenceModel("instrument-transit-case", "Reference · Instrument transit case", instrument_transit_case),
    ReferenceModel(
        "ventilated-equipment-locker", "Reference · Ventilated equipment locker", ventilated_equipment_locker
    ),
    ReferenceModel(
        "esd-corner-bench", "Reference · ESD L-shaped workstation", esd_corner_bench, surface=round(0.904 / 1.658, 3)
    ),
    ReferenceModel(
        "mobile-lab-cart", "Reference · Mobile instrument cart", mobile_lab_cart, surface=round(0.878 / 0.98, 3)
    ),
    ReferenceModel("fume-hood", "Reference · Lab fume hood", fume_hood, surface=round(0.922 / 2.15, 3)),
    ReferenceModel("safety-cabinet", "Reference · Flammable safety cabinet", safety_cabinet),
    ReferenceModel("lab-chair", "Reference · ESD ergonomic lab stool", lab_chair),
    ReferenceModel("component-drawer-cabinet", "Reference · ESD component drawer cabinet", component_drawer_cabinet),
    ReferenceModel(
        "cable-tray-overhead",
        "Reference · Overhead cable & power gantry",
        cable_tray_overhead,
        surface=round(0.90 / 2.20, 3),
    ),
    # Batch 3: embedded lab devices, stations and embedded racks (original designs).
    *(ReferenceModel(key, f"Reference · {name}", build) for key, name, build in EMBEDDED_BATCH_3),
    *(ReferenceModel(key, f"Reference · {name}", build) for key, name, build in RACK_ACCESSORIES_BATCH_4),
    *(ReferenceModel(key, f"Reference · {name}", build) for key, name, build in DESK_PERIPHERALS),
    ReferenceModel(
        "hil-operator-workstation",
        "Reference · HIL operator workstation",
        hil_operator_workstation,
        surface=round(_HIL_DESK_SURFACE / _HIL_DESK_HEIGHT, 3),
    ),
    *(ReferenceModel(key, f"Reference · {name}", build) for key, name, build in STORAGE_BATCH_4),
)


def build_reference_asset(model: ReferenceModel, detail: str = "room") -> tuple[bytes, dict[str, Any]]:
    """Build deterministic GLB bytes together with the normalized storage_spec (or ``{}``).

    ``detail="room"`` is the light file the room scene loads; ``"detail"`` is the close-up file.
    """
    with detail_level(detail):
        builder = model.build()
    content = builder.glb(model.key)
    spec = validate_storage_spec(builder.storage_spec) if builder.storage_spec else {}
    return content, spec


def build_glb(model: ReferenceModel) -> bytes:
    return build_reference_asset(model)[0]
