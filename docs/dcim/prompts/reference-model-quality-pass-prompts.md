# Prompts: reference model quality pass (one Claude Code session each)

These prompts carry out [the quality-pass brief](../../../core/labs/features/visual_models/docs/reference-model-quality-pass.md).
Paste one prompt into one new Claude Code session. Each prompt stands on its own.

## Before you hand them out

- **Repository access.** The account running a session needs GitHub access to `angustino88/lab-mango`, and for most prompts also to `angustino88/beauty`. Attach both repositories to the session, or the session must ask for them.
- **Merge first.** The brief must be on `main` (https://github.com/angustino88/lab-mango/pull/124), and so must the frontend features it relies on (https://github.com/angustino88/beauty/pull/104). The prompts tell a session to stop if they are not.
- **Order:**

| Step | Prompts | Can run in parallel? |
|---|---|---|
| 1 | **P0** (clean-up) | No, run alone. It touches `textures.py` and many room files |
| 2 | **P1, P2, P3-A, P3-B, P3-C** (improve) plus **D1–D7** (design notes only) | Yes |
| 3 | **P4, P5, P6** (new models) | Yes. P4's monitor arm needs beauty#104 merged |
| 4 | **D-builds**, one session per design note you approved | One at a time per feature |
| 5 | **PZ** (release check) | Last, alone |

- **Merging.** Each session opens a pull request when it finishes. Merge them in step order. When two PRs both change `core/labs/features/visual_models/tests/room_level_sha256.json`, have the later session regenerate the file after rebasing; don't hand-merge it.

---

## Shared rules (already included in every prompt below)

The block below is pasted into each prompt as "Rules". It's shown once here for review.

> **Rules**
> - Repositories:
>   - `angustino88/lab-mango`, the backend (Django 5.2, DRF), where the models are built in Python;
>   - `angustino88/beauty`, the frontend (React 19, TypeScript, three.js, @react-three/fiber).
> - Work on a new branch from `main` in each repository you change. Use the branch name your session instructions give.
> - Read these first:
>   - `AGENTS.md`;
>   - the brief `core/labs/features/visual_models/docs/reference-model-quality-pass.md`, sections 0, 1, 2, 6 and 7 plus your package;
>   - `docs/dcim/HANDOFF.md`.
>   If the brief is not on `main`, stop and tell the user to merge lab-mango#124.
> - Follow the brief's section 1 bar and section 7 standard. Inspect before and after with the kit in Appendix A, and check in the app with Appendix B.
> - Original designs only:
>   - no vendor or product names in library names or decals;
>   - no logos or trade dress;
>   - real sizes from datasheets, cited in each builder's docstring.
> - Keep every file's line endings. Never run `ruff format` on a whole file. Every changed hunk must trace to your package.
> - Room files are pinned. Re-pin only the models you changed on purpose, by regenerating `room_level_sha256.json` (sorted keys, indent 2). The legacy `server-rack` room file must never change.
> - Don't change a schema, an API contract, a storage-spec field or an `asset.extras` key. If you think you need to, stop and tell the user: that is a design package (brief section 8).
> - Run the checks in brief section 6 and report each one as passed, failed or not run, with its command.
> - Commit with clear messages. Push your branch, open a pull request with the brief's section 6 hand-off as its description, and send the user the before-and-after contact sheets.

---

## P0: Clean-up before the passes (WP0)

```text
You are a senior 3D and backend engineer on a lab DCIM product. Your task is work package WP0 of the reference model quality pass.

Rules
- Repositories: angustino88/lab-mango (backend, Django 5.2/DRF; 3D reference models are built in Python) and angustino88/beauty (frontend, React 19/three.js).
- Branch from main in each repository you change; use the branch name your session instructions give.
- Read first: AGENTS.md; the brief core/labs/features/visual_models/docs/reference-model-quality-pass.md (sections 0, 1, 2, 6, 7 and your package); docs/dcim/HANDOFF.md. If the brief is not on main, stop and tell the user to merge lab-mango#124.
- Follow the brief's section 1 bar and section 7 standard. Inspect before and after with the kit in Appendix A; check in the app with Appendix B.
- Original designs only: no vendor or product names in library names or decals, no logos or trade dress, real sizes from datasheets cited in each builder's docstring.
- Keep every file's line endings; never run ruff format on a whole file; every changed hunk traces to your package.
- Room files are pinned: re-pin only models you changed on purpose by regenerating room_level_sha256.json (sorted keys, indent 2). The legacy server-rack room file must never change.
- Don't change a schema, an API contract, a storage-spec field or an asset.extras key. If you think you need to, stop and tell the user.
- Run the checks in brief section 6 and report each as passed, failed or not run, with its command.
- Commit, push, open a pull request with the section 6 hand-off as its description, and send the user the before-and-after contact sheets.

Task (brief section 4, WP0)
1. Vendor names in decals.
   - Find every brand name drawn by core/labs/features/visual_models/textures.py: Vector, Lauterbach, Segger, Keysight, Saleae, and any others you find.
   - Replace each with a generic legend of the same layout.
   - Add a test that scans the decal text in textures.py for a list of brand names.
   - Don't rename existing library names such as "Reference · Vector VN1630A": list them in the PR for the user to decide.
   - Re-pin the room files this changes.
2. Level-aware decals.
   - Let each decal take its pixel size from detail_level: room keeps today's size exactly, so room bytes don't change; detail goes up to 2048 px on the long edge.
   - Prove it: every room sha256 is unchanged, apart from step 1; close-up decal sizes grow; close-up files stay within 2 MiB and 40,000 triangles, and pass the Khronos validator (export with scripts/visual_models/export_reference_models.py, then node scripts/visual_models/validate_gltf.mjs).
3. Material palette.
   - Add the section 7 finishes to MATERIALS as new names only. Don't change existing values.
   - Use them only in models you touch in this package.

Done when
- No brand words remain in any decal.
- Room files are unchanged except the re-pinned clean-up.
- Close-up decals are at 2048 px.
- All section 6 checks pass.
- The PR includes a contact sheet of six models whose decals changed, before and after, from the same views.
```

---

## P1: Racks (WP1)

```text
You are a senior 3D engineer on a lab DCIM product who knows server racks, rack consoles and data-centre hardware. Your task is work package WP1 of the reference model quality pass: make the rack models professional.

Rules
- Repositories: angustino88/lab-mango (backend, Django 5.2/DRF; 3D reference models are built in Python) and angustino88/beauty (frontend, React 19/three.js).
- Branch from main in each repository you change; use the branch name your session instructions give.
- Read first: AGENTS.md; the brief core/labs/features/visual_models/docs/reference-model-quality-pass.md (sections 0, 1, 2, 6, 7 and your package); docs/dcim/HANDOFF.md. If the brief is not on main, stop and tell the user to merge lab-mango#124.
- Follow the brief's section 1 bar and section 7 standard. Inspect before and after with the kit in Appendix A; check in the app with Appendix B.
- Original designs only: no vendor or product names in library names or decals, no logos or trade dress, real sizes from datasheets cited in each builder's docstring.
- Keep every file's line endings; never run ruff format on a whole file; every changed hunk traces to your package.
- Room files are pinned: re-pin only models you changed on purpose by regenerating room_level_sha256.json (sorted keys, indent 2). The legacy server-rack room file must never change.
- Don't change a schema, an API contract, a storage-spec field or an asset.extras key. If you think you need to, stop and tell the user.
- Run the checks in brief section 6 and report each as passed, failed or not run, with its command.
- Commit, push, open a pull request with the section 6 hand-off as its description, and send the user the before-and-after contact sheets.

Task (brief section 4, WP1, and the rack rows of section 3)
Models:
- the 18 server-/network-rack-* shells;
- server-rack (detail file only);
- open-frame-rack-12u, tabletop-rack-6u, mobile-hil-rack-cart-16u, hil-test-rack;
- rack-kvm-console, rack-ups-pdu, network-switch;
- embedded-test-rack (raise its largest close-up texture to 2048 only).

1. Research first.
   - For each rack type, find two or more real products. Record the size, the rail and door hardware, and how the doors and panels move.
   - For the KVM console, study how a 1U LCD console drawer folds: its screen folds flat into the drawer, then the drawer slides out and the screen lifts. References: https://patents.google.com/patent/US6142590 and https://cdw.com/product/black-box-servview-kvt217a-kvm-console-17/2135927
2. Close-up hardware on the racks (detail file only, inside the current outline):
   - square-hole rails, cage nuts, and U numbering on a 2048 decal;
   - 0U PDU channels and vertical cable-management fingers;
   - brush roof entries and an earthing bar;
   - a lock on the door handle.
   No casters or levellers below the plinth: that is decision D7.
3. rack-kvm-console:
   - Rebuild it as a true 1U drawer: 43.65 mm high when closed.
   - The drawer slides 0.45–0.50 m.
   - The screen is a nested hinge part that folds flat into the drawer and lifts about 100–110°, with requires [drawer] and linked true.
   - Keyboard and touchpad sit in the drawer.
   - This needs the nested parts from beauty#104 and lab-mango#121. If they are missing on main, stop and tell the user.
4. hil-test-rack and mobile-hil-rack-cart-16u: compartments for the work shelf and the DUT shelf, with slide actuators where the real ones slide.
5. Racks keep their labmango_rack zone exactly. RACK_MODEL_KEYS stays unchanged.

Done when
- Every model in the list meets brief section 1.
- The KVM closes to 1U and opens like the real mechanism.
- Before and after contact sheets (front, back, iso, iso with open=all, and a rail close-up) are in the PR.
- An app screenshot of a rack in the room view and in the rack inspector is in the PR.
- All section 6 checks pass.
```

---

## P2: Containers and storage (WP2)

```text
You are a senior 3D engineer on a lab DCIM product who knows lab furniture, lockers and storage cabinets. Your task is work package WP2 of the reference model quality pass: every container must look professional and work as a container.

Rules
- Repositories: angustino88/lab-mango (backend, Django 5.2/DRF; 3D reference models are built in Python) and angustino88/beauty (frontend, React 19/three.js).
- Branch from main in each repository you change; use the branch name your session instructions give.
- Read first: AGENTS.md; the brief core/labs/features/visual_models/docs/reference-model-quality-pass.md (sections 0, 1, 2, 6, 7 and your package); docs/dcim/HANDOFF.md. If the brief is not on main, stop and tell the user to merge lab-mango#124.
- Follow the brief's section 1 bar and section 7 standard. Inspect before and after with the kit in Appendix A; check in the app with Appendix B.
- Original designs only: no vendor or product names in library names or decals, no logos or trade dress, real sizes from datasheets cited in each builder's docstring.
- Keep every file's line endings; never run ruff format on a whole file; every changed hunk traces to your package.
- Room files are pinned: re-pin only models you changed on purpose by regenerating room_level_sha256.json (sorted keys, indent 2). The legacy server-rack room file must never change.
- Don't change a schema, an API contract, a storage-spec field or an asset.extras key. If you think you need to, stop and tell the user.
- Run the checks in brief section 6 and report each as passed, failed or not run, with its command.
- Commit, push, open a pull request with the section 6 hand-off as its description, and send the user the before-and-after contact sheets.

Task (brief section 4, WP2, and the container rows of section 3)
Models:
- storage-cabinet, storage-shelving, esd-parts-bin, instrument-transit-case;
- device-charging-locker, component-drawer-cabinet, safety-cabinet, electronics-dry-cabinet;
- ventilated-equipment-locker, mobile-tool-drawer-cabinet, battery-cabinet, power-distribution-cabinet;
- fume-hood, cable-tray-overhead, battery-test-cabinet, pegboard-tool-wall.

1. Research two or more real products per model: size, hinges, locks, slides, shelves and what is inside.
2. Every door, drawer, lid and sash is a named part with an actuator about its real pivot. Every usable space is a compartment, sized honestly.
   - Keep every compartment id that already exists; seeded data refers to them.
   - Stay within 32 compartments and 32 actuators.
3. Specific fixes:
   - device-charging-locker: 16 bay doors as hinges, 16 bay compartments, a charging port decal in each bay.
   - instrument-transit-case: rear lid hinge (about 95°), pick-and-pluck foam, one tray compartment, butterfly latches and a pressure valve.
   - storage-cabinet: a full detail pass. Double-wall doors, three-knuckle hinges, a cam lock, shelf pins, a plinth with levellers, gasketed glazing.
   - storage-shelving: boltless uprights with keyhole slots, step beams, textured boards, foot plates, label holders.
   - Drawer cabinets: dividers, label holders, ball-bearing slides that show when open, a central lock bar.
   - fume-hood: the sash is a vertical slide. Add the baffle, airfoil sill, alarm panel decal and service fixtures.
   - safety-cabinet: sump lip, vents with flame arrestors, an earthing lug, a three-point latch, self-closing hinges.
4. Light-coloured models get shadow gaps, dark gaskets and dark hinges, so their edges read in the room view (section 7).

Done when
- Every model meets brief section 1.
- test_storage_reference_models_have_articulated_nodes_and_valid_storage_spec covers the newly articulated containers and passes.
- In the app, the station inspector opens each container and shows its compartments. Screenshots of three containers are in the PR.
- Before and after contact sheets are in the PR, closed and open=all.
- All section 6 checks pass.
```

---

## P3-A, P3-B, P3-C: Other low-detail models (WP3, three sessions)

Use the same prompt three times. Change only the slice line.

- **Slice A (furniture, computers and facilities):**
  - `monitor`, `computer`;
  - the `DESKTOPS` models (`laptop-13`, `workstation-laptop-16`, `mini-pc`, `compact-workstation`, `sff-desktop`);
  - `lab-workbench`, `esd-assembly-table`, `esd-corner-bench`, `two-tier-instrument-bench`, `sit-stand-engineering-desk`, `mobile-lab-cart`, `lab-chair`, `hil-operator-workstation`;
  - `load-bank`, `heat-exchanger`, `automatic-transfer-switch`, `plc-control-cabinet`, `in-row-cooler`.
- **Slice B (hand-held and small devices):**
  - `fluke-multimeter`, `segger-jlink`, `logic-analyzer-debugger`, `pcb-assembly-holder`, `stm32-nucleo-board`;
  - `differential-probe`, `usb-can-fd-interface`, `raspberry-pi`, `current-profiler`, `automotive-ethernet-converter`;
  - `industrial-usb-hub`, `automotive-ecu-dut`, `handheld-thermal-camera`, `ble-development-kit`, `embedded-dev-kit`.
- **Slice C (benchtop instruments):**
  - `benchtop-instrument`, `thermal-chamber`, `lauterbach-powerdebug`, `waveform-generator`, `soldering-rework-station`;
  - `toellner-toe8952`, `lab-label-printer`, `rf-signal-analyzer`, `programmable-ac-source`, `automotive-radar-lidar-sensor`;
  - `electronic-dc-load`, `vector-vn5620`, `rf-shielded-test-box`, `vector-network-analyzer`, `hot-air-rework-station`.

```text
You are a senior 3D engineer on a lab DCIM product who knows lab instruments, computers and furniture. Your task is work package WP3 of the reference model quality pass, for one slice of models.

Slice: <paste slice A, B or C from the list above>

Rules
- Repositories: angustino88/lab-mango (backend, Django 5.2/DRF; 3D reference models are built in Python) and angustino88/beauty (frontend, React 19/three.js).
- Branch from main in each repository you change; use the branch name your session instructions give.
- Read first: AGENTS.md; the brief core/labs/features/visual_models/docs/reference-model-quality-pass.md (sections 0, 1, 2, 6, 7 and your package); docs/dcim/HANDOFF.md. If the brief is not on main, stop and tell the user to merge lab-mango#124.
- Follow the brief's section 1 bar and section 7 standard. Inspect before and after with the kit in Appendix A; check in the app with Appendix B.
- Original designs only: no vendor or product names in library names or decals, no logos or trade dress, real sizes from datasheets cited in each builder's docstring.
- Keep every file's line endings; never run ruff format on a whole file; every changed hunk traces to your package.
- Room files are pinned: re-pin only models you changed on purpose by regenerating room_level_sha256.json (sorted keys, indent 2). The legacy server-rack room file must never change.
- Don't change a schema, an API contract, a storage-spec field or an asset.extras key. If you think you need to, stop and tell the user.
- Run the checks in brief section 6 and report each as passed, failed or not run, with its command.
- Commit, push, open a pull request with the section 6 hand-off as its description, and send the user the before-and-after contact sheets.

Task (brief section 4, WP3)
For each model in your slice:
1. Find two or more real products of the class. Check the model's overall size against them (within ±2 mm of a datasheet, or the class's typical size) and fix it if wrong.
2. Bring the close-up file to the section 1 bar:
   - the triangle range for its class;
   - a 2048 px decal (legends, screens, labels);
   - bevelled edges;
   - close-up hardware: screws, feet, ports, vents, knobs, hinges.
3. Laptops: the lid is a hinge actuator (storage spec v2 allows moving parts with no compartments). Desks and benches with drawers or trays get them as parts and compartments.
4. Keep the room file as it is unless the size was wrong. If you change it, re-pin it and say why.

Done when
- Every model in the slice meets brief section 1.
- One before-and-after contact sheet per five models is in the PR.
- All section 6 checks pass.
```

---

## P4: New desk peripherals and power (WP4, 17 models)

```text
You are a senior 3D engineer on a lab DCIM product who knows computer peripherals and power electronics. Your task is work package WP4 of the reference model quality pass: build 17 new reference models and wire them into the app.

Rules
- Repositories: angustino88/lab-mango (backend, Django 5.2/DRF; 3D reference models are built in Python) and angustino88/beauty (frontend, React 19/three.js).
- Branch from main in each repository you change; use the branch name your session instructions give.
- Read first: AGENTS.md; the brief core/labs/features/visual_models/docs/reference-model-quality-pass.md (sections 0, 1, 2, 6, 7 and your package); docs/dcim/HANDOFF.md. If the brief is not on main, stop and tell the user to merge lab-mango#124.
- Follow the brief's section 1 bar and section 7 standard. Inspect before and after with the kit in Appendix A; check in the app with Appendix B.
- Original designs only: no vendor or product names in library names or decals, no logos or trade dress, real sizes from datasheets cited in each builder's docstring.
- Keep every file's line endings; never run ruff format on a whole file; every changed hunk traces to your package.
- Room files are pinned: re-pin only models you changed on purpose by regenerating room_level_sha256.json (sorted keys, indent 2). The legacy server-rack room file must never change.
- Don't change a schema, an API contract, a storage-spec field or an asset.extras key. If you think you need to, stop and tell the user.
- Run the checks in brief section 6 and report each as passed, failed or not run, with its command.
- Commit, push, open a pull request with the section 6 hand-off as its description, and send the user the before-and-after contact sheets.

Task (brief section 5, group A: A1–A17; WP7 wiring for each)
Build:
- full-size-keyboard, compact-keyboard, optical-mouse;
- usb-c-power-adapter, desktop-power-brick, wall-plug-dc-adapter;
- usb-c-dock, multiport-gan-charger, monitor-webcam;
- barcode-scanner-stand, desktop-rfid-reader, desktop-kvm-switch;
- portable-monitor, dual-monitor-arm, desktop-ups-tower;
- cable-extension-reel, din-rail-power-supply.
Use the keys, names, sizes, details and actuators in the table.

1. For each model, research two or more real products first. Confirm the size and record the source in the docstring. Get the sizes people know right: keycap pitch 19.05 mm, IEC C13/C14 at true size, USB-C and USB-A ports, VESA 75/100.
2. Put all builders in one section at the end of reference_models.py, headed "# Batch 4 A: desk peripherals and power", with an EMBEDDED_BATCH_3-style tuple and one line in REFERENCE_MODELS.
3. Room file: 1,000–3,000 triangles for small items. Close-up file: within the section 1 ranges, with a 2048 px decal (keycap legends, rating labels, port legends, screens).
4. dual-monitor-arm needs the nested parts and mount_model from lab-mango#121 and beauty#104. If either is missing on main, skip A14 and say so. If present, both VESA heads have mount_model vesa-monitor.
5. Wiring (brief WP7):
   - category and product words in application/reference.py, so names like "Keyboard", "Mouse", "Power adapter", "Docking station" and "UPS" find the models, with parametrised test cases;
   - category-typical sizes in equipment/surface_geometry.py;
   - check that a keyboard and a mouse lay out on a bench's keyboard tray in the bench view;
   - update docs/architecture.md (model count and catalogue list);
   - in the PR, tell the user to re-run: python manage.py seed_reference_models
6. Tests:
   - every new model is detailed and textured (at least 1,000 room triangles; a texture of at least 1024 px; a 2048 px close-up texture);
   - no vendor names in the new names.

Done when
- 17 models (or 16, with A14 skipped and the reason given) meet brief section 1.
- Contact sheets for all of them are in the PR.
- An app screenshot of a bench with keyboard, mouse, monitor and power adapter is in the PR.
- All section 6 checks pass.
```

---

## P5: New containers, security storage and lab safety (WP5, 13 models)

```text
You are a senior 3D engineer on a lab DCIM product who knows key management cabinets, smart lockers and ESD storage. Your task is work package WP5 of the reference model quality pass: build 13 new reference models and wire them into the app.

Rules
- Repositories: angustino88/lab-mango (backend, Django 5.2/DRF; 3D reference models are built in Python) and angustino88/beauty (frontend, React 19/three.js).
- Branch from main in each repository you change; use the branch name your session instructions give.
- Read first: AGENTS.md; the brief core/labs/features/visual_models/docs/reference-model-quality-pass.md (sections 0, 1, 2, 6, 7 and your package); docs/dcim/HANDOFF.md. If the brief is not on main, stop and tell the user to merge lab-mango#124.
- Follow the brief's section 1 bar and section 7 standard. Inspect before and after with the kit in Appendix A; check in the app with Appendix B.
- Original designs only: no vendor or product names in library names or decals, no logos or trade dress, real sizes from datasheets cited in each builder's docstring.
- Keep every file's line endings; never run ruff format on a whole file; every changed hunk traces to your package.
- Room files are pinned: re-pin only models you changed on purpose by regenerating room_level_sha256.json (sorted keys, indent 2). The legacy server-rack room file must never change.
- Don't change a schema, an API contract, a storage-spec field or an asset.extras key. If you think you need to, stop and tell the user.
- Run the checks in brief section 6 and report each as passed, failed or not run, with its command.
- Commit, push, open a pull request with the section 6 hand-off as its description, and send the user the before-and-after contact sheets.

Task (brief section 5, groups B and D: B1–B12 and D1; WP7 wiring for each)
Build:
- smart-key-cabinet-20, smart-key-cabinet-50, mechanical-key-cabinet-48;
- smart-asset-locker-12, laptop-charging-cart-16, esd-stackable-tote;
- esd-component-organizer, smd-reel-tower, rolling-hard-case;
- lithium-battery-safe-cabinet, esd-louvre-bin-wall, esd-garment-locker;
- co2-fire-extinguisher.
Use the keys, names, sizes, details, actuators and compartments in the tables.

1. smart-key-cabinet-20 matches the cabinet the Keys feature already integrates with (core/labs/features/keys/docs/locker-integration.md: the CK-GYC20 adapter).
   - Re-check the published spec before you build. The brief's figures: 673 × 622 × 230 mm (W × H × D), 1.2 mm steel, single door, 20 key positions with key bolts, 7-inch capacitive touchscreen, 13.56 MHz RFID reader. Sources: https://www.cykeo.com/14579.html and the CK-GYC20 spec download at https://www.cykeorfid.com/download-center/
   - Name it generically: "Smart key cabinet, 20 keys". No brand anywhere in the model or its decals.
   - Number the 20 compartments key_01…key_20 in the order the Keys feature numbers KeySlot.number (1–20), so a later package can light each slot from key state.
   - Each fob detaches upward (v2 detach, y, 0.06 m). The door hinge covers all slots.
2. Every container is a working container: parts with actuators about their real pivots, and honest compartments. Stay within 32 compartments and 32 actuators; never raise the limits.
3. Put the builders at the end of reference_models.py under "# Batch 4 B: containers and security storage", with their own tuple and one registry line.
4. Wiring (brief WP7):
   - category and station-type words, so "Key cabinet", "Key locker", "Smart locker", "Charging cart", "Tote", "Reel storage" and "Fire extinguisher" find the models, with tests;
   - category-typical sizes;
   - update docs/architecture.md;
   - in the PR, tell the user to re-run the seed.
5. Tests:
   - detailed and textured;
   - valid storage specs;
   - no vendor names;
   - test_storage_reference_models_have_articulated_nodes_and_valid_storage_spec covers the new containers.

Done when
- 13 models meet brief section 1.
- Contact sheets (closed, open=all, close-up) are in the PR.
- An app screenshot of the key cabinet open in the station inspector, with its 20 slots listed, is in the PR.
- All section 6 checks pass.
```

---

## P6: New rack accessories (WP6, 8 models)

```text
You are a senior 3D engineer on a lab DCIM product who knows 19-inch rack hardware. Your task is work package WP6 of the reference model quality pass: build 8 rack accessories and wire them into the app.

Rules
- Repositories: angustino88/lab-mango (backend, Django 5.2/DRF; 3D reference models are built in Python) and angustino88/beauty (frontend, React 19/three.js).
- Branch from main in each repository you change; use the branch name your session instructions give.
- Read first: AGENTS.md; the brief core/labs/features/visual_models/docs/reference-model-quality-pass.md (sections 0, 1, 2, 6, 7 and your package); docs/dcim/HANDOFF.md. If the brief is not on main, stop and tell the user to merge lab-mango#124.
- Follow the brief's section 1 bar and section 7 standard. Inspect before and after with the kit in Appendix A; check in the app with Appendix B.
- Original designs only: no vendor or product names in library names or decals, no logos or trade dress, real sizes from datasheets cited in each builder's docstring.
- Keep every file's line endings; never run ruff format on a whole file; every changed hunk traces to your package.
- Room files are pinned: re-pin only models you changed on purpose by regenerating room_level_sha256.json (sorted keys, indent 2). The legacy server-rack room file must never change.
- Don't change a schema, an API contract, a storage-spec field or an asset.extras key. If you think you need to, stop and tell the user.
- Run the checks in brief section 6 and report each as passed, failed or not run, with its command.
- Commit, push, open a pull request with the section 6 hand-off as its description, and send the user the before-and-after contact sheets.

Task (brief section 5, group C: C1–C8; WP7 wiring for each)
Build:
- wall-mount-rack-9u, two-post-relay-rack-45u;
- rack-cantilever-shelf-1u, rack-lockable-drawer-3u, rack-keyboard-drawer-1u;
- rack-vertical-pdu-0u, rack-cable-manager-1u, rack-fan-tray-1u.

1. Rack devices follow the RACK_DEVICES conventions:
   - a 482.6 mm flange at z = 0;
   - the body toward −Z;
   - height U × 44.45 − 0.8 mm;
   - units and depth recorded so the existing tests check them.
2. The two rack frames get a labmango_rack zone whose rail material spans it exactly, and join RACK_MODEL_KEYS in rack_models.py. Add them to test_small_racks_record_a_rack_zone_that_matches_their_rails.
3. The 0U PDU: 24 C13 and 4 C19 outlets at their true size and spacing, breakers, and a metering display decal at 2048. Lay the outlets out evenly, so a later package (D2) can record them as outlet anchors.
4. Drawers and shelves are working compartments with slide actuators. The keyboard drawer holds a keyboard and touchpad.
5. Builders go at the end of reference_models.py under "# Batch 4 C: rack accessories", with their own tuple and one registry line.
6. Wiring (brief WP7): category words ("Rack shelf", "Rack drawer", "PDU", "Cable manager", "Fan tray", "Wall cabinet", "Relay rack"), typical sizes, docs/architecture.md, and a reminder in the PR to re-seed.
7. Check in the app that each accessory mounts in a rack at the right U, on the right face, and that the 0U PDU mounts in the side channel.

Done when
- 8 models meet brief section 1.
- Contact sheets are in the PR.
- An app screenshot of a 42U rack in the rack inspector holding a shelf, a drawer, a keyboard drawer, a cable manager, a fan tray and a 0U PDU is in the PR.
- All section 6 checks pass.
```

---

## D1–D7: Design notes (one session each; no code)

Use this prompt for each design package. Change only the package line.

```text
You are a senior software architect on a lab DCIM product. Backend: angustino88/lab-mango (Django 5.2, DRF, PostgreSQL). Frontend: angustino88/beauty (React 19, TypeScript, three.js). Your task is a design note only: no production code.

Package: <D1, D2, D3, D4, D5, D6 or D7, from the brief's section 8 table>

1. Read:
   - AGENTS.md;
   - docs/ai-team/documentation-map.md, for where the note goes: the owning feature's docs/ folder, named after the topic;
   - docs/architecture/feature-template.md;
   - .github/instructions/write-safety.instructions.md and query-performance.instructions.md;
   - the brief core/labs/features/visual_models/docs/reference-model-quality-pass.md (section 8 and the parts it cites);
   - docs/dcim/HANDOFF.md;
   - issues https://github.com/angustino88/lab-mango/issues/113 and https://github.com/angustino88/lab-mango/issues/114.
   If the brief is not on main, stop and tell the user to merge lab-mango#124.
2. Inspect what exists before designing. Cite path:line for every field, model, endpoint and component you rely on. Say "not verified" for anything you could not check. Starting points:
   - D1: core/labs/models/resource/equipment/equipment.py (power_draw_w, weight_kg), equipment/queries/placements.py, core/labs/models/dcim_topology/models.py (watts, airflow_cfm), the product-model size fields (size_reference, dimensions_source).
   - D2: reference_models.py (Builder, asset.extras.labmango_rack as the existing extras contract), visual_models/validation.py, beauty CableTracingLayer.tsx.
   - D3: core/labs/models/keys/ (KeyLocker, KeySlot, KeyLockerDevice, KeySlotBinding), core/labs/features/keys/docs/spec.md (who may see what), keys/docs/locker-integration.md, the room mapping in resource_mappings, the smart-key-cabinet-20 compartments key_01…key_20.
   - D4: dcim_topology queries, equipment/tests/test_rack_mounting.py, Room.floor_load_kn_m2, beauty RackInspector.tsx.
   - D5: the mount_point proposal in docs/dcim/HANDOFF.md, telemetry and monitoring, the partitioned reading table and the rollup job.
   - D6: beauty's model picker and scene; whether VisualModelAsset has any thumbnail; how asset tags are stored on equipment.
   - D7: room-file accessor bounds and the validator; casters under rack plinths; instancing, merging and LOD in beauty's loaders; the pinned legacy server-rack sha256.
3. Write the note:
   - Problem: what the user can't do today.
   - Options: two or more, with cost and risk.
   - Recommendation.
   - Data model: fields, constraints in PostgreSQL, and changes to 0001_initial.py (the database is blank, per HANDOFF).
   - API: endpoints and payloads, following docs/api/*.
   - Permissions: object-scoped and deny-by-default. For D3, a member never sees who holds another member's key.
   - Write safety: the race guard for each write, and idempotency.
   - Query budget.
   - Frontend changes.
   - Migration and seed.
   - Tests.
   - Rollout.
   - Open questions for the user.
   - Mark it T2.
4. Commit the note on a branch and open a pull request titled "Design: <package>". In the PR, ask the user to approve or choose between the options. Don't write code until the user approves.

Done when the note is complete, every claim about the code has a path:line or "not verified", and the PR is open for the user's decision.
```

### D-build: implement an approved design

```text
You are a senior full-stack engineer on a lab DCIM product: angustino88/lab-mango (Django 5.2, DRF) and angustino88/beauty (React 19, three.js). Implement the approved design note <path to the note, and the PR that approved it>.

- Read AGENTS.md, the note, the brief core/labs/features/visual_models/docs/reference-model-quality-pass.md, and docs/dcim/HANDOFF.md.
- Build exactly what the note approved. If the code shows the note is wrong or incomplete, stop and tell the user before deviating.
- Backend:
  - schema changes go into core/labs/migrations/0001_initial.py;
  - constraints go in PostgreSQL;
  - every write names its race guard;
  - regenerate the OpenAPI with spectacular_modules;
  - tests for every acceptance criterion.
- Frontend:
  - edit src/shared/api/generated/api.ts by hand to match the OpenAPI; don't regenerate it;
  - npx tsc -b, npx eslint src/features/interactive-dashboard and npm test must pass;
  - check the feature in the real app with Playwright screenshots, using the e2e fixtures recipe in the brief's Appendix B.
- Report every check as passed, failed or not run, with its command. Commit, push, open pull requests in both repositories, and send the user the screenshots.
```

---

## PZ: Release check (last, alone)

```text
You are the release engineer for the reference model quality pass on a lab DCIM product: angustino88/lab-mango and angustino88/beauty. All package pull requests (P0–P6, and any approved D-builds) have merged into main.

1. From main, rebuild every reference model at both levels:
   - room_level_sha256.json matches;
   - every close-up file passes the Khronos validator (scripts/visual_models/export_reference_models.py, then validate_gltf.mjs);
   - every model meets the brief's section 1 bar. Use the stats script from Appendix A, step 4, to list any model under its triangle range or without a 2048 px close-up texture.
2. Run the full backend and frontend checks in brief section 6, and the Playwright suite (npx playwright test --trace off).
3. Run python manage.py seed_reference_models on a test database. Confirm the new models seed once and fill empty category defaults, and that existing assets upgrade in place.
4. Measure the 40-rack room budget from section 7: frame rate, triangles, draw calls and texture memory.
5. Render a catalogue contact sheet of every new and improved model. Save it as docs/screenshots/visual-models/quality-pass-catalogue.jpg (300 KiB or less) and link it from docs/architecture.md.
6. Open one pull request with the sheet, the doc link, and fixes for anything that failed (small fixes only). List bigger problems for the user instead of fixing them.

Report each check as passed, failed or not run, with its command, and send the user the catalogue sheet.
```
