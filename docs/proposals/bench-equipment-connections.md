# Design: What is connected to what on a bench

- Tier: T2 (new tables and migrations, public API contract, shared placement commands)
- Status: Proposed. Nothing is built. The owner decides on the [open questions](#open-questions-for-the-owner).
- Scope: `core/labs/features/{equipment,benches}`, `core/labs/models/resource/{equipment,bench}`, and a "Connections"
  tab in the frontend.

## Problem

The system knows which units stand on a bench, but not how they are connected: which debugger is on which ECU, which
PC drives that debugger, which power supply feeds the ECU. Nobody can see whether a set-up is complete, or what else
stops working when a unit is taken away.

## Verified facts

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

## Model (proposed)

```mermaid
erDiagram
    Equipment ||--o{ EquipmentConnection : "from"
    Equipment ||--o{ EquipmentConnection : "to"
    BenchSetupTemplate ||--o{ BenchSetupTemplateItem : lists
    BenchSetupTemplate ||--o{ BenchSetupTemplateConnection : needs
    BenchSetupTemplateItem ||--o{ BenchSetupTemplateConnection : "from / to"
    BenchSetupTemplate |o--o{ Bench : "is followed by"
```

**`EquipmentConnection`** (owned by `equipment`)

| Field | Notes |
|---|---|
| `source`, `target` | `Equipment`, `PROTECT`. Power: supply to consumer. Data: host to device (PC to debugger to ECU) |
| `connection_type` | `power`, `usb`, `debug` (JTAG/SWD), `can`, `lin`, `ethernet`, `serial`, `measurement`, `other` |
| `source_port`, `target_port`, `cable_label`, `note` | Optional text |
| `connected_at`, `disconnected_at` | Ended connections stay as history |
| `end_reason` | `removed`, `unit_moved`, `unit_gone` |
| created and modified by | `UserStampedModel` |

Enforced by PostgreSQL:

- the two ends differ; the type and end reason are known values; the end is not before the start; an end reason is
  set exactly when the connection has ended;
- one active connection per (source, target, type, source port, target port). Two outputs of one supply to the same
  ECU are therefore two connections with different ports.

Partial indexes on `source` and on `target` for active rows serve the bench view.

**`BenchSetupTemplateConnection`**: template, from line, to line, type, optional flag; unique per (from, to, type).
**`Bench.setup_template`**: nullable, `SET_NULL`.

All three are additive. No existing row changes and there is no backfill.

## Rules

1. **Creating.** Both units are active, at least one stands on a bench, and the other on a bench, at a station or in a
   room. The same request twice returns the existing connection. The same pair and type in the opposite direction is
   a conflict (`409`).
2. **Moving.** When a unit leaves its place (another bench, a store, a loan, retired, lost), its active
   connections end in the same transaction, with the reason. A change within the same place (position on the bench,
   rack unit in the same rack) keeps them. The frontend names the connections before the user confirms the move.
3. **Deleting.** A normal delete is refused while a unit has an active connection. Today only a bench, a loan, a
   license seat or a booking stops it, so a shared supply in a rack could be deleted while an ECU depends on it. A
   forced delete ends the connections and counts them in its result.
4. **Not mixed with other states.** A connection says nothing about lifecycle, condition, booking or activity, and
   never blocks a booking.

### Race guards

| Write | Guard |
|---|---|
| Create | Lock both `Equipment` rows in `pk` order, then both active placements in `pk` order, check, insert. The unique constraint is the last guard |
| End, by a user | Lock the connection row; ending an ended connection changes nothing |
| End, by a move | The caller holds `Equipment` and its placement, then locks the connections in `pk` order |
| End, by deleting a bench, station or room | It locks placements only, all of them first, then the connections in `pk` order. Creating also locks placements, so no connection can appear on a place that is being deleted |

Lock order everywhere: `Equipment`, target place, placements, connections.

## Check of a bench against its template

For each needed connection, look at the units that fill the "to" line on this bench. The connection is `present` when
each of them has an active connection of that type from a unit that matches the "from" line, wherever that unit
stands; otherwise it is `missing` and names the units without one. When no unit fills the "to" line, it is
`not_checked`: the missing unit is already reported by its own line.

A unit on another bench that is connected to a unit on this bench also counts for its own template line. Without this,
a shared PC would be reported as missing.

Optional connections never make a bench incomplete. `is_ready` keeps its meaning (units). A new `is_connected` covers
connections, so existing clients see no change.

## API (proposed, all additive)

Permission for all of them: `lab_operations.manage`, as for benches and mapping today.

| Operation | Purpose |
|---|---|
| `GET /api/labs/benches/{id}/connections` | Units and active connections for the diagram; at most 200, with `is_truncated` |
| `GET /api/labs/equipment/{id}/connections` | One unit's connections; ended ones on request; paged |
| `POST /api/labs/equipment-connections` | Create |
| `PATCH /api/labs/equipment-connections/{id}` | Ports, cable label, note. Changing an end or the type is a new connection |
| `POST /api/labs/equipment-connections/{id}/actions/disconnect` | End it; repeating it is safe |
| `bench-setup-templates` (existing) | Gains an optional `connections` list that refers to lines by position, because line ids change on save |
| `bench-setup-templates/{id}/check` (existing) | Gains `connections` and `is_connected` |
| Bench read and write (existing) | Gain `setup_template` and `setup_template_id` |

`docs/api/mechanisms.md` lists the shared `Idempotency-Key` and `If-Match` mechanisms as **missing**. Creating and
ending are safe to repeat by natural key and need neither. `PATCH` is last write wins; that is a known gap for the owner
to accept. The full rule-by-rule preflight goes into the task brief before any endpoint code.

An older client that saves a template without `connections` would lose them, because lines are rewritten. So leaving
the field out keeps each connection whose two lines are unchanged, and refuses the save when it cannot tell.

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

Backend first in each step. Rollback: revert the frontend, then the backend. The new tables can stay empty; dropping
them loses the recorded connections.

Tests to write first: every constraint; create against a concurrent move and a concurrent bench deletion; both
directions; each way a unit leaves its place; a shared supply seen from both benches; a query budget for a bench with
30 units; `403` for a member.

## Risks

- **Records go stale** when people re-plug without telling the system. Ending on a move removes the worst cases. An
  audit could later ask to confirm connections.
- **Moves now write more rows** and touch commands that much else uses. This is the riskiest part and gets the
  concurrency tests.
- **Free-text ports** are not checked against each other: two cables can name the same port.

## Open questions for the owner

1. **Booking a bench that relies on a shared unit.** Proposed: only show "Also used by BN-002". Alternative: warn when
   both benches are booked for the same time.
2. **Who can see connections.** Proposed: lab operators only, as for mapping. Alternative: everyone who can book a
   bench can read them.
3. **Moving a unit.** Proposed: always end its connections. Alternative: let the user keep them, for a unit that stays
   plugged in while its record moves to a rack next to the bench.
