# Feature Specification: Physical Locations — Rooms & Stations (`core/labs/features/locations`)

## 1. Domain Overview & Purpose
The Locations feature represents geographic and facility real-estate topology: countries, cities, buildings, rooms, room grid slots, physical workbench stations, and station slots.

---

## 2. Data Models & Database Invariants

### 2.1 Geographic Reference Hierarchy
- `Country`: `code` (unique, e.g. "DE", "VN"), `name`.
- `City`: `name` (unique).
- `Building`: `name` (unique).
- `PhysicalLocationNode` (Abstract): Common polymorphic tree attributes (`parent`, `country`, `city`, `building`, `floor`).

### 2.2 `core.labs.models.Room` & `RoomSlot`
- **`Room`** (inherits `ResourceModel` and `PhysicalLocationNode`):
  - `room_type`, `capacity`, `area_sqm`, `operating_hours`, `room_manager`.
  - `lifecycle_status`: `planned`, `in_service` (default), `retired` (terminal). `access_policy`: `open` (default), `restricted`.
  - Computed, never stored: `condition` (downtime windows), `availability`, `activity_status` (bench bookings at its
    stations). See `docs/proposals/resource-status-and-downtime.md`.
- **`RoomSlot`**: A grid cell inside a room (`row_index`, `col_index`, `slot_code`, `status`). `status` is `usable`
  (default), `blocked` or `retired`; `is_occupied` is computed from `Station.slot`. The API returns the stored state as `service_status`.

### 2.3 `core.labs.models.Station` & `StationSlot`
- **`Station`** (inherits `ResourceModel`):
  - `room` (FK `Room`, PROTECT).
  - `station_type` (FK `StationType`, PROTECT).
  - `lifecycle_status`, `access_policy`, and the computed fields as for rooms; availability also follows its room.
  - Rated limits: `max_power_w`, `max_load_kg`, `max_cooling_w`, `available_utilities`.
- **`StationSlot`**:
  - `station` (FK `Station`, PROTECT), `slot_number` (IntegerField).
  - `status`: `StationSlotStatus` (`in_service`, `out_of_service`, `retired`); "occupied" is computed from
    `Bench.station_slot`. The API returns `service_status` and `is_occupied`.
  - Invariant: `UniqueConstraint(fields=("station", "slot_number"))`.

---

## 3. Options Standard Compliance (ADR 002)
- `GET /api/labs/rooms/options`: Flat `{id, sku, name}` room dropdown selector. Large catalog (OPT-11): needs `q`,
  `building_id` or `city_id`, else 400 `invalid_query`; `include_ids` alone does not count.
- `GET /api/labs/stations/options`: Flat `{id, sku, name}` station dropdown selector. Large catalog: needs `q`,
  `room_id` or `station_type_id`.
- `GET /api/labs/cities/options` and `GET /api/labs/buildings/options`: large catalogs; cities need `q` or
  `country_id`, buildings `q` or `city_id`.
- `GET /api/labs/station-slots/options`: Flat `{id, sku, name}` slot dropdown selector.

---

## 4. API Endpoints & Transport Contracts

| Method & Path | View Class | Purpose & Contract |
|---|---|---|
| `GET /api/labs/rooms` | `RoomListCreateAPIView` | Paginated room inventory. |
| `POST /api/labs/rooms` | `RoomListCreateAPIView` | Create room; `lifecycle_status` defaults to `in_service`, first history record written in the same transaction. |
| `POST /api/labs/rooms/{id}/actions/change-lifecycle` | `RoomLifecycleAPIView` | Set `lifecycle_status` and/or `access_policy`; retiring needs every station retired and ends or cancels downtime. |
| `GET /api/labs/rooms/{id}` | `RoomDetailAPIView` | Room specs and contained stations. |
| `PATCH /api/labs/rooms/{id}` | `RoomDetailAPIView` | Update room attributes. |
| `GET /api/labs/rooms/options` | `RoomSelectAPIView` | Selector `{id, sku, name}`; needs `q`, `building_id` or `city_id`. |
| `GET /api/labs/rooms/status-summary` | `RoomStatusSummaryAPIView` | Counts by stored `lifecycle_status`. |
| `GET /api/labs/rooms/{room_id}/slots` | `RoomSlotListCreateAPIView` | Grid slots in room. |
| `GET /api/labs/rooms/{room_id}/history` | `RoomHistoryAPIView` | Lifecycle records (`status` holds the lifecycle; access changes in `metadata.access_policy`), newest first; each row has `actor` (`{id, username, display_name}`, null when unknown). Downtime history: `GET /api/labs/downtimes?resource_type=room&resource_id=`. |
| `GET` / `PUT` / `DELETE /api/labs/rooms/{room_id}/image` | `RoomImageAPIView` | Read, replace (multipart, one `file` part: JPEG/PNG/GIF/WebP, at most 5 MB) or remove the image; room reads return `image_url` (see `core/labs/features/base/docs/resource-images.md`). |
| `GET /api/labs/stations` | `StationListCreateAPIView` | Physical stations inventory. |
| `POST /api/labs/stations` | `StationListCreateAPIView` | Create physical station dock; `lifecycle_status` defaults to `in_service`, first history record written in the same transaction. |
| `POST /api/labs/stations/{id}/actions/change-lifecycle` | `StationLifecycleAPIView` | As for rooms; retiring needs every bench at the station retired. |
| `GET /api/labs/stations/{id}` | `StationDetailAPIView` | Station technical specifications and slots. |
| `PATCH /api/labs/stations/{id}` | `StationDetailAPIView` | Update station capacity ratings. |
| `GET /api/labs/stations/options` | `StationSelectAPIView` | Selector `{id, sku, name}`; needs `q`, `room_id` or `station_type_id`. |
| `GET /api/labs/stations/status-summary` | `StationStatusSummaryAPIView` | Counts by stored `lifecycle_status`. |
| `GET /api/labs/stations/{station_id}/slots` | `StationSlotListCreateAPIView` | Slots on station. |
| `GET /api/labs/stations/{station_id}/history` | `StationHistoryAPIView` | Lifecycle records as for rooms; each row has `actor` (`{id, username, display_name}`, null when unknown). |
| `GET` / `PUT` / `DELETE /api/labs/stations/{station_id}/image` | `StationImageAPIView` | As for rooms; station reads return `image_url`. |
| `POST /api/labs/buildings` | `BuildingListAPIView` | Add a building with its city, address, time zone and `coordinates`; needs `reference_data.import`. |
| `PATCH /api/labs/buildings/{building_id}` | `BuildingDetailAPIView` | Correct a building (`name`, `city_id`, `address`, `timezone`, `coordinates`); needs `reference_data.import`, like the catalog import. Read by the [site map](../../dashboard/docs/site-map.md). |
| `GET /api/labs/station-slots/options` | `StationSlotSelectAPIView` | Selector `{id, sku, name}`. |

