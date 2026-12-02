# Shared 3D model library

T2 additive API and migration. The dashboard only displays: which model a resource shows is stored on the
resource itself and edited from the resource's own screens.

## Model

- **Asset** (`VisualModelAsset`): one GLB file in the library, uploaded once. It stores the file, its
  `sha256` (unique), size, name, source URL and license, plus its placement: `rotation` (turns the export
  to face forward) and `surface` (work-surface height as a fraction of model height).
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

`reference_models.py` (with embedded Pillow PNG decals in `textures.py`) builds 63 original GLB models
in code (no third-party content, no binary files in the repository):
- **Core lab & IT**: server rack 42U, lab workbench, storage cabinet, storage shelving, 6.5-digit benchtop
  multimeter (`benchtop-instrument`), desktop computer, monitor.
- **Automotive & embedded hardware**: Vector VN1630A CAN/LIN interface, Vector VN5620 Ethernet/CAN
  interface, Vector VT System HIL chassis, Lauterbach TRACE32 PowerDebug, SEGGER J-Link PRO debugger,
  Raspberry Pi SBC, STM32 Nucleo-144 dev board, Automotive ADAS ECU DUT, Rigol DP831 DC power supply,
  Toellner TOE 8952 DC power supply, ITECH IT8512A+ DC electronic load, Keysight 33522B waveform generator,
  Fluke 87V digital multimeter, trinocular PCB stereo microscope, empty 4-bench embedded test rack.
- **Embedded systems & test**: programmable DC power supply (Keysight E36312A style), mixed-signal
  oscilloscope, Saleae Logic Pro 16 debugger/logic analyzer, automotive SoC dev board & DUT rig, managed
  network switch 1U, dSPACE SCALEXIO-style HIL test cabinet, Weller WT2M soldering & rework station,
  ESPEC/Weiss environmental test chamber, APC Smart-UPS 3U, R&S/Keysight RF spectrum & signal analyzer.
- **Embedded bench accessories**: USB CAN FD interface, BLE development kit, current profiler,
  industrial seven-port USB hub, PCB assembly holder, active differential probe.
- **Lab furniture**: ESD L-shaped workstation, mobile instrument cart, lab fume hood, flammable safety
  cabinet, ESD ergonomic lab stool, ESD component drawer cabinet, overhead cable & power gantry,
  12U open-frame rack, two-tier instrument bench, ESD assembly table, sit–stand engineering desk,
  vibration isolation table, ESD parts bin, instrument transit case, ventilated equipment locker.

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
| `vector-vn1640a` | Four individual D-sub bus ports and USB host port | [Vector VN1600 family](https://www.vector.com/en/product/vn1600/) |
| `vector-vn7640` | Four bus ports, rear I/O, host Ethernet and paired power/sync connectors | [Vector VN7640](https://www.vector.com/en/product/vn7640/) |
| `vector-vn4610` | Three antenna jacks, two CAN ports and rear host connections | [Vector VN4610](https://www.vector.com/en/product/vn4610/) |
| `vector-vn8914` | Plug-in module, measurement buttons, host ports and cooling fins | [Vector VN8900 family](https://www.vector.com/en/product/vn8900/) |
| `source-measure-unit` | Touch display, four binding posts and front USB port | [Keithley 2450 datasheet](https://download.tek.com/datasheet/2450-Datasheet_1KW-60904-0.pdf) |
| `rf-shielded-test-box` | Closed drawer, handle, latch and rear feedthrough panel | [Rohde & Schwarz shielded test box](https://www.rohde-schwarz.com/us/products/test-and-measurement/antenna-test-systems-and-ota-chambers/rs-ts7124-rf-shielded-box_63493-204033.html) |
| `handheld-thermal-camera` | Lens housing, trigger, hand grip and thermal display | [FLIR E8 Pro](https://www.flir.com/products/e8-pro) |
| `perforated-cleanroom-table` | Perforated stainless deck, open front and levelling feet | [Metro cleanroom work tables](https://metro.com/shop/work-tables/) |
| `mobile-tool-drawer-cabinet` | Six drawers, casters, push handle and recessed utility top | [LISTA mobile drawer cabinets](https://www.lista.com/en/products/drawer-cabinets/stationary-and-mobile/) |
| `electronics-dry-cabinet` | See-through doors, interior shelves and humidity display | [Totech electronics dry cabinet](https://www.totechglobal.com/products/Stainless-steel-dry-cabinet-SUS-702-02_163692.html) |

The bytes are deterministic, so the sha256 identifies them.

`python manage.py seed_reference_models` adds them to the library and sets them as the default of station
types, equipment categories, and equipment product models that have no model yet, matched by name words
(with specific hardware models matched before general fallbacks). It never replaces a model someone chose
and is safe to rerun. `--library-only` skips the defaults. Anyone can replace a default from
Spaces → 3D models.

The dashboard draws mounted rack units over any rack model, and bench contents on any work-table model.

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
