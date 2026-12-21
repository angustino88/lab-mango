# DCIM backend work: handoff for the next session

Branch `claude/sleepy-planck-6eu46d`. PR: https://github.com/angustino88/lab-mango/pull/110.
Frontend PR: https://github.com/angustino88/beauty/pull/91 (its `docs/dcim/HANDOFF.md` has the full status, all four prompts
and the design images).

## Sources

- Prompts: `docs/dcim/prompts/dcim-hires-models-prompt.md`, `docs/dcim/prompts/dcim-rack-station-fix-prompt.md`.
- Missing API fields asked for by the frontend: `docs/dcim-api-requests.md` in beauty, and
  https://github.com/angustino88/lab-mango/issues/114.

## Status

- Rack stations (kind, default units, rack shelves, audit command): done.
- 22 embedded lab models and 5 rack devices (`EMBEDDED_BATCH_3` in `reference_models/registry.py`): done.
- Hi-res phase 1 (room and close-up levels, `detail_file`, `detail_url`, export script): done.
- Rack items: mount type (rails, shelf, ears, 0U), 0U side, depth and shelf offset on the placement, the
  opposite-face depth rule, and each rack item's `visual_model_id` in the room read: done.
- Hi-res phases 2–5 (https://github.com/angustino88/lab-mango/issues/113), close-up level only:
  - Phase 2: tiling normal, occlusion and roughness maps for five finishes (`surface_maps.py`), with UVs and
    tangents, on 28 plain materials; glass, LEDs, screens and PCBs stay smooth.
  - Phase 3: rack shells get EIA square holes and cage nuts on all four rails, hinge knuckles, one ventilation
    bar per unit on each door, a cylinder lock with keyway, side-panel pulls and latches, and two roof cable
    entries with brush strips.
  - Phase 4: rack devices get captive thumbscrews in the ears, lid screws and a rear earthing stud.
  - Phase 5: facility modules get captive screws; doored facility cabinets get hinges and a cylinder lock.
  - Close-up files pass the Khronos glTF validator with no errors or warnings (bounds are the stored float32
    values; tangents are written).
  - Every room file is pinned in `tests/room_level_sha256.json`: `test_room_files_keep_their_bytes` fails if
    a Builder change touches the room level.
  - Contact sheet: `docs/screenshots/visual-models/hires-close-up-finish-and-hardware.jpg`.
- storage_spec v2: `detach` actuators (rack side panels), `snap_deg` and `requires`; rack shells write v2.
- Room fields (https://github.com/angustino88/lab-mango/issues/114):
  - `Room.geometry` (walls with door and window openings, columns) and `Room.floor_tiles` (perforated, grate,
    cut-out), validated in `features/locations/rooms/geometry.py`; `Room.floor_load_kn_m2`. All in the room
    API and the mapping (`usable_height_m` too).
  - DCIM node kinds `in_row_cooler`, `rear_door_hx`, `fire_panel`, `leak_sensor`; `visual_model` on nodes, and
    the topology sends `visual_models`. In-row and rear-door coolers count in the thermal summary.
  - `RoomSlot.reserved_for` (team or project label, not a user) and `reserved_until_date`, with
    `POST /rooms/{id}/slots/{slot_id}/actions/reserve` and `.../actions/release`, in the slot list and the
    mapping.
  - Telemetry history needed no change: `GET /telemetry/targets/room/{id}/history` serves the 24 h replay.
- Still open in #114 (each needs a design decision before code):
  - Sensors at three heights and measured power per feed: proposal is a `mount_point` on
    `ChannelTargetBinding` (`inlet_top`, `inlet_middle`, `inlet_bottom`, `outlet`, `feed_a`, `feed_b`), copied
    into `TelemetryLatest` and the rollups at ingest and grouped by it in the room scene. Touches the
    partitioned reading table and the rollup job.
  - Perimeter cooling model (supply plenum, return path) for the airflow overlay.
- Still open in #113:
  - Phase 6 (lab instruments, benches, storage) gets the phase 2 finish only; no new hardware yet.
  - High-resolution decals and fonts: decals are still drawn at one size for both levels.
  - Casters and levelling feet on rack shells: they would sit below the plinth and change the room outline.
  - Room files fail the validator on accessor bounds (rounded to 6 decimals). Fixing it changes every room
    file's bytes, the pinned legacy `server-rack` included, so it needs a decision.
  - Some decals print vendor names (Vector, Lauterbach, Segger, Keysight, Saleae, in `textures.py`), against
    the rule below. They predate this branch.

## Decisions to keep

- The database is blank: schema changes go into `core/labs/migrations/0001_initial.py`, not a new migration. Still a T2
  change (design note and human approval before merge).
- The legacy `server-rack` GLB must stay byte-identical (sha256 `c59813ba…8bdb842`). The `room` level must keep
  building today's bytes; check every model's sha256 before and after a Builder change.
- Keep the rack contract: `asset.extras.labmango_rack` (`schema_version`, `units`, `u_bottom_m`, `u_top_m`).
- Original designs only: no vendor names, logos or trademarks.
- Reference models are built in Python (Builder and Pillow), deterministic, under 512 KB in `room`;
  `detail` at most 40,000 triangles and 2 MB.

## How to check

```bash
service postgresql start
uv run --frozen pytest core/labs/features/visual_models core/labs/features/locations -q -p no:cacheprovider
uv run --frozen ruff check <changed files> && uv run --frozen ruff format <changed files>
uv run --frozen python manage.py makemigrations --check --dry-run
uv run --frozen python manage.py spectacular_modules --output-dir openapi --check --settings=config.settings.test
```

The database, Celery and Django settings come from environment variables (`DATABASE_URL`,
`CELERY_BROKER_URL`, `DJANGO_SECRET_KEY`, `DJANGO_SETTINGS_MODULE`). Tests that need Redis fail in a
container without it.

After changing a serializer, regenerate OpenAPI with `uv run python manage.py spectacular_modules --output-dir openapi`.

Visual review of models:

```bash
uv run python scripts/visual_models/export_reference_models.py --output-dir /tmp/models --only server-rack,oscilloscope
```

Serve the folder and open `index.html` (room and close-up side by side). Contact sheets for PRs go in
`docs/screenshots/visual-models/`.

glTF validation (Khronos validator, needs Node):

```bash
npm install --no-save gltf-validator@2
node scripts/visual_models/validate_gltf.mjs /tmp/models/glb
```
