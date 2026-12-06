# DCIM Facility Topology (`dcim_topology`)

T2 additive feature owning persistent 3D facility infrastructure, power-chain & cabling topology, and thermal
aisle containment zones inside each `Room`.

## Persistence & Invariants

Owned models live in `core/labs/models/dcim_topology/models.py`:

- **`DcimInfrastructureNode`**: UPS, Floor PDU, Overhead Busway, CRAC, CRAH, Overhead Cable Tray, and Core
  Switch / Patch Panel units positioned in room millimetre coordinates (`position_x_mm`, `position_y_mm`,
  `elevation_mm`) with rated power/cooling capacity and A/B feed assignment. Enforces `(room, code)`
  uniqueness and enum/dimension bounds in PostgreSQL.
- **`DcimTopologyLink`**: Directed power circuit, fiber trunk, copper patch, or cooling loop connecting any
  pair of `DcimInfrastructureNode` or `Station` endpoints within the same room, with pathway
  (`overhead` / `underfloor` / `direct`), circuit rating, bandwidth, port labels, and optional 3D routing
  waypoints. PostgreSQL check constraints guarantee exactly one source endpoint, exactly one target endpoint,
  and no self-loops.
- **`DcimContainmentZone`**: Cold aisle, hot aisle, or ambient thermal containment envelopes with ASHRAE
  TC 9.9 operating class (`recommended`, `a1`–`a4`, `h1`) and target temperature bounds enforced by
  `target_temp_max_c > target_temp_min_c` and `(room, code)` uniqueness in PostgreSQL.

## Access Policy & HTTP Surface

- `GET /api/labs/rooms/{room_id}/dcim-topology`: `DCIM_TOPOLOGY_ACCESS` (`dashboard.read` for reads;
  `can_edit` reflects `lab_operations.manage`). Returns bounded collections (`<= 250` nodes, `<= 500` links,
  `<= 100` zones) plus server-computed `power_summary` (A/B load split, PUE, SPOF stations) and
  `thermal_summary` (ASHRAE TC 9.9 compliance, dew point, cooling utilization). Supports `ETag` / `304`.
  Station loads come from live telemetry `power_w`, else installed plus reserved capacity. `measured_pue`
  is the room feed's metered power (telemetry channels bound to the room itself, `room_feed_power`) over
  the IT load, and is set only when the feed and every placed station are metered and the feed reading
  is at least the IT load. Otherwise `estimated_pue` applies (fixed overhead ratios), and `pue_basis` says
  which one to show.
- `POST /api/labs/rooms/{room_id}/dcim-topology/actions/bootstrap`: `LAB_OPERATIONS_ACCESS`. Idempotently
  scaffolds a baseline 2N power chain, cooling units, fiber/copper uplinks, and aisle containment zones for
  existing rooms (`is_replace=false` preserves existing topology).
  Containment is drawn from the racks (`application/aisles.py`): racks on the 90-degree grid are grouped into
  rows, two fronts facing each other get a contained cold aisle (`CAC-nn`), two rears a hot aisle (`HA-nn`),
  a front facing a rear gets no zone (the placement review flags it), and a row's open side gets a perimeter
  zone up to 1.2 m deep (`CA-nn` cold, `HA-nn` hot), cut at the wall. Rooms without measured racks keep the
  previous fixed pair (`CAC-01`, `HAC-01`). Run it with `is_replace=true` after re-arranging racks.
- `POST /api/labs/rooms/{room_id}/dcim-nodes`, `PATCH|DELETE /api/labs/dcim-nodes/{node_id}`
- `POST /api/labs/rooms/{room_id}/dcim-links`, `PATCH|DELETE /api/labs/dcim-links/{link_id}`
- `POST /api/labs/rooms/{room_id}/dcim-containment-zones`, `PATCH|DELETE /api/labs/dcim-containment-zones/{zone_id}`

## Write Safety & Real-Time Updates

- Every write command locks `Room` (`select_for_update(of=("self",))`) first, then locks child rows in
  ascending `pk` order.
- PostgreSQL `IntegrityError` constraint failures are mapped by `constraint_name` inside nested savepoints.
- Mutations broadcast `dcim_topology_updated` on the monitoring dashboard WebSocket channel via
  `transaction.on_commit(..., robust=True)` (best-effort UI refresh; gated by `dashboard.read`).

## Rollout & Rollback

Apply `labs/0003_dcim_topology.py` before deploying backend code, then deploy the frontend. The migration is
strictly additive and reversible (`migrate labs 0002`).
