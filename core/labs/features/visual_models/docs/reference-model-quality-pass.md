# Reference model quality pass: inspect, improve and extend the built-in 3D library

A brief for Claude Code sessions that improve the built-in reference models (racks, containers and
the rest) and add new ones. Read it all before you start. Each work package below is sized for
one session. Two packages may run side by side when they touch different models (see
[Running packages in parallel](#running-packages-in-parallel)).

The inspection in this brief was made on `main` at `60f77e87`, using the kit in
[Appendix A](#appendix-a-inspection-kit). The baseline renders are in
[reference-model-inspection-baseline.webp](reference-model-inspection-baseline.webp).

The brief covers three kinds of work:

| Sections | Work | Packages |
|---|---|---|
| 1–6 | How the models look and move | WP0–WP7 |
| [7](#7-consistency-across-the-library) | Consistency across the whole library | in every package |
| [8](#8-dcim-data-and-integrations-design-first) | The data and links that make the 3D views a professional DCIM system | D1–D7, each a design note first |

Ready-to-paste prompts for each package, with the order to run them in, are in
[`docs/dcim/prompts/reference-model-quality-pass-prompts.md`](../../../../../docs/dcim/prompts/reference-model-quality-pass-prompts.md).

Read the earlier hand-off before you start:
- [`docs/dcim/HANDOFF.md`](../../../../../docs/dcim/HANDOFF.md): decisions that still hold;
- https://github.com/angustino88/lab-mango/issues/113: open hi-res phases;
- https://github.com/angustino88/lab-mango/issues/114: open DCIM API fields.

## 0. Before you start

### Base branch

Start from `main` in both repositories:
- **backend:** `angustino88/lab-mango`, models built in Python;
- **frontend:** `angustino88/beauty`, which draws the models in the dashboard.

Some work depends on features that were built on the branch `claude/magical-carson-w52n4n`:
- the lab-mango side merged as https://github.com/angustino88/lab-mango/pull/121;
- the beauty side is https://github.com/angustino88/beauty/pull/104.

Check that both are on `main`. In lab-mango, run:

```bash
grep -n "mount_model\|\"linked\"\|\"group\"" core/labs/features/visual_models/storage_spec.py
```

In beauty, run:

```bash
grep -n "HungDevice\|openLinked" -r src/features/interactive-dashboard
```

Matches from both mean the work has merged. If beauty#104 has not merged, the backend can still be
built and tested, but the app won't show linked or nested parts. In that case, **ask the user**
before you start any package marked *needs branch features*. Do not re-implement those features.
They are:

| Feature | Where | Used by |
|---|---|---|
| Nested parts: `Builder.part(name, pivot, rotation_deg=...)` inside another part, emitted as child glTF nodes; `rest_rotation_deg` as a quaternion | `reference_models.py` | anything that folds on something that slides: KVM screens, monitor arms, a case lid with a stay |
| Storage spec v2: `linked`, `group`, `exclusive: false` on actuators | `storage_spec.py`, beauty `utils/storageLayout.ts`, `ArticulatedModel.tsx` | parts that move together, or stay open beside others |
| `mount_model` on a compartment, sent as `mount_visual_model_id` on bench tiers | `storage_spec.py`, `equipment/surface_geometry.py`, beauty `BenchAssembly.tsx` | a carriage or arm that shows a real device model |
| Per-product and per-category device sizes (`size_reference`, `dimensions_source`) | `equipment/surface_geometry.py`, product model fields | new categories need a typical size |
| `vesa-monitor`: a stand-less monitor model | `reference_models.py` | monitor arms, carriages, wall mounts |

### Rules from the repository that apply to every package

- `AGENTS.md`:
  - Every changed hunk traces to the task. Don't refactor or reformat unrelated code.
  - Report each check as passed, failed or not run, with its command.
- **Original designs only.**
  - Library names carry no vendor or product names; `test_batch_3_adds_at_least_twenty_original_models` enforces this for batch 3. Apply the same rule to every new model.
  - "GYC20-style key cabinet" in this brief describes the *kind* of product. The model is named "Smart key cabinet, 20 keys".
  - Copy no logos, trade dress or exact faceplates. Use measured sizes and generic layouts.
- No binary GLB files in the repository. Models are built in code.
- `reference_models.py` and `storage_spec.py` contain a few `\r` characters that were already there, and some serializers are CRLF. Keep each file's line endings. Never run `ruff format` on a whole file: it rewraps unrelated lines. Format only the lines you changed.
- Don't regenerate `beauty/src/shared/api/generated/api.ts`. Edit it by hand to match the OpenAPI change.
- **Schema changes are T2.**
  - The database is blank, so a schema change goes into `core/labs/migrations/0001_initial.py`, not a new migration (decision in `docs/dcim/HANDOFF.md`).
  - Any schema change, API contract change, new `asset.extras` key or new storage-spec field needs a design note and the user's approval before merge (`AGENTS.md`, risk tiers).
  - Model-only work (WP0–WP6) needs none of these. Keep it that way: if a model seems to need a new field, stop and raise it as a D-package (section 8).

## 1. What a model must meet

Every reference model has two files:
- **room:** loaded by the room scene;
- **detail:** loaded by the close-up inspector.

Both come from one builder, `build_reference_asset(model, "room" | "detail")`, which switches
on `detail_level`.

### Hard limits (the tests enforce these)

| Rule | Test |
|---|---|
| Stands on y = 0. Centred on x. Freestanding models are centred on z. Faces +Z. Metres. | `test_reference_models_are_valid_deterministic_and_stand_on_the_floor` |
| Rack devices: 482.6 mm flange at z = 0; body toward −Z; height `U × 44.45 − 0.8` mm | same, and `RACK_DEVICES` |
| Room file < 512 KiB | same |
| Detail file ≤ 2 MiB and ≤ 40 000 triangles; room tris ≤ detail tris | `test_detail_file_is_valid_deterministic_and_within_budget` |
| The detail file has the **same outline as the room file within 0.5 mm**, and the same storage spec | same |
| Bytes are deterministic. Every room file's sha256 is pinned in `tests/room_level_sha256.json` | `test_room_files_keep_their_bytes` |
| The legacy `server-rack` room file never changes: its sha256 is hard-coded | `test_room_level_is_the_default_and_keeps_the_legacy_rack_file` |
| Rack models record `asset.extras.labmango_rack`; the rail material spans exactly that zone | `test_small_racks_record_a_rack_zone_that_matches_their_rails` |
| Every material declared is used | `used_materials == materials` |
| Close-up files pass the Khronos glTF validator with **no errors and no warnings** | not in pytest: export with `uv run python scripts/visual_models/export_reference_models.py --output-dir <dir> --only <keys>`, then `npm install --no-save gltf-validator@2` and `node scripts/visual_models/validate_gltf.mjs <dir>` |

Room files **fail** that validator today, because accessor bounds are rounded to 6 decimals.
Fixing it changes every room file's bytes, including the frozen legacy `server-rack`. Leave it
alone unless the user decides otherwise (D7).

### "High resolution": the bar for this pass

The tests are only a floor. A model counts as finished when it also meets all of these:

1. **True size.**
   - Overall size within ±2 mm of a published datasheet, or of the typical size for the class.
   - Write the source in the builder's docstring: "550 × 510 × 170 mm wall-mounted 20-key cabinet (typical of the class; datasheets …)".
   - Parts people know the size of must be right: U pitch 44.45 mm, 19-inch flange 482.6 mm, keycap pitch 19.05 mm, IEC C13 inlet 24 × 31 mm, VESA 75/100 hole squares, M6 cage nuts on 15.875 mm sub-pitch.
2. **Detail file triangles:**
   - large containers and racks: 8 000–40 000;
   - benchtop instruments: 4 000–20 000;
   - hand-sized items (mouse, adapter): 2 000–10 000.
   - Room file: as light as reads well at 3–6 m. Racks and cabinets ≤ 6 000. Small items ≥ 1 000 (the batch-3 floor) and ≤ 3 000.
3. **Textures.**
   - At least one procedural decal at **2048 px on its long edge** in the **close-up file**: labels, legends, screens, keycaps, vents.
   - The room file keeps its current decal sizes, normally 512–1024 px, so it stays under 512 KiB and its pinned bytes don't move without reason.
   - Today a decal is drawn at one size for both levels. Making decals level-aware is WP0's job; until it lands, raise a decal's resolution only in a model you are re-pinning anyway.
   - The largest texture stays at most 2048 px.
   - Plain materials get the tiling surface finish that `detail_level("detail")` adds; check it shows.
4. **Edges and fit.**
   - No sharp 90° box edges on visible parts: use `beveled_box`, `rounded_box`, `rounded_collar`.
   - No z-fighting: put decals at least 0.3 mm proud of their surface.
   - No gaps or interpenetration bigger than 0.5 mm.
5. **Close-up hardware** (detail file only), the things a person sees at 30 cm:
   - hinges with knuckles and pins;
   - lock cylinders and latches;
   - screws and rivets, cage-nut holes, vent perforations;
   - feet, levellers and casters with axles, **inside the room outline**. The close-up must not change the outline by more than 0.5 mm. On rack shells, casters and levellers would sit below the plinth and change the room file, so they wait for the user's decision (D7). Models that already stand on casters (carts, tool cabinets) get axle and brake detail within their current outline;
   - cable glands and brush strips, label holders, earthing studs.
6. **Mechanisms like the real product.**
   - Every door, drawer, lid, tray and fold that the real product has is a named part with an actuator in its storage spec.
   - The parts move about the real pivot: a door on its hinge line, a drawer on its slides, a screen folding flat into a 1U drawer.
   - Research the mechanism (datasheets, patents, product videos) before you build it, the way the rack LCD console drawer was researched for the embedded test rack:
     - https://patents.google.com/patent/US6142590
     - https://cdw.com/product/black-box-servview-kvt217a-kvm-console-17/2135927
7. **Storage that works.**
   - Every container has one compartment per usable space, with honest `width_mm`, `depth_mm` and `height_mm`.
   - `surface_origin_m` sits on the floor of the space.
   - `attach_to_node` is set when the space moves with a part.
   - Doors list the compartments they cover.
   - Room and detail specs are identical.
8. **Reads in the app.** The model looks right in the dashboard, not only in the kit:
   - the room view at its real scale;
   - the station or rack inspector;
   - the bench view for anything that goes on a bench (`e2e/` screenshot recipe, Appendix B).

## 2. How to inspect a model (the "professional inspection")

Do this for every model you touch, **before and after** your change. Put the before and after
contact sheets in your hand-off.

1. **Reference.**
   - Find two or more real products of the class and record their sizes, the mechanism and the hardware.
   - Note what makes the class recognisable. A key cabinet: a narrow, deep wall box, a key-slot grid with LEDs and a touchscreen. A 1U KVM: a closed 1U drawer whose screen folds flat.
2. **Build both levels** with the kit (Appendix A). Then read `window.report`: the bounds and triangle count for each view.
3. **Render a contact sheet:**
   - views `front`, `back`, `left`, `top` and `iso`, closed;
   - `iso` with `open=all`;
   - one `target=…&size=0.3` close-up of the hardware.
4. **Check:**
   - Proportions against the reference.
   - Scale: the bounds in metres against the datasheet.
   - Every moving part opens about the right pivot, travels the right distance, and doesn't pass through anything.
   - Compartments are where the parts open to.
   - Edges are bevelled; there's no z-fighting; legends are readable at 2048 px.
   - Room and detail outlines match.
5. **Check in the app** (Appendix B): the room, the inspector, and the bench for bench items.
6. **Write findings** as a table: *defect → fix → verified by*. Fix everything you can in the package. List anything you leave, with the reason.

## 3. Baseline findings on main (to fix in WP1–WP3)

Measured on `main@60f77e87` with the kit. "Tex" is the largest texture in the detail file. The
storage and rack models with the most to gain:

| Model | Room tris | Detail tris | Tex | Comp / act | Finding |
|---|---|---|---|---|---|
| `storage-cabinet` | 384 | **384** | 128 | 5 / 4 | No detail pass at all (detail = room). Flat doors with no hinges or lock. White on white with no edge definition. Shelves are plain slabs. |
| `storage-shelving` | 240 | **240** | 128 | 5 / 0 | Bare tubes with no uprights profile, keyhole slots, beams, shelf lips, feet or labels. |
| `esd-parts-bin` | 348 | 348 | 128 | 0 / 0 | No detail pass; no compartment; no label holder, stacking lugs or louvre hook. |
| `instrument-transit-case` | 1 536 | 2 216 | 128 | **0 / 0** | Lid can't open; no foam interior or compartment; latches are blocks. |
| `device-charging-locker` | 4 422 | 4 422 | 2048 | **0 / 0** | 16 glazed bay doors that can't open, and no bays as compartments. Detail = room. |
| `component-drawer-cabinet` | 1 184 | 1 248 | 128 | 7 / 7 | Drawers open, but they are empty boxes: no dividers, label holders, slides or central lock. |
| `safety-cabinet` | 848 | 1 936 | 512 | 4 / 2 | No sump lip, vents with flame arrestors, earthing lug, three-point latch or self-closing hinges. |
| `electronics-dry-cabinet` | 1 642 | 2 458 | 480 | 6 / 2 | Humidity display needs a 2048 decal; gasket and door hinges missing. |
| `ventilated-equipment-locker` | 3 372 | 4 812 | 128 | 6 / 6 | Texture 128 only; lock and hinge hardware missing; no number plates. |
| `mobile-tool-drawer-cabinet` | 2 268 | 3 660 | 128 | 7 / 6 | Drawer interiors empty; no caster brakes; no handle grip detail. |
| `battery-cabinet`, `power-distribution-cabinet` | 526 | 994 | 2048 | 1 / 1 | Very low detail: needs breakers or battery strings behind the door, plus vents and earthing. |
| `fume-hood` | 286 | 462 | 420 | 0 / 0 | Very low detail. The sash should be a vertical slide actuator. |
| `cable-tray-overhead` | 360 | 360 | 128 | 0 / 0 | No detail pass. |
| `server-rack` (legacy) | 1 000 | 2 216 | 128 | 0 / 0 | Room file is frozen by test. Improve only the detail file: add rails, cage nuts and door hardware, keeping the outline. |
| `server-/network-rack-*` (18 shells) | 1 152–1 576 | 15 800–19 032 | 2048 | 1 / 4–5 | Good base. Missing: 0U PDU channels, cable-management fingers, brush entries, earthing bar at close-up (no casters or levellers: see section 1, item 5). The doors' perforation should read as perforation at 30 cm. |
| `open-frame-rack-12u` | 3 744 | 5 248 | 504 | 0 / 0 | Add rack-zone hardware close-up (cage nuts, numbering decal at 2048). Feet within the current outline only. |
| `tabletop-rack-6u` | 1 182 | 1 758 | 2048 | 0 / 0 | Low detail; no U numbering; no handles. |
| `mobile-hil-rack-cart-16u` | 4 380 | 7 068 | 2048 | 0 / 0 | No compartments: the top work surface and lower shelf should be compartments. |
| `hil-test-rack` | 3 620 | 7 596 | 768 | 0 / 0 | No compartments or actuators: the pull-out keyboard/DUT shelf and doors should move. Texture under 2048. |
| `rack-kvm-console` | 1 234 | 1 378 | 640 | **0 / 0** | **Wrong mechanism and size.** Labelled 1U, but 330 mm tall with the screen fixed upright. It must close to 1U (43.65 mm) with the screen folded flat, then slide out and lift the screen (drawer slide + screen hinge that `requires` the drawer; *needs branch features* for the nested hinge). |
| `rack-ups-pdu` | 654 | 822 | 420 | 0 / 0 | Very low detail. |
| `network-switch` | ~1 000 | 1 886 | <1024 | 0 / 0 | Port legends and LEDs need a 2048 decal; add SFP cages. |
| `embedded-test-rack` | 5 860 | 13 364 | 960 | 7 / 7 | Reworked on the branch (carriages, fold-flat monitors). Raise the largest texture to 2048; nothing else. |

Other models with **fewer than 3 000 detail triangles**, for WP3. There are 66 in total; the
containers and racks are in the table above. The worst:
`monitor` (378), `fluke-multimeter` (982), `segger-jlink` (990), `logic-analyzer-debugger` (1 038),
`computer` (1 126), `pcb-assembly-holder` (1 146), `stm32-nucleo-board` (1 194),
`differential-probe` (1 274), `lab-workbench` (1 292), `usb-can-fd-interface` (1 342), `load-bank` and
`heat-exchanger` (1 372), `esd-assembly-table` (1 392), `esd-corner-bench` (1 476),
`raspberry-pi` (1 598), `automatic-transfer-switch` (1 680), `current-profiler` (1 774),
`lab-chair` (1 800), `automotive-ethernet-converter` (1 870), the laptops and desktops (1 900–2 042),
`two-tier-instrument-bench` (1 980), `hot-air-rework-station` (1 982), `plc-control-cabinet` (2 004),
`industrial-usb-hub` (2 030), `automotive-ecu-dut` (2 046), `handheld-thermal-camera` (2 078),
`ble-development-kit` (2 186), `benchtop-instrument` (2 314), `thermal-chamber` (2 338),
`lauterbach-powerdebug` (2 410), `embedded-dev-kit` (2 412), `hil-operator-workstation` (2 432),
`mobile-lab-cart` (2 448), `waveform-generator` (2 454), `sit-stand-engineering-desk` (2 536),
`soldering-rework-station` and `toellner-toe8952` (2 582), `lab-label-printer` (2 590),
`rf-signal-analyzer` (2 610), `in-row-cooler` (2 612), `programmable-ac-source` (2 742),
`automotive-radar-lidar-sensor` (2 766), `electronic-dc-load` (2 790), `vector-vn5620` (2 844),
`rf-shielded-test-box` (2 880), `vector-network-analyzer` (2 974).

93 of 176 models have no texture of 1024 px or more in their detail file. Recompute the current
list with the stats script in Appendix A, step 4.

## 4. Work packages

Each package is one session and one branch: create the branch from `main`, named as your session
instructions say. Each package ends with the hand-off in [section 6](#6-hand-off).

### WP0: Clean-up before the passes (run first)

- **Vendor names in decals.**
  - `textures.py` prints vendor names on decals: Vector, Lauterbach, Segger, Keysight, Saleae. Search for them, and for every other brand.
  - Replace them with generic legends.
  - The library *names* of the older models (for example "Reference · Vector VN1630A") are existing data the seed matches on: leave them, and list them for the user to decide.
  - This changes room files: re-pin them.
- **Level-aware decals.** Let each decal function take its size from `detail_level`:
  - room: today's size, so room bytes stay identical;
  - detail: up to 2048 px.
  The test is that every room sha256 stays unchanged and the close-up decals grow.
- **Material standard.** Add the palette from section 7 to `MATERIALS`, as new names only. Don't change existing values, which would move room bytes.

**Acceptance:**
- No vendor word in any decal: add a test that scans the text strings in `textures.py` for a list of brand names.
- Room files unchanged, except the re-pinned vendor clean-up.
- The detail decals are at 2048 px.

### WP1: Racks (improve)

**Models:**
- the 18 `server-/network-rack-*` shells;
- `server-rack` (detail file only);
- `open-frame-rack-12u`, `tabletop-rack-6u`, `mobile-hil-rack-cart-16u`, `hil-test-rack`;
- `rack-kvm-console`, `rack-ups-pdu`, `network-switch`;
- `embedded-test-rack` (texture only).

**Do:**
- Close-up rack hardware: square-hole rails with cage nuts and U numbering on a 2048 decal; 0U PDU channels; vertical cable-management fingers; brush cable entries in the roof; earthing bar; lock on the door handle. No casters or levellers below the plinth (D7).
- Doors and side panels keep their actuators. Check the hinge axes and the swing direction against the reference.
- `rack-kvm-console`: rebuild as a true 1U drawer (*needs branch features*):
  - 43.65 mm high, closed;
  - the drawer slides 0.45–0.50 m;
  - the screen is a nested hinge part that folds flat into the drawer and lifts to about 100–110°;
  - `requires: [drawer]`, `linked: true`;
  - keyboard and touchpad in the drawer.
  This changes its room file, so re-pin it.
- `hil-test-rack` and `mobile-hil-rack-cart-16u`: add compartments for their work shelf and DUT shelf, with slide actuators where the real ones slide.
- Racks must keep their `labmango_rack` zone exactly. The rails test will tell you if not.

**Acceptance:**
- Every model in the list meets section 1.
- The KVM closes to 1U.
- Before and after sheets are in the hand-off.
- `rack_models.RACK_MODEL_KEYS` is unchanged unless you add a rack.

### WP2: Containers and storage (improve)

**Models:**
- `storage-cabinet`, `storage-shelving`, `esd-parts-bin`, `instrument-transit-case`;
- `device-charging-locker`, `component-drawer-cabinet`, `safety-cabinet`, `electronics-dry-cabinet`;
- `ventilated-equipment-locker`, `mobile-tool-drawer-cabinet`, `battery-cabinet`, `power-distribution-cabinet`;
- `fume-hood`, `cable-tray-overhead`, `battery-test-cabinet`, `pegboard-tool-wall`.

**Do:**
- **Every container is a working container.** Each door, drawer and lid is a part with an actuator. Each usable space is a compartment, sized honestly.
- `device-charging-locker`: 16 bay doors as hinge actuators, 16 bay compartments, a charging port decal inside each bay. The limit is 32 compartments and 32 actuators.
- `instrument-transit-case`:
  - lid hinge at the rear edge, opening about 95°;
  - pick-and-pluck foam inside, as a 2048 decal plus cut-outs;
  - one `tray` compartment;
  - real butterfly latches and a pressure valve.
- `storage-cabinet`:
  - a full detail pass: double-wall doors with an inner skin;
  - three-knuckle hinges, a cam lock, shelf pins and adjustable shelves;
  - a plinth with levellers, and glazing with a rubber gasket.
  - Keep its five compartments and four actuators, and their ids. Seeded data refers to them.
- `storage-shelving`: boltless profile uprights with keyhole slots, step beams, particle-board shelves (textured), foot plates, label holders.
- Drawer cabinets: dividers, label holders, visible ball-bearing slides when open, a central lock bar. Keep the current compartment ids.
- `fume-hood`: the sash is a vertical slide; add the baffle, airfoil sill, alarm panel decal and service fixtures.
- **Contrast.** White and light-grey containers read flat. Use bevels, shadow gaps of 2–3 mm and darker gaskets and hinges, so edges read in the room view.

**Acceptance:**
- Section 1 is met.
- `test_storage_reference_models_have_articulated_nodes_and_valid_storage_spec` passes and covers the containers that are new to storage.
- Compartment ids that already existed are unchanged.
- In the app, the station inspector opens each container and shows its compartments.

### WP3: Other low-detail models (improve)

Take the models in the "fewer than 3 000 detail triangles" list (section 3) that WP1 and WP2 don't
cover. Start with `monitor`, the desktops and laptops, the desks and benches, and the debuggers and
probes. For each one:
- add close-up hardware and a 2048 decal;
- check the true size against a datasheet;
- for laptops: the lid is a hinge actuator (v2 models with moving parts and no compartments are allowed).

Split the list across two sessions if it's too long. Each session takes a contiguous slice and says
which slice in its hand-off.

### WP4: New desk peripherals and power (build)

See the catalogue in section 5, group A.

**Do:** build each model to section 1. Then wire it into the app (section 4, WP7 steps) in the same session.

**Needs branch features:** `dual-monitor-arm`, for the nested parts and `mount_model`.

### WP5: New containers and security storage (build)

See the catalogue in section 5, group B. This group includes the **smart key cabinet** (GYC20
class).

### WP6: New rack accessories (build)

See the catalogue in section 5, group C. Rack devices follow the `RACK_DEVICES` conventions:
- flange at z = 0, body toward −Z;
- `units` and depth recorded;
- `rack_device()` can be reused for simple faceplates, but these accessories need their own builders.

A new rack frame goes into `RACK_MODEL_KEYS` (`rack_models.py`) and gets a `labmango_rack` zone.

### WP7: App wiring (done inside WP4–WP6 for their own models)

For each new model:
1. **Register it.** Add a `ReferenceModel(...)` in a new batch tuple, the way `EMBEDDED_BATCH_3` works:
   - put the builders in one section at the end of `reference_models.py`, headed `# Batch 4 <group>`;
   - add one batch tuple per package;
   - add one line to `REFERENCE_MODELS`.
2. **Match categories.** Add words in `application/reference.py` (`CATEGORY_WORDS`, and `PRODUCT_MODEL_WORDS` or `STATION_TYPE_WORDS` where they fit) so that category names such as "Keyboard", "Mouse", "Power adapter" and "Key cabinet" find the model. Add parametrised cases to the category-name tests.
3. **Typical size.** Add the category's size to the category-typical sizes in `equipment/surface_geometry.py` (*needs branch features*). A keyboard on a bench must not be drawn as a 160 × 100 mm puck.
4. **Bench surfaces.** Where a tier is meant for these items (the keyboard tray holds a keyboard and a mouse), check that they lay out there in the bench view.
5. **Pin the room hash.** Re-pin `room_level_sha256.json`, with sorted keys and indent 2. Generate it; don't hand-edit it.
6. **Docs.** Update `docs/architecture.md`: the model count and the catalogue list.
7. **Seed.** Tell the user to re-run `python manage.py seed_reference_models --library-only`, or the full seed for category defaults.

## 5. New model catalogue (38 models)

These sizes are typical of each class. Confirm them against two or more datasheets and record the
source in the docstring. Keys are final: use them as written. Names are "Reference · <name>".

### Group A: desk peripherals and power (WP4, 17 models)

| # | Key | Name | Size W × H × D mm | Must show | Actuators / compartments |
|---|---|---|---|---|---|
| A1 | `full-size-keyboard` | Full-size keyboard | 440 × 35 × 135 | 104 keycaps on 19.05 mm pitch, stepped rows, legends decal 2048, LED row, cable exit | Two fold-out feet (hinge, v2, no compartments) |
| A2 | `compact-keyboard` | Compact tenkeyless keyboard | 355 × 35 × 130 | 87 keys, legends decal | Feet hinges |
| A3 | `optical-mouse` | Wired optical mouse | 66 × 38 × 120 | Sculpted shell (sphere/frustum blend), split buttons, wheel, PTFE feet, sensor window, cable | none |
| A4 | `usb-c-power-adapter` | USB-C laptop power adapter 100 W | 66 × 30 × 66 | Folding prongs, USB-C port, rating label decal, cable coil | Prongs hinge |
| A5 | `desktop-power-brick` | Desktop power brick 180 W | 150 × 35 × 70 | IEC C14 inlet at the true size, barrel or DC output cable, label decal, vents | none |
| A6 | `wall-plug-dc-adapter` | Wall-plug DC adapter 12 V | 48 × 40 × 75 | Prongs, LED, barrel cable stub | none |
| A7 | `usb-c-dock` | USB-C docking station | 200 × 28 × 80 | Port row (2 × DP, HDMI, 4 × USB-A, RJ45, USB-C), legends decal | none |
| A8 | `multiport-gan-charger` | Desktop multiport charger | 72 × 32 × 72 | 3 × USB-C + 1 × USB-A, AC cord | none |
| A9 | `monitor-webcam` | Monitor-clip webcam | 95 × 30 × 25 (+ clip) | Glass lens and ring, privacy shutter, clip | Clip hinge; shutter slide |
| A10 | `barcode-scanner-stand` | Handheld barcode scanner with stand | 70 × 160 × 95 | Trigger, scan window, cradle | none |
| A11 | `desktop-rfid-reader` | Desktop RFID badge reader | 100 × 20 × 70 | Antenna mark decal, LED, cable | none |
| A12 | `desktop-kvm-switch` | Desktop KVM switch 4 port | 220 × 45 × 110 | Port select buttons with LEDs, rear port panel | none |
| A13 | `portable-monitor` | Portable monitor 15.6-inch | 360 × 230 × 10 | Thin panel with a 2048 screen decal; folio cover stand | Cover hinge |
| A14 | `dual-monitor-arm` | Dual monitor desk arm | 900 × 480 × 300 | Clamp, pole, two gas-spring arms, VESA heads | Nested arm hinges; `mount_model: vesa-monitor` on both heads (*needs branch features*) |
| A15 | `desktop-ups-tower` | Desktop UPS 1500 VA | 100 × 230 × 370 | Front LCD decal, rear outlets, vents | none |
| A16 | `cable-extension-reel` | Cable extension reel 25 m | 290 × 330 × 200 | Drum with wound cable (tube), crank, sockets, frame | Crank hinge |
| A17 | `din-rail-power-supply` | DIN-rail power supply 24 V 240 W | 63 × 125 × 114 | Screw terminals, V-adj trimmer, DC OK LED, DIN clip, vents | none (mounts on DIN rail panels) |

### Group B: containers and security storage (WP5, 12 models)

| # | Key | Name | Size W × H × D mm | Must show | Actuators / compartments |
|---|---|---|---|---|---|
| B1 | `smart-key-cabinet-20` | Smart key cabinet, 20 keys (GYC20 class) | **673 × 622 × 230** (W × H × D), wall-mounted, from the published CK-GYC20 spec sheet: 1.2 mm carbon-steel shell, single door, 20 key positions with 20 key bolts, 7-inch capacitive touchscreen, 13.56 MHz RFID reader. Re-check the spec download before you build | Steel body, single door with a viewing window, 7-inch touchscreen (2048 UI decal: key grid and login), card reader zone, 4 × 5 key-bolt grid with numbered slots (1–20, as the Keys feature numbers `KeySlot.number`) and per-slot status LEDs, RFID key fobs on bolts, wall bracket, cable entry | Door hinge (vertical axis, about 110°) covering all slots. **20 compartments** `key_01`…`key_20` (`kind: "locker"`, about 25 × 90 × 40 mm each), numbered like the slots so D3 can map them. Each fob is a separate part that lifts out (v2 `detach`, y, 0.06 m): 21 actuators, within the 32 limit |
| B2 | `smart-key-cabinet-50` | Smart key cabinet, 50 keys | 700 × 850 × 190 | Same family as B1: a 5 × 10 grid, touchscreen | Door hinge; 32 compartments at most, so group the slots into 10 rows (`row_01`…`row_10`). Do **not** raise `MAX_COMPARTMENTS`: that's an API contract change (T2) |
| B3 | `mechanical-key-cabinet-48` | Key cabinet with hook board, 48 hooks | 300 × 400 × 80 | Hook rows with numbered tags decal, cam lock | Door hinge; one compartment |
| B4 | `smart-asset-locker-12` | Smart asset locker, 12 doors | 900 × 1850 × 500 | Touch terminal, RFID reader, per-door status LEDs, number plates | 12 door hinges; 12 compartments |
| B5 | `laptop-charging-cart-16` | Laptop charging cart, 16 slots | 700 × 1000 × 550 | Front and rear doors, slot dividers, a power strip, push handles, braked casters | Front doors hinge; rear service door hinge; 16 slot compartments |
| B6 | `esd-stackable-tote` | ESD stackable tote with lid, 600 × 400 | 600 × 220 × 400 | Black conductive texture, stacking ribs, split lid, label holder | Two lid-leaf hinges; one compartment |
| B7 | `esd-component-organizer` | ESD component organizer, 24 cells | 330 × 55 × 215 | Clear hinged lid (glazing material), removable cell inserts, latch | Lid hinge; 24 compartments (`kind: "tray"`) |
| B8 | `smd-reel-tower` | SMD reel storage tower | 400 × 1200 × 400 | Slotted reel racks for 7- and 13-inch reels, reels with tape (2048 decal), label edges, ESD feet | Shelves as compartments |
| B9 | `rolling-hard-case` | Rolling hard case with pull handle | 560 × 360 × 230 (case lying flat), wheels and handle included | Double-wall shell, butterfly latches, pressure valve, telescoping handle, wheels with axles, pick foam | Lid hinge; handle slide (y, 0.4 m); one tray compartment |
| B10 | `lithium-battery-safe-cabinet` | Lithium battery charging safe cabinet | 600 × 1100 × 600 | Fire-rated double door, warning decals, charging sockets per shelf, ventilation stack | Door hinges; shelves as compartments |
| B11 | `esd-louvre-bin-wall` | Louvre panel with hanging bins | 1000 × 1000 × 200 | Louvred steel panel, 4 sizes of hanging bins with label holders | Each bin a compartment (≤ 32) |
| B12 | `esd-garment-locker` | ESD smock locker, 6 doors | 900 × 1800 × 450 | Coat rails, shoe shelf, vented doors, earthing studs | 6 door hinges; 6 compartments |

### Group C: rack accessories (WP6, 8 models)

| # | Key | Name | Size | Must show | Actuators / compartments |
|---|---|---|---|---|---|
| C1 | `wall-mount-rack-9u` | Wall-mount network cabinet 9U | 600 × 500 × 450 (9U rails) | Glazed front door, removable side panels, wall bracket, cable entries, rack zone | Door hinge; side panels `detach`; rack zone (into `RACK_MODEL_KEYS`) |
| C2 | `two-post-relay-rack-45u` | Two-post relay rack 45U | 520 × 2134 × 380 (base) | Channel uprights tapped for 12-24 screws, U numbering decal, base angles with anchor holes, cable ladder mount | Rack zone (into `RACK_MODEL_KEYS`) |
| C3 | `rack-cantilever-shelf-1u` | Rack cantilever shelf 1U | 482.6 flange × 1U × 400 | Vented shelf with lip, gussets | One shelf compartment |
| C4 | `rack-lockable-drawer-3u` | Rack lockable drawer 3U | 482.6 × 3U × 450 | Drawer box on ball-bearing slides, cam lock, handles | Drawer slide 0.40 m; one drawer compartment |
| C5 | `rack-keyboard-drawer-1u` | Rack keyboard drawer 1U | 482.6 × 1U × 500 | Drawer with keyboard and touchpad in it; slides | Slide 0.45 m; one tray compartment |
| C6 | `rack-vertical-pdu-0u` | Vertical rack PDU 0U | 55 × 1800 × 60 | 24 × C13 + 4 × C19 outlets at the true size, breakers, metering LCD decal 2048, mounting buttons | none (mounts in the rack's 0U channel) |
| C7 | `rack-cable-manager-1u` | Rack horizontal cable manager 1U | 482.6 × 1U × 80 | Finger duct with D-rings | Hinged cover |
| C8 | `rack-fan-tray-1u` | Rack fan tray 1U | 482.6 × 1U × 350 | Four fans with grilles, thermostat dial, power inlet | none |

### Group D: lab safety (WP5, 1 model)

| # | Key | Name | Size | Must show | Actuators |
|---|---|---|---|---|---|
| D1 | `co2-fire-extinguisher` | CO₂ fire extinguisher with wall bracket | Ø 140 × 650 (5 kg) + horn | Cylinder, valve and handle, safety pin, horn on hose, gauge or label decal 2048, bracket | none |

**Total: 38 models (17 + 12 + 8 + 1).** That's above the 30 required, so a package may drop one
weak item, with a reason, and still finish the pass.

## 6. Hand-off

Each session ends by reporting:
- the before and after contact sheets, attached with SendUserFile, plus one app screenshot;
- the findings table (*defect → fix → verified by*);
- the list of models whose room file changed, re-pinned on purpose;
- each check below as passed, failed or not run, with its command.

**Backend** (lab-mango; environment from `docs/ai-team/quality-gates.md`):

```bash
uv run pytest core/labs/features/visual_models core/labs/features/equipment core/labs/features/locations core/labs/features/benches core/labs/features/resource_mappings core/labs/tests -q -p no:cacheprovider
```

```bash
uv run ruff check
```

```bash
uv run python manage.py spectacular_modules --output-dir openapi --check
```

```bash
uv run python manage.py makemigrations --check --dry-run
```

The glTF validator on the close-up files of every model you touched (section 1, hard limits): no errors and no warnings.

**Frontend** (beauty), only when the package changes the app:

```bash
npx tsc -b
```

```bash
npx eslint src/features/interactive-dashboard
```

```bash
npm test
```

Finally, commit and push to the session's branch. Open a pull request only if the user asks for
one.

## 7. Consistency across the library

Models built by different sessions must look like one library. Every package follows these.

**Material standard.** Use these finishes, added in WP0 as named `MATERIALS` entries, instead of
inventing a colour per model. The values are a starting point: calibrate them once in the app, under
the room lighting.

| Finish | Use for | Base colour (sRGB) | Metallic | Roughness |
|---|---|---|---|---|
| Powder coat, graphite | rack frames, instrument cases | #2b2f36 | 0.3 | 0.55 |
| Powder coat, light grey | cabinets, lockers, shelving | #c9ccd0 | 0.2 | 0.6 |
| Powder coat, white | cleanroom and lab furniture | #e6e8ea | 0.15 | 0.6 |
| Safety colours | yellow (flammables), red (fire), green (start) | existing `yellow_safety`, `red_safety`, `start_green` | — | — |
| Brushed steel and aluminium | handles, hinges, rails | existing `stainless_brushed`, `aluminum_brushed` | 0.9 | 0.25–0.3 |
| Matte plastic, black or grey | peripherals, bezels | #1b1d21 or #5a5f66 | 0.0 | 0.6–0.7 |
| Glazing | doors, windows | existing `cabinet_glazing`, `smoked_glass` | — | — |
| Status LEDs | green ok, amber warning, red fault, blue identify, white power | existing `led_*` | — | — |

**Edge definition.**
- Light-coloured models get 2–3 mm shadow gaps between doors and frames, dark gaskets, and dark hinges and handles, so their edges read in the room view.
- Every visible edge is bevelled.

**Part naming.** Name parts so the inspector, tests and later sessions can rely on them:

| Part | Name |
|---|---|
| Doors | `door_front`, `door_rear`, `door_left`, `door_right`; `door_<nn>` for a grid of doors |
| Drawers and trays | `drawer_<nn>`, `tray_<name>` |
| Lids | `lid`; split lids `lid_left`, `lid_right` |
| Panels | `panel_left`, `panel_right` |
| Folding parts | `<parent>_screen`, `<parent>_flap` |
| Compartments | the same `<nn>`, counted from 01 top-left, row by row |

Pivots sit on the real hinge line, or at the slide's closed position.

**Kept images.** For each batch or package, add one before-and-after contact sheet to
`docs/screenshots/visual-models/`, as a JPEG of 300 KiB or less. Name it after the package, for
example `wp2-containers-before-after.jpg`. It joins the sheets already there, so a later change can't
make a model worse unnoticed.

**Room performance budget.**
- Measure a 40-rack room with typical devices in the app.
- The target is 60 fps on a mid-range laptop GPU.
- Record the triangle count, draw calls and texture memory in the hand-off.
- Any package that adds more than 10 % to the room's triangle count must report this measurement.
- Instancing, merging and LOD switching belong to D7.

**Thumbnails.** Check whether the model picker shows a preview. If not, that is a D-package (D6),
not part of model work.

## 8. DCIM data and integrations (design first)

These turn the 3D models from pictures into a DCIM system. Each one changes a schema, an API or a
GLB extras contract, so each is **T2**:
1. Write a design note in the owning feature's `docs/` folder.
2. Wait for the user's approval.
3. Then build it.

Each package names the files it touches. Don't start code from this brief alone.

| Package | What | Why | Touches | Notes |
|---|---|---|---|---|
| **D1: device data** | Per product model: weight (kg), nameplate and typical power (W), heat output (BTU/h, or derive it from watts), airflow direction (front-to-back, back-to-front, side), mounting (rails, shelf, ears, 0U), power inlets (C14 or C20 count) | DCIM capacity planning (space, power, cooling, weight) needs these; today a model carries only shape | `EquipmentProductModel` fields (with `size_reference`, the datasheet), reference-data API, workbook import; defaults per category | Equipment items already have `power_draw_w` and `weight_kg` (`core/labs/models/resource/equipment/equipment.py`), summed in `equipment/queries/placements.py`; DCIM nodes have `watts` and `airflow_cfm`. D1 adds product-model defaults that an item falls back to, as sizes do. Don't duplicate the item fields |
| **D2: port and outlet anchors** | Each device GLB records named port positions; each PDU records outlet positions: `asset.extras.labmango_ports` = `{"schema_version": 1, "ports": [{"id": "eth1", "kind": "rj45", "face": "rear", "position_m": [x, y, z]}]}` | The cable-tracing layer can end cables on real ports, and power can be traced from PDU outlet to device inlet on A and B feeds | `reference_models.py` (written by the Builder), GLB validation on upload, `visual_models` API, beauty `CableTracingLayer.tsx` | The 0U PDU (C6) and the switches need it first. Ports must be identical in room and detail files |
| **D3: key cabinet ↔ Keys** | Link a `KeyLocker` to its 3D cabinet: a station or room position and a `visual_model`. Map `KeySlot.number` *n* to compartment `key_<nn>`. The room and station views light each slot from key state: present, out, reserved, lost, disabled | The real cabinet (`keys/docs/locker-integration.md`: CK-GYC20 adapter) already reports custody. The 3D view should show it | `core/labs/models/keys/locker.py`, `keys` public API, the room mapping, beauty Keys page and scene | **Privacy:** a member may see only their own reservations (`keys/docs/spec.md`). The 3D view shows a slot's state, never who holds the key, unless the viewer may see it |
| **D4: capacity totals** | Per rack: used and free U, power against the PDU or feed rating, heat against cooling, weight against the rack rating. Per room: weight against `Room.floor_load_kn_m2` | The core DCIM planning numbers | `dcim_topology` or `locations` queries, room API, beauty RackInspector and room overlays | Needs D1. Check `equipment/tests/test_rack_mounting.py` and `dcim_topology` for what is already summed |
| **D5: open #114 items** | Sensors at three heights and measured power per feed (`mount_point` on `ChannelTargetBinding`); perimeter cooling (supply plenum, return path) for the airflow overlay | Professional thermal and power views | `telemetry`, `monitoring`, the rollup job | The proposal is already in `docs/dcim/HANDOFF.md`. It touches the partitioned reading table |
| **D6: asset labels and thumbnails** | A QR or barcode decal on each placed device, showing its asset tag (drawn by the app, not baked into the shared GLB); preview thumbnails in the model picker | Matches the physical labels scanned with the barcode scanner (A10); a faster model picker | beauty scene and picker; maybe a thumbnail field on `VisualModelAsset` | The label must be per item, not per model, because many items share one GLB |
| **D7: room-file decisions** | Decide: fix the room-file validator bounds (re-pins all, including legacy `server-rack`); casters and levellers on rack shells (outline change); instancing, merging and LOD switching for big rooms | Open in #113; blocks parts of WP1 | `reference_models.py`, all pins, beauty loaders | A decision note listing the options, cost and risk; then the user's choice |

## Running packages in parallel

- **WP0** goes first. It touches `textures.py` and many room files, so the others would conflict with it.
- **WP1, WP2 and WP3** touch different builders. They can run in parallel. All of them edit `room_level_sha256.json`, so on merge, regenerate that file instead of hand-merging it.
- **WP4, WP5 and WP6** each add their own section and their own batch tuple at the end of `reference_models.py`, and one registry line each. Merge conflicts are then limited to the registry, `CATEGORY_WORDS` and the sha file.
- Don't start WP4 before the branch features are on `main`, if you need `dual-monitor-arm`. Otherwise, leave A14 for later.
- WP7 isn't a session of its own: each build package wires its own models.
- **D-packages** (section 8) start with a design note for the user's approval. Write the notes in parallel with WP1–WP6. Code waits for approval.

## Appendix A: inspection kit

The repository already has `scripts/visual_models/export_reference_models.py`. It exports both
levels with a size report and a side-by-side viewer: use it for room-vs-detail comparisons and for
the validator. Its default three.js URL (unpkg) may be blocked in a cloud session, so pass
`--three-url` pointing at beauty's `node_modules/three`. The kit below adds what that viewer lacks:
fixed views, parts opened from the storage spec, close-ups and contact sheets.

The kit is three small files kept outside the repository, in the session's scratchpad:

| File | Job |
|---|---|
| `build_models.py` | builds the room or detail GLB and its storage spec |
| `viewer.html` | a three.js page that opens the parts named by the spec |
| `shoot.cjs` | renders views with the pre-installed Playwright Chromium |

It also uses `sheet.py`, which makes a labelled contact sheet.

**`build_models.py`**: run it from the lab-mango checkout. It needs no database.

```python
import json, sys
from pathlib import Path
sys.path.insert(0, str(Path.cwd()))
from core.labs.features.visual_models.reference_models import REFERENCE_MODELS, build_reference_asset

out, level, keys = Path(sys.argv[1]), sys.argv[2], set(sys.argv[3:])
out.mkdir(parents=True, exist_ok=True)
for model in REFERENCE_MODELS:
    if keys and model.key not in keys:
        continue
    content, spec = build_reference_asset(model, level)
    (out / f"{model.key}.{level}.glb").write_bytes(content)
    (out / f"{model.key}.{level}.json").write_text(json.dumps(spec or {}))
    print(model.key, len(content) // 1024, "KiB")
```

**`viewer.html`**: three.js comes from beauty's `node_modules/three`. Symlink it as `./three`.
Query parameters:

| Parameter | Values |
|---|---|
| `file` | the GLB |
| `spec` | the spec JSON |
| `view` | `front`, `back`, `left`, `right`, `top`, `bottom`, `iso` or `iso-back` |
| `open` | `all`, or a list of actuator nodes |
| `target` | `x,y,z` close-up centre |
| `size` | close-up size in metres |
| `dist` | camera distance factor |

```html
<!doctype html><html><body style="margin:0;background:#e9ecef">
<script type="importmap">{"imports":{"three":"./three/build/three.module.js","three/addons/":"./three/examples/jsm/"}}</script>
<script type="module">
import * as THREE from "three";
import { GLTFLoader } from "three/addons/loaders/GLTFLoader.js";
import { RoomEnvironment } from "three/addons/environments/RoomEnvironment.js";
const q = new URLSearchParams(location.search);
const r = new THREE.WebGLRenderer({ antialias: true }); r.setPixelRatio(2); r.setSize(innerWidth, innerHeight);
r.toneMapping = THREE.ACESFilmicToneMapping; document.body.appendChild(r.domElement);
const s = new THREE.Scene(); s.background = new THREE.Color("#e9ecef");
s.environment = new THREE.PMREMGenerator(r).fromScene(new RoomEnvironment(), 0.04).texture;
s.add(new THREE.DirectionalLight("#fff", 1.5).translateX(1).translateY(3).translateZ(4));
const VIEWS = { front: [0, 0.15, 1], back: [0, 0.15, -1], left: [-1, 0.15, 0], right: [1, 0.15, 0], top: [0, 1, 0.001],
  bottom: [0, -1, 0.001], iso: [0.8, 0.5, 1.3], "iso-back": [-0.8, 0.5, -1.3] };
const spec = q.get("spec") ? await (await fetch(q.get("spec"))).json() : {};
new GLTFLoader().load(q.get("file"), g => {
  s.add(g.scene);
  const wanted = q.get("open") ?? "";
  for (const a of spec.actuators ?? []) {
    if (wanted !== "all" && !wanted.split(",").includes(a.node)) continue;
    const o = g.scene.getObjectByName(a.node); if (!o) continue;
    if (a.kind === "hinge") o.rotation[a.axis] += THREE.MathUtils.degToRad(a.open_angle_deg);
    else o.position[a.axis] += a.travel_m;  // slide and detach
  }
  g.scene.updateMatrixWorld(true);
  const box = new THREE.Box3().setFromObject(g.scene);
  const c = q.get("target") ? new THREE.Vector3(...q.get("target").split(",").map(Number)) : box.getCenter(new THREE.Vector3());
  const size = Number(q.get("size") ?? Math.max(...box.getSize(new THREE.Vector3()).toArray()));
  const cam = new THREE.PerspectiveCamera(30, innerWidth / innerHeight, size / 500, size * 20);
  cam.position.copy(c).addScaledVector(new THREE.Vector3(...VIEWS[q.get("view") ?? "iso"]).normalize(), size * Number(q.get("dist") ?? 2.2));
  cam.lookAt(c);
  let tris = 0; g.scene.traverse(o => { if (o.isMesh) tris += (o.geometry.index?.count ?? o.geometry.attributes.position.count) / 3; });
  window.report = { min: box.min.toArray(), max: box.max.toArray(), tris };
  r.render(s, cam); document.title = "ready";
});
</script></body></html>
```

**`shoot.cjs`**: serve the kit folder first:

```bash
python3 -m http.server 8765
```

Then run it with the job list:

```bash
NODE_PATH=$(npm root -g) node shoot.cjs '[["storage-cabinet-iso","file=glb/storage-cabinet.detail.glb&spec=glb/storage-cabinet.detail.json&view=iso"]]'
```

```js
const { chromium } = require("playwright");
(async () => {
  const b = await chromium.launch({ args: ["--use-gl=angle", "--use-angle=swiftshader", "--enable-unsafe-swiftshader"] });
  const p = await b.newPage({ viewport: { width: 900, height: 600 } });
  for (const [name, query] of JSON.parse(process.argv[2])) {
    await p.goto(`http://localhost:8765/viewer.html?${query}`);
    await p.waitForFunction(() => document.title === "ready", null, { timeout: 120000 });
    await p.screenshot({ path: `shots/${name}.png` });
    console.log(name, JSON.stringify(await p.evaluate(() => window.report)));
  }
  await b.close();
})();
```

**`sheet.py`**:

```python
import sys
from pathlib import Path
from PIL import Image, ImageDraw
out, cols, files = sys.argv[1], int(sys.argv[2]), sys.argv[3:]
W, H = 600, 400
sheet = Image.new("RGB", (W * cols, H * ((len(files) + cols - 1) // cols)), "white")
for i, f in enumerate(files):
    im = Image.open(f).convert("RGB").resize((W, H))
    d = ImageDraw.Draw(im); d.rectangle((0, 0, W, 20), fill="black"); d.text((5, 4), Path(f).stem, fill="white")
    sheet.paste(im, ((i % cols) * W, (i // cols) * H))
sheet.save(out)
```

**Step 4, stats for every model:**
- Loop over `REFERENCE_MODELS`.
- Build both levels.
- From the GLB JSON chunk, read:
  - the triangles (`accessors[prim.indices].count // 3`);
  - the image sizes (open each image's bufferView with PIL);
  - the compartment and actuator counts from the spec.

The helpers `_triangles` and `_texture_sizes` in `tests/test_reference_models.py` do exactly this.

## Appendix B: checking in the app

beauty's Playwright suite serves fixture GLBs from `e2e/fixtures/models/` and specs from
`e2e/fixtures/models/specs.json`.

1. Build the app:

   ```bash
   npx vite build
   ```

2. Copy your room and detail GLBs over a fixture with the same role:
   - `server-rack-42u-600x1200.*` for a rack or container station;
   - `network-switch.*` for a device.
3. Patch `specs.json` with `{"storage_spec": <spec>}`.
4. Write a throwaway `zz-*.spec.ts` with its own config: viewport 1440 × 900, `executablePath: /opt/pw-browsers/chromium`, the swiftshader args, and `webServer: npx vite preview --port 4173`. It opens the room, the station inspector and the bench view (`e2e/support/rackStation.ts` shows the routes), and screenshots each.
5. Afterwards, clean up:

   ```bash
   git checkout -- e2e/fixtures/models e2e/support
   ```

   and delete the `zz-*` files and `test-results/`. Never commit them.
