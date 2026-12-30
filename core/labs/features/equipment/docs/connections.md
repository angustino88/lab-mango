# Design: What is connected to what on a bench

- Tier: T2 (new tables and migrations, public API contract, shared placement commands)
- Status: Approved by the repository owner (2026-12-26) with the three [decisions](#decisions-of-the-owner) below. The
  backend is built; the frontend follows. The owner approves the change itself before merge.
- Scope: `core/labs/features/{equipment,benches}`, `core/labs/models/resource/{equipment,bench}`, and a "Connections"
  tab in the frontend.

## Problem

The system knows which units stand on a bench, but not how they are connected: which debugger is on which ECU, which
PC drives that debugger, which power supply feeds the ECU. Nobody can see whether a set-up is complete, or what else
stops working when a unit is taken away.

## Verified facts before this change

| Fact | Where |
|---|---|
| A unit has at most one active place: a bench, a station, a room or a note | `one_active_bench_per_equipment`, `equipment_placement_one_target` in `models/resource/equipment/assignment.py` |
| Every way a unit leaves its place ends in `close_placement` | `equipment/application/_placement.py`; callers in `place_equipment`, `unassign_equipment`, `change_state`, `delete_equipment` |
| Deleting a bench, station or room closes placements **without** locking `Equipment` | `close_placements_for_location` in `place_equipment.py` |
| Setup templates list the units a bench needs, and can be checked against a bench | `BenchSetupTemplate`, `queries/setup_templates.py` |
| A bench does not record which template it is meant to follow | no such field on `Bench` |
| A normal delete is refused for a unit on a bench, but not for one at a station or in a room | `delete_equipment`, `_ensure_no_live_dependents` in `application/delete_equipment.py` |
| Saving a template deletes its lines and writes them again, so line ids change | `_write_items` in `application/setup_templates.py` |
| DCIM links join racks and facility nodes, not equipment | `models/dcim_topology/models.py` |

## Decision

1. A **connection** joins two units of equipment: from, to and type. It does not store a bench.
2. A bench shows every connection with **at least one end on it**. A unit that stands elsewhere is shown with its
   place, for example "PSU-005, on BN-002". So one PC or power supply can serve several benches without a second
   record of where it is.
3. A template can also list the **connections** it needs, and a bench can say which template it follows. The check
   then reports each needed connection as present or missing.

| Alternative | Why not |
|---|---|
| Store the bench on the connection | Wrong for a shared unit, and wrong again after every move |
| Place a shared unit on several benches | Breaks the one-place rule that bookings, audits and the 3D view rely on |
| Reuse DCIM links | They need a room, a route and rack or node ends; a debugger has none of these |
| Record every port of every unit | Much more data to enter. An optional port text covers today's need |

## Model

```mermaid
erDiagram
    Equipment ||--o{ EquipmentConnection : "from"
    Equipment ||--o{ EquipmentConnection : "to"
    BenchSetupTemplate ||--o{ BenchSetupTemplateItem : lists
    BenchSetupTemplateItem ||--o{ BenchSetupTemplateConnection : "from / to"
    BenchSetupTemplate |o--o{ Bench : "is followed by"
```

**`EquipmentConnection`** (owned by `equipment`)

| Field | Notes |
|---|---|
| `source`, `target` | `Equipment`, `PROTECT`. Power: supply to consumer. Data: host to device (PC to debugger to ECU). Video and signals: the unit that sends to the unit that receives (camera to ECU). Wi-Fi and Bluetooth: access point or host to device. Ground: the unit that offers the earth point to the unit it grounds. A single wire: the unit that drives it to the other |
| `connection_type` | `power` (DC), `ac_power` (AC, such as a mains cable), `wire` (a single wire), `ground` (earth); `usb`, `debug` (JTAG/SWD), `serial`; `can`, `lin`, `flexray`, `ethernet_t1` (automotive, 100/1000BASE-T1); `ethernet`, `fiber`, `wifi`, `bluetooth`; `video` (HDMI, DisplayPort), `camera_link` (GMSL, FPD-Link); `measurement`, `digital_io`, `trigger` (sync), `rf` (coax, antenna); `other` |
| `source_port`, `target_port`, `cable_label`, `note` | Optional text |
| `connected_at`, `disconnected_at` | Ended connections stay as history |
| `end_reason` | `removed`, `unit_moved`, `unit_gone` |
| created and modified by | `UserStampedModel` |

Enforced by PostgreSQL:

- the two ends differ; the type and end reason are known values; the end is not before the start; an end reason is
  set exactly when the connection has ended;
- one active connection per (source, target, type, source port, target port). Two outputs of one supply to the same
  ECU are therefore two connections with different ports.

The unique index serves lookups of active rows by `source`; a partial index on `target` serves the other direction.

**`BenchSetupTemplateConnection`**: from line, to line, type, optional flag; unique per (from, to, type), and the two
lines differ. It has no template column: the lines name the template, and a second copy could disagree with them. That
both lines belong to one template is kept by the save command, which writes lines and connections together under the
template's row lock. A template has at most 40 connections.
**`Bench.setup_template`**: nullable, `SET_NULL`.

All three are additive and need no backfill. They are part of `labs.0001_initial` (ADR 005: one initial migration, no
deployed database), so a database that applied an earlier version of that file must be dropped and recreated.

## Rules

1. **Creating.** Both units are active, at least one stands on a bench, and the other on a bench, at a station or in a
   room. The same request twice returns the existing connection (`201`, same body). The same units, type and ports with
   another label or note is a conflict (`409 equipment_already_connected`), because the new text would be lost. The
   same pair and type in the opposite direction is a conflict (`409 equipment_connection_reversed`).
2. **Moving.** When a unit leaves its place (another bench, a store, a loan, retired, lost), its active
   connections end in the same transaction, with the reason. A change within the same place (position on the bench,
   rack unit in the same rack, the note of a unit that stands directly in a room) keeps them. Another station in the
   same room is another place. Moving a whole bench or station moves no unit off its place, so it keeps them too. The frontend names the connections before the user confirms the move.
3. **Deleting.** A normal delete is refused while a unit has an active connection. Today only a bench, a loan, a
   license seat or a booking stops it, so a shared supply in a rack could be deleted while an ECU depends on it. A
   forced delete ends the connections and counts them in its result (`released.connections`). A forced delete of a bench,
   station or room writes the count to the change log only; its response is unchanged. History keeps naming a deleted
   unit.
4. **Not mixed with other states.** A connection says nothing about lifecycle, condition, booking or activity, and
   never blocks a booking.

### Race guards

| Write | Guard |
|---|---|
| Create | Lock both `Equipment` rows in `pk` order, then both active placements in `pk` order, check, insert. The unique constraint is the last guard |
| End, by a user | Lock the connection row; ending an ended connection changes nothing |
| End, by a move | The caller holds `Equipment` and its placement, then locks the connections in `pk` order |
| End, by a batch loan or hand-over | Holds all `Equipment` rows, locks all their placements before it checks the units, then all their connections before it closes the placements; each in `pk` order |
| Follow a template | Lock the template row when the bench starts to follow it, so it cannot be deleted meanwhile |
| End, by deleting a bench, station or room | It locks placements only, all of them first, then the connections in `pk` order. Creating also locks placements, so no connection can appear on a place that is being deleted |

Lock order everywhere: `Equipment`, target place, placements, connections.

## Check of a bench against its template

For each needed connection, look at the units that fill the "to" line on this bench. The connection is `present` when
each of them has an active connection of that type from a unit that matches the "from" line, wherever that unit
stands; otherwise it is `missing` and names the units without one. When no unit fills the "to" line, it is
`not_checked`: the missing unit is already reported by its own line.

A unit that stands elsewhere but feeds or drives a unit on this bench also counts for its own template line, directly
or through other units (PC to debugger to ECU, up to 4 steps). Without this, a shared PC would be reported as missing.
The other direction does not count: a unit elsewhere that this bench only feeds belongs to its own bench, and must not
complete two benches. So record a shared switch or hub as the source of its connection to the bench's unit.

Of two units on the bench that fit a line, a connected one is taken first. A unit that already serves the bench is not
offered again as available.

Optional connections never make a bench incomplete. `is_ready` keeps its meaning (units). A new `is_connected` covers
connections: every required connection is `present`; one that is `not_checked` counts as not connected unless its "to"
line is optional. Without a bench it is `null`.

## API (all additive)

Permission for all of them: `lab_operations.manage`, as for benches and mapping today.

| Operation | Purpose |
|---|---|
| `GET /api/labs/benches/{id}/connections` | Units and active connections for the diagram; at most 200, with `is_truncated` |
| `GET /api/labs/equipment/{id}/connections` | One unit's connections; ended ones on request; paged |
| `POST /api/labs/equipment-connections` | Create |
| `GET /api/labs/equipment-connections/{id}` | One connection, active or ended (the `Location` of a create) |
| `PATCH /api/labs/equipment-connections/{id}` | Ports, cable label, note. Changing an end or the type is a new connection |
| `POST /api/labs/equipment-connections/{id}/actions/disconnect` | End it; repeating it is safe |
| `bench-setup-templates` (existing) | Gains an optional `connections` list that refers to lines by position, because line ids change on save |
| `bench-setup-templates/{id}/check` (existing) | Gains `connections` and `is_connected` |
| Bench read and write (existing) | Gain `setup_template` and `setup_template_id` |

`docs/api/mechanisms.md` lists the shared `Idempotency-Key` and `If-Match` mechanisms as **missing**. Creating and
ending are safe to repeat by natural key and need neither. `PATCH` is last write wins; that is a known gap for the owner
to accept. See [Standards preflight](#standards-preflight).

An older client that saves a template without `connections` would lose them, because lines are rewritten. So leaving
the field out keeps each connection whose two lines are unchanged, and refuses the save when it cannot tell.

Connections can also be imported and exported with the data workbook, by Labs administrators:
[workbook import, section 9](../../workbook_import/docs/spec.md).

## Frontend

- **Bench, "Connections" tab**: diagram and list, add, edit, disconnect, and the check. Units from elsewhere have a
  dashed outline and their place.
- **Unit details, "Connections" tab**: the same information for one unit, and which benches depend on it.
- **Moving a unit**: names the connections that will end.
- **Setup templates**: a screen to edit them. There is none today.

## Delivery

| Step | Content | Can be used on its own |
|---|---|---|
| 1 | Connections: model, API, moves, bench and unit tabs | yes |
| 2 | Template connections, template per bench, check, template screen | needs step 1 |

Both backend steps are built. Backend first in each step. Rollback: revert the frontend, then the backend. The new tables can stay empty; dropping
them loses the recorded connections.

Tests: every constraint; create against a concurrent move and a concurrent bench deletion; both
directions; each way a unit leaves its place; a shared supply seen from both benches; a query budget for a bench with
30 units; `403` for a member.

## Risks

- **Records go stale** when people re-plug without telling the system. Ending on a move removes the worst cases. An
  audit could later ask to confirm connections.
- **Moves now write more rows** and touch commands that much else uses. This is the riskiest part and gets the
  concurrency tests.
- **Label edits** keep only who changed them last, not the old text (SEC-14). A known gap for the owner to accept, with
  last write wins.
- **Free-text ports** are not checked against each other: two cables can name the same port.
- **Shared sources can fill a line.** The check follows sources to other benches, so a PC that only controls a shared
  supply, or a supply that only grounds a unit here, can fill this bench's line. A template that also names the
  connection (PC to ECU) still reports it.

## Decisions of the owner

Approved 2026-12-26 as proposed:

1. **Booking a bench that relies on a shared unit.** Only show "Also used by BN-002" (`other_benches`); no warning when
   both benches are booked for the same time.
2. **Who can see connections.** Lab operators only (`lab_operations.manage`), as for mapping.
3. **Moving a unit.** It always ends its connections. They stay in the history.

## Standards preflight

Operations: the six connection operations above, `POST`/`PUT /bench-setup-templates`, `GET .../check`, and the bench
read and write operations. All changes are additive (VER-2: non-breaking).

| Rule | Result | Mechanism |
|---|---|---|
| ERR-1, ERR-3 | pass: 422 for semantic errors, 409 for state conflicts with their own codes | domain errors, `core/common/api/exceptions.py` |
| SAF-3, SAF-4, BDY-2 to BDY-5 | pass | `StrictObjectJSONParser` of `EquipmentAPIView`; project default parser for benches |
| BDY-6, BDY-7, RW-3 | pass: unknown keys, `end_reason`, and an end or type in `PATCH` are refused | `AppAPIView` strict input |
| QRY-1 to QRY-3, COL-2, COL-4 | pass | `StrictQueryMixin`, `validate_query`, `ResultsSetPagination` |
| ENU-1, REL-3, REL-15 | pass: types and reasons `{value, label}`, ends `{id, name}`, units and rows of a bench embedded | `choice_field`, `RelationSerializer`, `embedded_resource` |
| ACT-1 | pass: ending is `actions/disconnect` | |
| HTTP-4 | pass | `documents_created_location` |
| SEC-1, DOC-2 | pass | `LAB_OPERATIONS_ACCESS`, `reachable_problem_statuses` |
| PRF-2 | pass: 7 queries for a bench or a unit, whatever its size | tests |
| RW-6, WRT-8 (`Idempotency-Key`) | **known gap**: the shared mechanism is missing. Creating and ending are safe to repeat by natural key | none built here |
| RW-5, WRT-9 (`If-Match`) | **known gap**: the shared mechanism is missing. `PATCH` is last write wins | none built here |
| REL-10, REL-11, VAL-6 | **known gap**: the shared mechanism is missing. An unknown unit is a `422` on its field, as elsewhere in this feature | none built here |