## Rack stations

- A station type has a `kind` (`rack`, `table`, `cabinet`, `shelf`, `generic`) and, for racks only, a
  `default_rack_units`. A new type without a kind gets both from its name ("42U Test Rack" → `rack`, 42).
  A type created outside the API (admin, fixtures) keeps `generic` until its kind is set.
- A station created with, or moved to, a rack type and no `rack_units` takes the type's height. A set height is
  never replaced, and it never shrinks below mounted equipment or rack shelves.
- A bench at a rack station can be a rack shelf: `rack_unit`, `rack_unit_height` and `rack_face`, set together.
  It must fit inside `rack_units` and must not overlap mounted equipment (checked under the station lock) or
  another shelf (`bench_rack_no_overlap` exclusion constraint). Moving the bench to another station clears it.
  Equipment on the shelf already counts toward the station's power and load; the shelf's units count in
  `rack_units_used` of the mapping payload.
- Mounted equipment (`PUT /equipment/{id}/placement` with `rack_unit`, `rack_unit_height`, `rack_face`) also takes
  mount details: `mount_type` (`rails` by default, `shelf`, `ears`, `zero_u`), `zero_u_side` (`left` or `right`,
  required for `zero_u` only), `depth_mm` (from the mounting face) and `shelf_offset_mm` (`shelf` only). They are
  stored on the placement, because the same unit can sit differently in different racks.
  - Units on the same face never share a rack unit (`equipment_placement_rack_no_overlap`, now per face).
  - Units on opposite faces may share one only when the rack's `depth_mm` and both unit depths are known and
    `depth + shelf offset` of both fit in the usable depth: rack depth minus 120 mm for posts, doors and cables.
    Checked under the station lock. A single unit deeper than the usable depth is refused.
  - A `zero_u` unit sits in a side channel along the rack: it uses no rack units, is not blocked by shelves, and
    two never overlap in the same channel (`equipment_placement_zero_u_no_overlap`).
  - The mapping payload's `stations[].rack[]` carries `mount_type`, `zero_u_side`, `depth_mm`, `shelf_offset_mm`
    and `visual_model_id` (equipment, then product model, then category; the asset is in `visual_models` on a room
    read). `rack_units_used` counts each unit once, whatever its faces, and leaves out 0U units.
- Placement review adds `rack_without_units` and `rack_model_not_rack`. Choosing a built-in non-rack model for a
  rack type or rack station is saved, and the selection response carries a `warnings` entry.

### Repairing existing rack stations

```
python manage.py audit_rack_stations --place-shelves          # list only, changes nothing
python manage.py audit_rack_stations --fix --place-shelves    # repair
```

`--fix` sets the rack height from the type (or `--units N`), shows the sized rack shell that matches the
station's width, depth and units (run `seed_reference_models` first), and gives each bench with no position the
lowest free units as a shelf (`--shelf-units`, default 2). A rack-mountable device can instead be mounted at a U
position from the rack inspector.

## Room geometry, floor tiles and floor load

`Room.geometry`, `Room.floor_tiles` and `Room.floor_load_kn_m2` describe the room for the 3D data hall. Both JSON
fields are optional (`{}` = not recorded) and normalized on write by `rooms/geometry.py`:

- `geometry` (schema 1): `walls` from `[x_mm, y_mm]` to `[x_mm, y_mm]` in the room frame (the same frame as slot
  `x_mm`/`y_mm`), `thickness_mm` (default 200) and `openings` (`door`, `double_door`, `window`) at `offset_mm`
  along the wall with `width_mm`, `sill_mm` and `height_mm` (defaults: door 0 / 2100 mm, window 900 / 1200 mm).
  Openings must fit their wall and not overlap. `columns` at `x_mm`/`y_mm` with `width_mm`/`depth_mm`.
- `floor_tiles` (schema 1): `tile_mm` (500, 600 or 610) and the tiles that are not plain solid tiles by `col`/`row`:
  `perforated` and `grate` with `open_percent` (defaults 25 and 56), and `cutout`. Solid tiles are dropped.
- The ceiling is `usable_height_m`.

The room mapping and the dashboard layout send all four on each room.

DCIM nodes take an optional `visual_model_id`; the topology read sends those models in `visual_models`. New node
kinds: `in_row_cooler`, `rear_door_hx`, `fire_panel`, `leak_sensor`.
