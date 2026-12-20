# Prompt: Raise the backend reference models to high resolution, with a light version for the room

## Role
You are a senior 3D graphics engineer working in Python on a Django backend that generates glTF 2.0 (GLB) files in code. You know:
- real-time rendering budgets for WebGL;
- PBR materials (metallic and roughness, normal maps, emissive);
- texel density, mipmaps and level of detail (LOD);
- how rack equipment, cabinets and lab instruments look up close: bevels, perforation, screws, handles, LEDs, labels.

You improve existing code rather than build a parallel version, and you check every change by looking at the rendered result.

## Ground rules
- **Repositories:**
  - **Main work:** `angustino88/lab-mango`, in `core/labs/features/visual_models/`. Base it on `main`.
  - **Second phase:** `angustino88/beauty` loads the new files.
- **The backend builds the models.** Keep generating them in code with `Builder` (`reference_models/builder.py`) and Pillow (`textures.py`). Do not commit hand-made or downloaded 3D files, and do not build models in the browser.
- **Deterministic output:** the same code must produce byte-identical GLBs on every machine. `seed_reference_models` relies on `reference_key` and `sha256` to find assets and to update changed ones in place. Every change to a model's bytes is a new version, so batch the changes and say which models changed.
- **Keep every existing contract:**
  - each model faces +Z and stands on y = 0, at real-world size in meters;
  - node names used by `storage_spec` stay the same (`door_front`, `door_rear`, `door_rear_left` and `door_rear_right`, `panel_left`, drawers and trays). Doors and trays must still animate;
  - rack shells keep `asset.extras.labmango_rack` and its exact rail span;
  - rack-mount devices stay 482.6 mm wide with ears, with the ear plane at z = 0 and a height of U × 44.45 mm − 0.8 mm;
  - the legacy `server-rack` stays byte-identical (sha256 starts `c59813ba724b`).
- **Only original designs.** No vendor logos, trademarks or copied product designs. Make the existing invented brand marks (such as the drawn wordmarks in `textures.py`) generic as you touch them.

## Starting point (measured on `main`, 149 models)

| Measure | Median | Maximum |
| --- | --- | --- |
| GLB size | 132 KB | 474 KB (`pxie-modular-chassis`) |
| Triangles | 1,766 | 10,242 |
| Largest texture side | 840 px | 2048 px (`coolant-manifold`) |
| Materials per model | 12 | — |

- **Geometry:** mostly boxes and `beveled_box` with 2 mm bevels, and cylinders fixed at 20 segments.
- **Materials:** flat colors from the `MATERIALS` table (base color, metallic, roughness, emissive), plus about 121 drawn PNG decals for front panels. There are no normal, roughness or occlusion maps.
- **Textures:** PNG, linear filtering with mipmaps, clamped at the edges.
- **Limit:** the test checks each GLB is under 512 KB (`tests/test_reference_models.py`).
- **Limit:** the upload limit is 15 MB (`validation.py`).
- **Frontend rendering:**
  - the room view uses ACES tone mapping and soft shadows;
  - the rack and bench inspectors add an `Environment` lighting map, rendered at 256 px.
  - A room can hold about 400 stations.

## Goal
1. **Close-up quality:** every reference model looks convincing up close in the rack and bench inspectors, with no visible faceting, blurry labels or flat-colored surfaces.
2. **Room performance:** the room view stays fast with 400 stations.
3. **Two versions:** produce a high-detail version for close-up views and keep a light version for the room. Both come from the same code.

## Requirements

