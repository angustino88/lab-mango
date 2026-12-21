# Shared 3D model library

T2 additive API and migration. The dashboard only displays: which model a resource shows is stored on the
resource itself and edited from the resource's own screens.

## Model

- **Asset** (`VisualModelAsset`): one GLB file in the library, uploaded once. It stores the file, its
  `sha256` (unique), optional `reference_key` (unique when non-empty, for in-place upgrades of built-in
  reference models), size, name, source URL and license, plus its placement (`rotation`, `surface`) and
  optional `storage_spec` (v1 schema describing interactive compartments and slide/hinge actuators for 3D
  cabinets, shelves, and test racks; validated on upload from GLB `asset.extras.labmango_storage` or when built in code).
- **`visual_model` column** (nullable, `PROTECT`) on six resource tables. Catalog rows hold defaults:
  `StationType`, `EquipmentCategory`, `EquipmentProductModel`. Items hold their own choice: `Station`,
  `Bench`, `Equipment`.

This feature owns the `visual_model` column: every read and write of it goes through
`visual_models.public` (`targets.py` lists the tables). The owning features' write paths are unchanged.

Resolution (server side, `targets.py`):

| Resource | Shows |
|---|---|
| Equipment | its own model, else its product model's, else its category's |
| Station | its own model, else its station type's |
| Bench | its own model (the dashboard falls back to the station's model) |
| Catalog rows | their own model |

Many resources reference one asset, so a model is stored and downloaded once. An asset still in use
cannot be deleted (`409`).

## API

| Endpoint | Behaviour |
|---|---|
| `GET /visual-model-assets` | Page-number list with `usage_count` across all six tables |
| `POST /visual-model-assets` (multipart) | `201` new asset; `200` with the existing asset when the bytes are already in the library |
| `PUT /visual-model-assets/{id}` (JSON) | Replace name, attribution and placement. `If-Match` required |
| `DELETE /visual-model-assets/{id}` | `If-Match` required; `409` while used; file deleted after commit |
| `GET /{resource}/{id}/visual-model` | Stored model, shown model and where it comes from (`origin`) |
| `PUT /{resource}/{id}/visual-model` (JSON) | `{"visual_model_id": id or null}`. Last write wins (row lock) |
| `GET /visual-model-selections/{resource}` | Page-number list of one kind with stored and shown models (catalog defaults screen) |

`{resource}` is `station-types`, `equipment-categories`, `equipment-product-models`, `stations`, `benches`
or `equipment`. The room/station/bench mapping rows carry `visual_model_id`, the resolved model, so the
dashboard needs no resolution logic.

Missing asset preconditions return `428`, stale versions `412`. A `PUT` whose result equals the stored
state does not bump the asset version (WRT-5). Mutations require `lab_operations.manage` in HTTP and in
the application commands; reads use the same policy as the room mapping endpoint.

## Write safety

- Upload: the unique `sha256` constraint is the race guard. The loser of a concurrent identical upload
  deletes its stored file and returns the winner. Storage I/O stays outside database locks.
- Asset update/delete: `select_for_update` plus the version check.
- Selecting a model: locks the resource row and the asset row, so an asset cannot be deleted while it is
  being selected; the `PROTECT` foreign key is the database guard. Concurrent selections on one resource:
  the last write wins (documented, WRT-12). The row is saved with `update_fields` and the acting user.

## Uploads

GLB v2 only, at most 15 MiB (rejected while streaming), with embedded buffers and textures. Compressed
geometry (Draco, Meshopt, mesh quantization) and KTX2/Basis or WebP textures are accepted: the dashboard
bundles their decoders, so the browser never downloads decoder code from a CDN. Other required extensions
are rejected. CAD conversion happens before upload. No third-party assets are bundled.

## Reference models

The [preset mapping and future schema requests](../../../../../docs/reference-models-pr85-mapping.md)
list the 55 DCIM additions. Empty shells face +Z and stand at a realistic height: the U span plus a 90 mm
plinth and roof (42U: 2047 mm, 45U: 2180 mm, 48U: 2313 mm). Each records its rail span in
`asset.extras.labmango_rack` as `{"schema_version": 1, "units", "u_bottom_m", "u_top_m"}` (metres from
the floor), so the dashboard draws mounted units on the rails. A rack GLB without that entry, such as the
original `server-rack`, keeps the dashboard's fallback of 7%–93% of the model height.
The glazed front and rear doors hinge about Y, with split rear leaves on 800 mm frames.
Standalone rack devices have 482.6 mm flanges at z = 0. The body extends toward −Z and its height
is U × 44.45 mm minus 0.8 mm. Placement data determines the occupied units and face.

Each DCIM asset carries at least one procedural PNG with a 2048 px long edge. Smaller decals
cover individual displays, legends and hardware. The largest texture stays within 2048 px and
the complete GLB stays below 512 KiB. Inspect the [rendered catalog](dcim-catalog.webp) or
[compare six models before and after the detail pass](dcim-comparison.webp). The comparison
uses the same camera and lighting in both columns. Screen readings are decorative.

The [quality pass brief](reference-model-quality-pass.md) sets the bar for improving these models and lists the
next 38 to build, with an inspection kit and the baseline findings.

Run `python manage.py seed_reference_models --library-only` to refresh the built-ins without
assigning catalog defaults. The seed command uses the existing reference keys and updates
changed assets in place.

The `reference_models` package (with embedded Pillow PNG decals in `textures.py`) builds 215 original GLB
models in code (no third-party content, no binary GLB files in the repository). It is split by model family:
`builder.py` holds `Builder`, the materials and the detail-level switch; `parts.py` holds small parts several
families draw; each family has its own module (for example `desk_peripherals.py`, `storage_batch_4.py`); and
`registry.py` holds `REFERENCE_MODELS` and `build_reference_asset`. The package's `__init__.py` re-exports every
name, so imports from `reference_models` are unchanged. A new model goes in its family's module and is listed in
`registry.py`; a helper two families need goes in `parts.py`, so family modules never import each other in a cycle.
The library:
- **Core lab & IT**: server rack 42U, lab workbench, storage cabinet, storage shelving, 6.5-digit benchtop
  multimeter (`benchtop-instrument`), desktop computer, monitor, 1U rackmount KVM console, fanless
  industrial edge PC & DIN gateway.
- **Automotive & embedded hardware**: Vector VN1630A CAN/LIN interface, Vector VN1640A CAN FD/LIN
  interface, Vector VN5610A Ethernet/CAN interface, Vector VN5620 Ethernet/CAN interface, Vector VN5650
  multi-channel Ethernet interface, Vector VN4610 V2X interface, Vector VN7640 multi-bus interface,
  Vector VN8914 real-time interface, Vector VT System HIL chassis, Lauterbach TRACE32 PowerDebug,
  SEGGER J-Link PRO debugger, Raspberry Pi SBC, STM32 Nucleo-144 dev board, Automotive ADAS ECU DUT,
  Automotive ECU breakout box, Automotive LiDAR & radar sensor DUT, Rigol DP831 DC power supply,
  Toellner TOE 8952 DC power supply, ITECH IT8512A+ DC electronic load, Keysight 33522B waveform generator,
  Fluke 87V digital multimeter, trinocular PCB stereo microscope, empty mobile embedded test rack.
- **Embedded systems & test**: programmable DC power supply (Keysight E36312A style), programmable AC/DC
  power source 4U, mixed-signal oscilloscope, Saleae Logic Pro 16 debugger/logic analyzer, automotive SoC
  dev board & DUT rig, managed network switch 1U, dSPACE SCALEXIO-style HIL test cabinet, Weller WT2M
  soldering & rework station, hot-air SMD rework station & preheater, benchtop solder fume extractor,
  multi-channel BMS battery simulator 2U, ESPEC/Weiss environmental test chamber, APC Smart-UPS 3U,
  R&S/Keysight RF spectrum & signal analyzer, vector network analyzer (VNA), benchtop source-measure unit,
  RF shielded test box, handheld thermal camera.
- **Precision test, EMC compliance, thermal & prototyping**: precision LCR & impedance analyzer,
  multi-channel precision power analyzer, 3-slot modular data acquisition (DAQ) unit, IEC 61000-4-2 ESD
  immunity simulator & gun, AC/DC Hipot & insulation safety analyzer, RF & microwave vector signal generator,
  digital ultrasonic PCB cleaner, benchtop SMD reflow oven, precision resistance decade box, enclosed
  CoreXY engineering 3D printer.
- **Analytical, RF/GNSS, EV HV, vibration, PXIe HIL & prototyping**: precision analytical lab balance,
  3U broadband RF power amplifier, multi-constellation GNSS RF simulator, automotive multi-bus data logger,
  3U bidirectional HV DC power supply, electrodynamic vibration shaker, 4U 8-slot PXIe modular HIL chassis,
  benchtop CNC PCB prototyping mill, USB-C PD & USB4 protocol analyzer, industrial cable & lab label printer.
- **Embedded bench accessories**: USB CAN FD interface, BLE development kit, current profiler,
  industrial seven-port USB hub, PCB assembly holder, active differential probe.
- **Lab furniture**: ESD L-shaped workstation, mobile instrument cart, lab fume hood, flammable safety
  cabinet, ESD ergonomic lab stool, ESD component drawer cabinet, overhead cable & power gantry,
  12U open-frame rack, two-tier instrument bench, ESD assembly table, sit–stand engineering desk,
  vibration isolation table, ESD parts bin, instrument transit case, ventilated equipment locker,
  perforated cleanroom table, mobile tool drawer cabinet, electronics dry cabinet.

### Embedded bench accessory references

The accessory geometry is original and unbranded. The models use representative dimensions in metres.
Use the equipment record's measured dimensions for placement when available.

| Model key | Features used for visual identification | Reference |
|---|---|---|
| `usb-can-fd-interface` | Compact enclosure with a D-sub bus port, USB and activity LEDs | [PEAK-System PCAN-USB FD](https://www.peak-system.com/products/hardware/external-pc-interfaces/pcan-usb-fd/) |
| `ble-development-kit` | Motherboard, radio daughterboard, expansion headers and USB | [Renesas BLE development kit](https://www.renesas.com/en/design-resources/boards-kits/da14531-00fxdevkt-p) |
| `current-profiler` | Small board with DUT and logic headers and separate USB ports | [Nordic PPK2 connectors](https://docs.nordicsemi.com/r/bundle/ug_ppk2/page/ug/ppk/ppk_user_guide_connectors.html) |
| `industrial-usb-hub` | Seven ports, metal enclosure, flanges and DC terminal block | [StarTech industrial USB hub datasheet](https://media.startech.com/cms/pdfs/hb30a7ame_datasheet.pdf) |
| `pcb-assembly-holder` | Sliding jaws and pivot knobs supporting a board | [Adjustable PCB holder](https://www.adafruit.com/product/3791) |
| `differential-probe` | Compact probe head with paired inputs and output strain relief | [Tektronix TDP0500 and TDP1000 datasheet](https://www.tek.com/en/datasheet/1-ghz-and-500-mhz-high-voltage-differential-probes) |

### Lab furniture references

The dimensions are representative. Assign the model in **Spaces → 3D models** and use the real
station dimensions for a measured room plan.

| Model key | Features used for visual identification | Reference |
|---|---|---|
| `open-frame-rack-12u` | Four exposed posts and marked mounting rails | [StarTech 12U open-frame rack](https://media.startech.com/cms/pdfs/4postrack12u_datasheet.pdf) |
| `two-tier-instrument-bench` | Rear uprights, two instrument shelves and a power rail | [Treston ESD instrument shelf](https://www.treston.com/accessories/shelves/shelf-alh-esd-1500x310) |
| `esd-assembly-table` | Open four-leg frame and clear ESD worktop | [Treston TP workbench](https://www.treston.com/workbenches/tp-workbench) |
| `sit-stand-engineering-desk` | Telescoping columns and height control, shown at standing height | [LINAK lifting column](https://www.linak.com/products/lifting-columns/dl21) and [desk control](https://www.linak.com/products/controls/dpa) |
| `vibration-isolation-table` | Thick precision deck supported by four isolators | [Thorlabs vibration isolation workstations](https://www.thorlabs.com/images/Brochures/Thorlabs_Workstations_Brochure.pdf) |
| `esd-parts-bin` | Open pick front, stacking rim and label pocket | [Akro-Mils ESD bin](https://akro-mils.com/product/esd-bin-30230/) |
| `instrument-transit-case` | Reinforced shell, carrying handle and paired latches | [Pelican 1510 case](https://www.pelican.com/us/en/product/cases/1510) |
| `ventilated-equipment-locker` | Six doors with vent slots and individual latches | [Strong Hold ventilated locker](https://shop.strong-hold.com/products/66-18-1tsl) |

For the two-tier instrument bench, the GLB has a 1600 × 750 mm worktop at 900 mm. Each rear shelf deck
sits 2 mm below its configured placement height (1200 or 1500 mm), with a 2 mm inset around the
placement area. These offsets keep the model and the placement surface from sharing faces.
A bench configured with those worktop dimensions and two shelves exposes both levels in Bench Inspect.
For 12U placements, configure the station's rack capacity as 12U.

### Additional Vector, measurement, and furniture models

These are original visual references. The enclosures use representative dimensions and omit cables.
Use measured station or equipment dimensions for layout. The VN8914 shows a representative plug-in
configuration. The thermal image illustrates the display using synthetic data.

| Model key | Visual features | Reference |
|---|---|---|
| `vector-vn1640a` | Four single-channel D-sub bus ports, Vector faceplate, crimson collars, rear USB & Sync | [Vector VN1600 family](https://www.vector.com/en/product/vn1600/) |
| `vector-vn5610a` | Dual RJ45 + 100BASE-T1 D-sub on front, USB + CAN 1/2 D-sub + Binder Sync/Pwr on rear | [Vector VN5000 family](https://www.vector.com/en/product/vn5000/) |
| `vector-vn5650` | Flagship 12-channel Automotive Ethernet + dual CAN FD, SFP+/10G host, Vector faceplate | [Vector VN5650](https://www.vector.com/en/product/vn5650-vn5240/) |
| `vector-vn7640` | Four bus ports, rear DAIO/USB/Ethernet host and paired power/sync connectors | [Vector VN7640](https://www.vector.com/en/product/vn7640/) |
| `vector-vn4610` | Three gold SMA antenna jacks, dual CAN ports and rear host connections | [Vector VN4610](https://www.vector.com/en/product/vn4610/) |
| `vector-vn8914` | Brushed VN8970 plug-in blade, operator keypad, rear host ports and extruded cooling fins | [Vector VN8900 family](https://www.vector.com/en/product/vn8900/) |
| `source-measure-unit` | Live I-V touchscreen display, 4-wire force/sense + guard jacks and front USB port | [Keithley 2450 datasheet](https://download.tek.com/datasheet/2450-Datasheet_1KW-60904-0.pdf) |
| `rf-shielded-test-box` | Closed drawer, handle, cam lock, EMI top vent and silkscreened rear feedthrough bulkhead | [Rohde & Schwarz shielded test box](https://www.rohde-schwarz.com/us/products/test-and-measurement/antenna-test-systems-and-ota-chambers/rs-ts7124-rf-shielded-box_63493-204033.html) |
| `handheld-thermal-camera` | Germanium lens housing, trigger, hand grip and high-DPI ironbow thermal display | [FLIR E8 Pro](https://www.flir.com/products/e8-pro) |
| `can-bus-breakout-box` | 32-channel 4mm color-coded banana jack matrix, ECU bulkhead & DB25 harness ports | Original automotive breakout reference |
| `programmable-ac-source` | 4U chassis with OLED voltage/frequency telemetry, front AC test outlet and L/N/PE posts | Original programmable AC source reference |
| `vector-network-analyzer` | Dual-pane Smith Chart & S11/S21 display, precision Port 1 & Port 2 RF test ports | Original 2-port VNA reference |
| `hot-air-rework-station` | Digital temperature/airflow console, magnetic hot-air wand cradle & ceramic IR preheater | Original SMD rework reference |
| `battery-cell-simulator` | 2U 12-channel EV/BMS cell-stack OLED display and six twin-channel Phoenix cell-tap blocks | Original EV BMS simulator reference |
| `esd-fume-extractor` | ESD HEPA filtration tower, digital airflow panel and articulated extraction arm with hood | Original solder fume extractor reference |
| `rack-kvm-console` | 1U rackmount sliding drawer with open 17-inch terminal LCD, compact keyboard and trackpad | Original 1U rack KVM reference |
| `industrial-edge-gateway` | Finned fanless anodized chassis, 4× PoE LAN, CAN/COM DB9, DC terminal block & dual 5G whips | Original industrial edge PC reference |
| `automotive-radar-lidar-sensor` | Boresight bench mount carrying a 128-ch cylindrical LiDAR dome & 77 GHz mmWave radar DUT | Original ADAS sensor DUT reference |
| `lcr-impedance-meter` | Full front silkscreen fascia, 4-terminal Kelvin BNC bulkhead, Cp/D/\|Z\| TFT, knurled halo encoder, tubular handles & rear ISO 17025 plate | [Keysight E4980A](https://www.keysight.com/us/en/product/E4980A/precision-lcr-meter-20-hz-2-mhz.html) / [Hioki IM3536](https://www.hioki.com/global/products/lcr-meters/1mhz-10mhz/id_6561) |
| `power-quality-analyzer` | 4U chassis, 3-phase harmonics TFT, Element 1–4 keys, tubular handles, 4 rear power input elements & smoked 30A polycarbonate guard | [Yokogawa WT1800E](https://tmi.yokogawa.com/solutions/products/power-analyzers/wt1800e-precision-power-analyzer/) / [WT5000](https://tmi.yokogawa.com/solutions/products/power-analyzers/wt5000/) |
| `data-acquisition-mainframe` | Half-rack 2U chassis, live scan TFT, front USB logging stick & 3 silkscreened rear Phoenix/DB37 mux bays with knurled thumbscrews | [Keysight DAQ970A](https://www.keysight.com/us/en/product/DAQ970A/data-acquisition-system.html) |
| `esd-simulator-gun` | Yellow/charcoal HV base station, swept coiled HV umbilical cable, ergonomic ESD discharge pistol, contact/ball tips & rear compliance plate | [Teseq NSG 438](https://www.teseq.com/products/NSG-438.php) / [EM TEST dito](https://www.ametek-cts.com/products/esd-simulators/dito) |
| `hipot-safety-tester` | 3U compliance chassis, red HV strobe bar, knurled 5 kV output bay, green TEST, mushroom STOP & interlock key with red lanyard | [Chroma 19032](https://www.chromaate.com/en/product/electrical_safety_analyzer_19032) / [Hioki ST5520](https://www.hioki.com/global/products/safety/insulation-testers/id_5945) |
| `rf-signal-generator` | Full front silkscreen fascia, QAM constellation touchscreen, knurled 50 Ω N-type RF out, I/Q BNCs, halo dial & tubular handles | [Rohde & Schwarz SMBV100B](https://www.rohde-schwarz.com/product/smbv100b) / [Keysight MXG N5182B](https://www.keysight.com/us/en/product/N5182B/mxg-x-series-rf-vector-signal-generator-9-khz-to-6-ghz.html) |
| `benchtop-ultrasonic-cleaner` | Brushed 304 stainless bath, translucent aqueous bath, wire PCB basket with curved bails, smoked lid, tubular handle & ball drain valve | [Elma Elmasonic P](https://www.elma-ultrasonic.com/en/products/ultrasonic-cleaning-devices/elmasonic-p) / [Branson CPX](https://www.emerson.com/en-us/automation/branson) |
| `pcb-reflow-oven` | Slide-out stainless drawer with smoked quartz window, 3 glowing IR quartz tubes & reflector over SMD PCB, curved bar, louvers & exhaust collar | [LPKF ProtoFlow S](https://www.lpkf.com/en/industries-technologies/research-in-house-pcb-prototyping/products/lpkf-protoflow-s) / [Essemtec RO300FC](https://www.essemtec.com/) |
| `precision-decade-box` | 7-decade knurled thumbwheel bank with numeric `0010000` readout windows, tactile rocker tabs, live R/PT100 OLED & knurled Kelvin posts | [Time Electronics 1040](https://www.timeelectronics.com/products/resistance-decade-box-1040) / [IET PRS-200](https://www.ietlabs.com/prs-200.html) |
| `engineering-3d-printer` | Anodized CoreXY enclosure, smoked-glass door & lid, gridded PEI bed with ECU part, curved PTFE Bowden tube, micro-LiDAR & rear spool | [Bambu Lab X1E](https://bambulab.com/en/x1e) / [Prusa CORE One](https://www.prusa3d.com/product/prusa-core-one/) |
| `precision-analytical-balance` | Transparent 3-sided glass draft shield, slotted anti-draft pan, OIML weight & reagent beaker, ionizer bar & curved touchscreen neck | [Mettler Toledo XPR](https://www.mt.com/us/en/home/products/Laboratory_Weighing_Solutions/analytical-balances.html) / [Sartorius Cubis II](https://www.sartorius.com/en/products/weighing/laboratory-balances/cubis-ii) |
| `rf-power-amplifier` | 3U chassis with 19" EIA rack ears, tubular handles, front silkscreen fascia, FWD/REV/VSWR TFT, knurled N-type RF IN/OUT & twin fans | [Amplifier Research 250W1000C](https://www.arworld.us/) / [Rohde & Schwarz BBA150](https://www.rohde-schwarz.com/product/bba150) |
| `gnss-rf-simulator` | 3U chassis with polar skyplot TFT, 4-constellation LEDs, knurled N-type RF out, 1 PPS / 10 MHz BNCs, tubular handles & 4 rear SMAs | [Spirent GSS7000](https://www.spirent.com/products/gnss-simulator-gss7000) |
| `protocol-can-logger` | Finned rugged anodized enclosure, mounting flanges, front silkscreen, dual DB9 CAN FD, RJ45, dual stubby GNSS/LTE whips & rear CFast bay | [Vector GL2400](https://www.vector.com/en/product/gl2000/) / [Intrepid neoVI ION](https://www.intrepidcs.com/products/data-loggers/neovi-ion/) |
| `high-voltage-dc-supply` | 3U EV traction-bus supply with 19" EIA rack ears, tubular handles, 800V/30kW regen TFT, dual halo encoders & smoked HV busbar flip guard | [EA-PSB 10000](https://elektroautomatik.com/) / [Keysight RP7900](https://www.keysight.com/us/en/product/dc-power-supplies/regenerative-power-systems.html) |
| `benchtop-vibrating-shaker` | Cast trunnion base with knurled tilt handwheels, finned shaker drum, dust bellows, gold accelerometer with coax pigtail & curved blower duct | [TIRA TV 51110](https://www.tira-gmbh.de/) / [Labworks ET-139](https://www.labworks-inc.com/) |
| `pxie-modular-chassis` | 4U 8-slot hybrid PXIe chassis with EIA rack ears, tubular handles & full 8-blade vertical silkscreen (Xeon, digitizers, RF, CAN, DIO, FIU) | [NI PXIe-1085](https://www.ni.com/en/shop/model/pxie-1085.html) / [Pickering 40-923](https://www.pickeringtest.com/) |
| `pcb-milling-router` | Enclosed CNC PCB mill with smoked safety hood, 10-position ATC tool magazine, fiducial camera, curved dust hose & 60k RPM spindle | [LPKF ProtoMat S104](https://www.lpkf.com/en/industries-technologies/research-in-house-pcb-prototyping/products/lpkf-protomat-s104) |
| `usb-pd-protocol-analyzer` | Teal-bumpered capture analyzer with live 240W EPR OLED, front port silkscreen, LED domes, dual USB-C, trigger SMAs & side vents | [Teledyne LeCroy Voyager M310e](https://www.teledynelecroy.com/) / [Total Phase Beagle USB 5000](https://www.totalphase.com/) |
| `lab-label-printer` | Two-tone industrial printer with smoked media cover, yellow heat-shrink roll, platen roller, emerging QR wire tag & 4 console buttons | [Brady BBP37](https://www.bradyid.com/) / [Brother PT-P950NW](https://www.brother-usa.com/) |
| `perforated-cleanroom-table` | Perforated stainless deck, open front and levelling feet | [Metro cleanroom work tables](https://metro.com/shop/work-tables/) |
| `mobile-tool-drawer-cabinet` | Six drawers, casters, push handle and recessed utility top | [LISTA mobile drawer cabinets](https://www.lista.com/en/products/drawer-cabinets/stationary-and-mobile/) |
| `electronics-dry-cabinet` | See-through doors, interior shelves, desiccant unit and glowing digital RH% controller | [Totech electronics dry cabinet](https://www.totechglobal.com/products/Stainless-steel-dry-cabinet-SUS-702-02_163692.html) |

### Embedded lab batch 3 (original designs)

Twenty-two models for an embedded and HIL lab, plus five 19-inch rack devices. They are original designs:
no vendor names, logos or product shapes. Ports sit where `textures.lab_panel` prints their labels
(`textures.legend_x`), and each model carries at least one texture with a 1024 px or longer edge and at least
1,000 triangles (`test_batch_3_models_are_detailed_and_textured`).

| Group | Model keys |
|---|---|
| Bench devices | `bench-digital-multimeter`, `usb-oscilloscope-module`, `multi-channel-can-interface`, `automotive-ethernet-converter`, `din-relay-module`, `switched-bench-power-strip`, `usb-serial-console-hub`, `vehicle-battery-emulator`, `wireless-test-router`, `din-remote-io-module`, `sbc-cluster-tray`, `thermocouple-data-logger`, `inspection-camera-arm` |
| Stations | `hil-operator-workstation`, `ecu-harness-test-board`, `battery-test-cabinet` (hinged doors, three shelves), `pegboard-tool-wall`, `cable-harness-rack`, `device-charging-locker`, `din-rail-test-panel` |
| Embedded racks | `tabletop-rack-6u`, `open-frame-rack-12u`, `mobile-hil-rack-cart-16u` |
| Rack devices | `hil-io-chassis` (3U), `programmable-power-shelf` (2U), `can-gateway` (1U), `serial-console-server` (1U), `relay-switch-matrix` (2U) |

The three embedded racks record `asset.extras.labmango_rack`, and their rails span exactly U × 44.45 mm,
so mounted units line up with the printed unit scale. A rack-kind station type with up to 6, 12 or 16 units
gets the smallest of these frames that holds its units; larger racks get a sized shell.

The bytes are deterministic, so the sha256 identifies them.

`python manage.py seed_reference_models` adds them to the library and sets them as the default of station
types, equipment categories, and equipment product models that have no model yet, matched by name words
(with specific hardware models matched before general fallbacks). It never replaces a model someone chose
and is safe to rerun. `--library-only` skips the defaults. Anyone can replace a default from
Spaces → 3D models.

The dashboard draws mounted rack units over any rack model, and bench contents on any work-table model.

### Batch 4 catalogue

The [quality pass record](quality-pass.md) records the updated models, comparisons and checks.

**Desk peripherals and power**

`full-size-keyboard`, `compact-keyboard`, `optical-mouse`, `usb-c-power-adapter`, `desktop-power-brick`, `wall-plug-dc-adapter`, `usb-c-dock`, `multiport-gan-charger`, `monitor-webcam`, `barcode-scanner-stand`, `desktop-rfid-reader`, `desktop-kvm-switch`, `portable-monitor`, `dual-monitor-arm`, `desktop-ups-tower`, `cable-extension-reel`, `din-rail-power-supply`.

**Storage, security, and lab safety**

`smart-key-cabinet-20`, `smart-key-cabinet-50`, `mechanical-key-cabinet-48`, `smart-asset-locker-12`, `laptop-charging-cart-16`, `esd-stackable-tote`, `esd-component-organizer`, `smd-reel-tower`, `rolling-hard-case`, `lithium-battery-safe-cabinet`, `esd-louvre-bin-wall`, `esd-garment-locker`, `co2-fire-extinguisher`.

**Rack frames and accessories**

`wall-mount-rack-9u`, `two-post-relay-rack-45u`, `rack-cantilever-shelf-1u`, `rack-lockable-drawer-3u`, `rack-keyboard-drawer-1u`, `rack-vertical-pdu-0u`, `rack-cable-manager-1u`, `rack-fan-tray-1u`.

The seed assigns models to previously unconfigured equipment categories, product models, and applicable station types.
Category names also supply typical placement dimensions when an equipment record and its product model lack dimensions.
Rack accessories use the same 19-inch mounting geometry. The two new frames publish their own U spans.

## Two detail levels (room and close-up)

Every reference model is built at two levels from the same model function:

- `room`: the light file the room scene loads for many stations. It is the default, and it is byte for
  byte the file earlier releases built, so the legacy `server-rack` hash and every existing sha256 stay
  the same.
- `detail`: the close-up file for the rack, bench and storage inspectors. Round parts get enough
  segments that a facet sits at most 0.05 mm inside the true circle, up to 64 segments
  (`adaptive_segments`). Every procedural decal is drawn again with its long edge at 2048 px
  (`textures.DETAIL_DECAL_LONG_EDGE`); a decal already 2048 px or larger stays as it is. Boxes and
  `storage_spec` are the same as in `room`.

How it is built: `detail_level("detail")` sets a context variable that every `Builder` reads when it is
created, so model functions need no change. `build_reference_asset(model, detail="detail")` wraps this.

Decals are level-aware the same way: `detail_level` also enters `textures.decal_level`. Each decal function
draws in its own pixel units through `_canvas`, `_draw` and `_font`. In `room` these are plain Pillow
calls, so room decals keep their bytes. In `detail` the canvas, coordinates, line widths, radii and font
sizes are multiplied by `2048 / long edge`, so legends are re-rendered sharp, not resampled. Both levels
are cached separately (`textures._decal`). The test that the close-up decals grow is part of
`test_detail_file_is_valid_deterministic_and_within_budget`.

Decal text is original: `tests/test_decal_text.py` scans every string `textures.py` can print (and the
strings the `reference_models` package passes to it) for vendor, brand and product names. The library *names* of
the older models (for example "Reference · Vector VN1630A") are existing data that the seed matches on,
and are left as they are.
The automotive interfaces retain their crimson collars and red legends. The green probe label
shows a clock trace. Connector and status colours retain their functional meanings.
Both levels of these models use exact float32 position bounds. Other room files retain their legacy rounding.

Library finishes: `MATERIALS` carries the section 7 palette of the quality-pass brief as named entries
(`powder_graphite`, `powder_light_grey`, `powder_white`, `plastic_matte_black`, `plastic_matte_grey`,
`led_blue`). New and reworked models use these instead of a new colour per model.

Storage choice: one `VisualModelAsset` row keeps both files. `file`, `sha256` and `size` stay the room
file, so every existing reader, unique hash and upload keeps working. `detail_file`, `detail_sha256` and
`detail_size` hold the optional close-up file. A second asset row per model was rejected: resources,
catalog defaults and the room mapping would need to choose between two rows.

- The API adds `detail_url` to the library asset, the room mapping `visual_models` and the station
  storage layout. It is an empty string when there is no close-up file; clients then use `url`.
- `seed_reference_models` stores the close-up file with `store_detail_file`. It saves nothing when the
  close-up equals the room file, and it is idempotent. A seed that changes either file raises `version`
  once. Deleting an asset deletes both files.
- Budgets, checked by `test_detail_file_is_valid_deterministic_and_within_budget`: the close-up is at most
  40,000 triangles and 2 MB, it has the same outline within 0.5 mm, the same `storage_spec` and the same
  rack zone. The room file keeps the existing 512 KB limit. Lower room budgets (3,000 triangles for a
  typical device) need the later phases to simplify today's room geometry.
- Visual review: `scripts/visual_models/export_reference_models.py` writes both files for each model, a
  `stats.csv` with bytes, triangles and the largest texture, and an `index.html` that shows the two
  levels side by side with the inspectors' tone mapping and lighting.

## Deployment

Browsers download GLB files from the media URL. When media is served from another origin (MinIO, or
Django's `/media/` in local development), that origin must allow the dashboard origin (CORS).

## API rules and evidence

| Rule | Result | Evidence |
|---|---|---|
| WRT-5, WRT-9 | pass | no-op asset update keeps version; missing/stale header tests |
| WRT-12 | pass | selection writes lock the row; last write wins is documented on the operation |
| UPL-1, UPL-3 | pass | multipart duplicate-field validation, GLB signature and embedded-resource validation |
| UPL-2 | pass | upload handler rejects chunks beyond 15 MiB; oversize API test |
| COL-1 | pass | bounded page-number lists; the frontend follows every page |
| PRF | pass | asset list with usage count and a selection page are one query each; mapping adds one query per collection |
