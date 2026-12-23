# Design: site map and building view

- Tier: T2 (public API contract, database constraint) · Status: Draft, waits for the owner's approval · Date: 2026-12-23

## Problem and acceptance criteria
People reach a room in the 3D dashboard only from a flat list of rooms. They need to start from a world map, see which
site has a problem, and go building → floor → room.

1. The map shows every building with coordinates, coloured by the worst condition inside it.
2. A building without coordinates is listed, not hidden.
3. A building opens as a stack of floors with their rooms.
4. A Lab Coordinator or Administrator can add a building, place it and correct it; other people can only look.
5. Many buildings can be added and placed from the data workbook.

## Proposed behavior and invariants
- `Building` gets `latitude`, `longitude` (WGS 84, nullable) and `timezone` (IANA name, blank = not recorded).
- A position is whole or absent. `building_coordinates_valid` enforces that and the ranges in PostgreSQL.
- **Level** of a room = the worst stored telemetry level of the room *and everything located in it*. The room's own
  stored level judges averages, so one hot rack in a cool room would not show on the map. A building and a floor take
  the worst of their rooms. `unknown` when nothing in the room was heard for 15 minutes, so levels left behind by a
  stopped sweep do not look healthy.
- **Known limit:** telemetry locates equipment through its bench. Ingest refuses readings of equipment mounted directly
  in a rack or on a rack shelf (`target_not_located`), so they never reach the map. Meter the rack instead.
- **Racks** count while they are in service: planned and retired racks offer no space. The same racks give the total
  and the used units.
- **Floor** = read from `Room.floor` (free text) by `locations/rooms/floors.py`: `3`, `3F` and `Level 3` are one
  floor, `G` is 0, `B1` is -1. Text that names no storey keeps its own group, listed last. Nothing new is stored.
- **Rack units used** = distinct occupied units, so a device on a shelf counts once; 0U items take none.
- **Power usage percent** covers only rooms with both a reading and a rated capacity. `power_w` and
  `power_capacity_w` are the plain sums, so they may cover different rooms.
- Retired and deleted rooms are left out. Rooms without a building are not on the map; `dashboard/rooms` returns
  `building: null` for them, so a client can list them.

## Module ownership
`dashboard` adds up; every number comes from the owner's `public.py`: `locations` (rooms, stations, floors),
`equipment` and `benches` (rack units), `telemetry` (levels, current readings). `locations` owns the building write.

## API contract (additive, not breaking)
| Endpoint | Change |
|---|---|
| `GET /api/labs/dashboard/buildings` | New, paginated |
| `GET /api/labs/dashboard/buildings/{building_id}` | New, adds `floors[].rooms[]` |
| `GET /api/labs/dashboard/rooms` | Adds `building` and `floor_name` |
| `GET /api/labs/buildings`, `GET /api/labs/buildings/{building_id}` | Add `coordinates`, `timezone`, `created_at`, `updated_at` |
| `POST /api/labs/buildings` | New: `name` and `city_id`, optional `address`, `timezone`, `coordinates`. `201` with `Location`; `409` when the city already has a building with this name; `422` for an unknown city |
| `PATCH /api/labs/buildings/{building_id}` | New: the same fields, each optional |
| Data workbook, Buildings sheet (template 2.2) | Adds `Latitude`, `Longitude`, `Time Zone`; files made from template 2.1 still import. Update mode changes them and the address on an existing building |

`POST /api/labs/locations/reference-data/buildings` stays as it is: it has no position, and its flat record shape could
not carry `coordinates` as one object (request standard TYP-13). A new country or city is added through its existing
`reference-data` endpoint first; when the building is then refused, the new city stays and is offered next time.

| Write path | Race | Guard | Idempotency | Test |
|---|---|---|---|---|
| `create_building` | Two people add the same building, or the city is deleted meanwhile | `building_city_name_uniq`; the city row lock | A repeat is a `409` and writes nothing | `test_building_location.py` |
| `update_building` | Two people place one building | Row lock; `building_coordinates_valid`; the rooms of a building that changes city are locked in key order and get its city and country in the same transaction | Sets a target state; a repeat writes nothing | `test_building_location.py` |

Known gap: `Idempotency-Key` on this POST (WRT-8) has no shared mechanism yet (`docs/api/mechanisms.md`), and the gate
allows no local copy. The unique name keeps a retry from adding a second building; the client gets `409` instead of a
replay.

Known limits of the building writes:
- A room that is assigned to a building in the same moment as the building moves to another city can keep the old city.
  Choose the country and the city in the room form, together. Both are rare corrections.
- The error for an unknown city names the field `city_id[0]`: shared drift of command errors (rooms answer the same way),
  to be corrected in `drf_api_contracts`, not here.
- Names that differ only in capitals are two buildings to the API but one to the workbook, which then refuses the file.

Known gap: `If-Match` on PATCH (request standard WRT-9) has no shared mechanism yet (`docs/api/mechanisms.md`), so the
last writer wins between two people editing the same field. The client sends only the fields that were changed, and
every change is kept in `ResourceChangeLog` with its old and new values and its author.

## Read paths and query budget
| Endpoint | Query function | Budget | Page cap |
|---|---|---|---|
| List | `list_building_overviews` | 20 with the role check; 16 without readings of rooms and equipment | 100 buildings |
| Detail | `get_building_overview` | 18 with the role check; 14 likewise | One building, all its rooms |

The number of queries does not grow with the data; the rows do. `room_levels` and `current_conditions` read every
stored level and fresh reading of the lab, for one building too: the security review measured 60 ms at 5,000 targets
and 390 ms at 20,000. Beyond a few thousand targets, share one short cache between the readers.

## Authorization
Dashboard reads use `DASHBOARD_ACCESS` (every Labs role), like the room list and the room layout they lead to. The writes use
`BUILDING_ACCESS`: `reference_data.import`, the rule the location catalog import already has. Addresses and coordinates
therefore become visible to Lab Members.

## Migration, rollout, rollback
Folded into `0001_initial.py` (ADR 005, ADR 010): no database is deployed. A development database made before this change
must be recreated. Rollback is reverting the commit.

## Alternatives considered
- A `Floor` table: more correct, but needs a data clean-up and a management screen first. The derived number gives the
  same order today and can feed that table later.
- Coloring by the room's own stored level: one query less, but hides a single failing rack.
- PostGIS: no spatial query is needed for a few dozen points.

## Decisions of the owner (2026-12-23)
1. Lab Members may see building addresses and coordinates.
2. The last writer wins (no `If-Match`) until the shared mechanism exists.
3. No workspace holds data yet, so the schema change stays folded into `0001_initial.py`.