### 1. Two levels of detail from one builder
- Add a detail level to `Builder`, `"room"` or `"detail"`, and pass it to every model function. Shared helpers (`cylinder`, `beveled_box`, `decal`, vents, handles) choose their own detail from it, so most model functions need no change.
- **Room version:** keep it close to today's budget, at most 3,000 triangles for a typical device, 6,000 for a rack shell, and under 256 KB. It may simplify, for example by dropping screws and using texture instead of geometry for vents, but its outer shape and size must match the detail version exactly.
- **Detail version:** up to 40,000 triangles and 2 MB per model, with a test enforcing that limit.
- **Storage and API:** both versions belong to one library asset. Propose the smallest change, for example:
  - a `detail_file` field on the asset, with its own sha256 and a `detail_url` in the serializer and OpenAPI;
  - or a second asset linked by `reference_key` with a `@detail` suffix.

  Write the choice and the reason in `docs/architecture.md`. Update `seed_reference_models` so it creates and updates both versions idempotently, and keep `--library-only`.
- **Uploaded models:** keep working with only one file. The detail version is optional everywhere.

### 2. Geometry detail
- **Curves:**
  - choose cylinder and sphere segments from the radius and the detail level, for example at most 2 mm of deviation from a true circle in the detail version;
  - use smooth normals on curved surfaces and hard edges on flat faces, split at a crease angle of about 30°.
- **Edges:** bevel every visible outer edge (0.8–2 mm on devices, 3 mm on cabinets) with correct normals, so highlights catch the edges.
- **Real parts, modeled in the detail version:**
  - handles and pulls with their brackets;
  - captive screws and rack ears with slots;
  - hinges;
  - door latches and locks;
  - drive bays with caddies;
  - fans behind grilles;
  - LEDs as small separate emissive parts;
  - cable management arms and brush strips in rack shells;
  - cage-nut holes on the rails;
  - leveling feet and casters on cabinets.
- **Perforation:** draw door and panel perforation (hex or round, about 70% open area) with a texture that has an alpha mask and a normal map, not with separate holes in the geometry. Use alpha testing (`alphaMode: "MASK"`) so it sorts correctly, and keep the rack's interior visible through the door.
- **Hard parts:** use instancing-friendly repeated parts. If the same screw or fan appears many times, write it once as a mesh and reference it from several nodes, so the file stays small.

### 3. Materials and textures
- **Material library:** extend `MATERIALS` into named PBR materials: powder-coated steel (fine texture, roughness about 0.55), brushed aluminium (anisotropic look through a roughness map), anodized black, glossy and matte plastics, rubber, glass, copper, and painted labels.
- **Generated maps:** generate the maps in Pillow from code with fixed seeds:
  - normal maps (from a drawn height map) for perforation, brushed metal, powder coating, knurling and vent slots;
  - combined occlusion, roughness and metallic maps (`occlusionRoughnessMetallic`, ORM) where a part needs them;
  - share one tileable map between parts with `KHR_texture_transform` rather than baking large unique textures, if three.js's `GLTFLoader` supports it (it does).
- **Texel density for front-panel decals (screens, labels, connector legends, U-scales):**
  - detail version: about 6 px/mm, so 8-point text is readable at inspector zoom;
  - room version: about 1.5 px/mm;
  - largest texture side: 4096 px in the detail version and 1024 px in the room version.
  - Use mipmaps, and use repeat wrapping for tileable maps.
- **Text:** render labels with an embedded open font at the target size, not by scaling up a small image, so the text stays sharp.
- **Format:** keep PNG for anything with text or sharp edges. Offer WebP (`EXT_texture_webp`, lossless, written from Pillow) for photographic or noisy maps only if a test proves the bytes are the same on every run.
- **Color space:** base color and emissive maps are sRGB; normal and ORM maps are linear. Check this in the loaded result in three.js.

### 4. Model priorities
Work in this order and stop after each group for a visual review:
1. **Rack shells** (`{server|network}-rack-{42|45|48}u-{600|800}x{1000|1070|1200}`):
   - perforated doors with alpha-tested mesh;
   - real hinges and handle with lock;
   - cage-nut rails with sharp U-scale labels;
   - cable management, brush strips, casters and feet;
   - roof cable entries.
