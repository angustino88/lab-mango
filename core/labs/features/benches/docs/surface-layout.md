# Shared bench surface layout

Dashboard readers can open a bench from the room floor plan. Lab operators can arrange devices and explicitly save or discard a draft. The room and Inspect use the same saved positions.

## HTTP contract

Read or replace the arrangement at `/api/labs/benches/{bench_id}/layout`. GET returns every current placement, effective surfaces, footprints, audit attribution, warnings and the caller's edit capability. PUT accepts the observed integer version, opaque revision and items with both equipment and assignment IDs. A null or omitted position returns that placement to the automatic grid. An empty items array resets the bench.

A stale edit returns 409 under ADR 001. Fetch the current representation before reconciling the draft. A changed assignment ID identifies equipment that left and returned. The GET ETag supports cache validation. The edit revision also covers membership and effective geometry.

## Coordinates and history

Positions are integer millimetres from the selected surface's front-left corner. Positive Y points back. Rotation is clockwise from above. Bounds include the rotated device footprint. Missing device dimensions use 160 × 100 mm. Level zero uses bench dimensions, then a complete station-slot dimension pair, then the configured default of 1600 × 800 mm. Each shelf extends across the rear 35% of the bench at 300 mm intervals.

A changed save writes one field-level bench audit record, advances the version and publishes a dashboard update after commit. An identical save preserves the version. Closing a placement clears its geometry.

## Rollout

Apply migrations 0013 and 0014 before deploying backend code, then deploy the frontend. Revert the frontend first if needed. Keep the migrated columns during an application rollback to preserve saved layouts.