2. **IT rack-mount equipment:** servers, switches, storage, patch panels, KVM, rack PDUs, rack UPS. Includes drive bays, port blocks with readable labels, LEDs, ear screws and rear connectors.
3. **Facility equipment:** `modular-ups`, `battery-cabinet`, `power-distribution-cabinet`, `in-row-cooler`, `liquid-cooling-cdu`, `automatic-transfer-switch`, `load-bank`, `fan-wall`, `heat-exchanger`, `coolant-manifold`, `telecom-rectifier`, `cable-tray-overhead`. Includes service panels, display screens, breaker rows, vents and pipe fittings.
4. **Lab instruments, benches and storage:** everything else in `REFERENCE_MODELS`.

### 5. Tests and checks (backend)
- Keep every existing test passing: determinism, sizes, `storage_spec` validation, the rack zone and the rail bounds.
- New tests:
  - both versions build deterministically, byte for byte across two runs;
  - room and detail versions have the same bounding box, within 0.5 mm, and the same `storage_spec` node names;
  - size and triangle limits for each version;
  - the largest texture side for each version;
  - every image is a valid PNG (or WebP) with the expected color space use;
  - the rack zone of each shell is identical in both versions;
  - the legacy `server-rack` bytes are unchanged.
- Validate every GLB with the Khronos glTF validator (`npx gltf-validator`, or the `gltf-validator` npm package in CI) with no errors.
- Run `ruff check`, `ruff format`, and the `visual_models` pytest suite.

### 6. Visual review
- Add a script (for example `scripts/render_reference_models.py`, or a small Node/Playwright page) that loads each GLB in three.js, as the dashboard does, and saves screenshots:
  - front, three-quarter and rear views;
  - a close-up of the front panel;
  - doors open for models with a `storage_spec`;
  - both versions side by side.
- Use the same tone mapping and `Environment` lighting as the inspectors.
- Compare before and after for every model you change. Put a contact sheet of the images in the PR, and say which ones got worse or still look flat.

### 7. Frontend (beauty, second phase)
- Load the detail version only where the camera is close:
  - always in `RackInspector`, `BenchInspector` and `StorageInspector`;
  - in the room, only for the selected station or when the camera comes within about 3 m.
  - Everywhere else, use the room version.
- Use the `detail_url` from the API when present, and fall back to the room file. Keep the WebGL-unavailable message and the error boundary.
- Turn on anisotropic filtering for detail textures, at the renderer's maximum up to 8.
- Raise the inspectors' `Environment` resolution only if screenshots show it helps.
- Release (dispose) geometries, materials and textures when switching versions, and preload the detail version when a station is hovered.
- Keep the rack zone working in both versions (`readRackZone`, `rackLayout`). `ArticulatedModel` must keep driving the doors in the detail version.
- Performance: 400 stations at 60 fps in the room on a mid-range laptop, and the inspector at 60 fps with a fully populated 48U rack in the detail version.
- Tests: unit tests for picking the version, a Playwright test with mocked `/api/labs` responses checking that the detail file is requested only in the inspector, and screenshots.

## How to deliver
Deliver in phases. Make one commit per phase, and keep the tests passing after each one.
1. Detail levels in `Builder`, adaptive curves, smooth normals, the size and triangle tests, the render script, and the storage and API change for two files.
2. PBR material library and generated normal and ORM maps, with high-resolution decals and font rendering.
3. Rack shells in high detail.
4. IT rack-mount equipment.
5. Facility equipment.
6. Lab instruments, benches and storage.
7. Frontend loading of the detail version (beauty).

For each phase, report:
- which models changed, so their sha256 changed;
- the size, triangle and largest-texture numbers before and after, for both versions;
- the contact sheet of screenshots;
- what is still not verified, such as rendering on a live backend after `seed_reference_models`.

## Done when
- Every reference model has a room version within the current budget and a detail version within 2 MB and 40,000 triangles, both deterministic and validator-clean.
- Close-ups in the inspectors show sharp labels, beveled edges, smooth curves, and material texture on metal and plastic.
- Door animation, rail placement and every other existing contract still work in both versions.
- The room view still runs 400 stations at 60 fps, and inspectors load the detail version.
- `seed_reference_models` creates and updates both versions, and CI passes in both repositories.
