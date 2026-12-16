# Prompt: Make rack stations behave as racks (mounting, model and shelves)

## Role
You are a senior full-stack engineer working on a DCIM product:
- **Backend:** `angustino88/lab-mango`, Django 5.2 with DRF.
- **Frontend:** `angustino88/beauty`, React 19, TypeScript, three.js and @react-three/fiber.

You fix the cause, not the symptom, and you check the result in a real browser.

## The bug (seen on Lab Room 001)
Station "Test Station 001" has the type "ST-TYPE-001 42U Test Rack". In the dashboard:
1. **Wrong model.** The station shows a shelved lab cabinet, the backend reference model `embedded-test-rack` ("4-Bench embedded test rack"). That model has 7 storage compartments (ESD trays, a PSU bay, a PC tower shelf), so the sidebar offers **3D Storage**, not a 19-inch rack.
2. **No rack features.** There is no **3D Rack** button, no rack elevation, and no U-position mounting.
3. **Device on a table.** The only device, "Computing Unit 001", is placed through a bench ("SLOT-1 · Primary Shelf 001" → "Test Bench 001"). The bench inspector draws that bench as a free-standing lab table with legs, outside any rack.

## Causes (verified on `main`)
- **Kind and capacity disagree.**
  - The frontend guesses the station's kind from words in the type name (`utils/stationVisual.ts`: "rack", "hil", "simulator", "testbench" → `rack`), so this station is a `rack`.
  - Every rack feature depends on `station.rack_units`, which is a separate field on the station record and is `null` here:
    - the 3D Rack button and rack elevation (`Sidebar.tsx`);
    - `RackUnits` in `StationModel.tsx`;
    - mounting (`place_equipment.py`).
  - Nothing copies the "42U" in the type name into `rack_units`, and nothing warns when a rack has none.
- **Model choice.**
  - The station or its type is set to `embedded-test-rack`. With today's keyword table, the backend would default "42U Test Rack" to the legacy `server-rack`, and "test" alone matches nothing. So this was assigned by hand or by an earlier seed.
  - Either way, no rule stops a storage cabinet model from being used on a rack station.
- **Benches inside a rack are drawn as tables.**
  - `Sidebar.tsx` passes `stationModelId` to `BenchInspector` only when `modelKind !== "rack"`.
  - With no model of its own, `BenchInspector` falls back to `BenchFrame` with four legs, which is a table.
  - So in a rack, a shelf ("Primary Shelf 001") becomes a table. There is no link between a bench and a U position.

## Requirements

### 1. Backend: rack capacity comes from the data, not the name (lab-mango)
- Add `kind` (`rack`, `table`, `cabinet`, `shelf`, `generic`) and `default_rack_units` to the station type, with a migration.
  - The data migration fills them from the type name, using the same words the frontend uses today and a `(\d{1,2})\s*u\b` match for the units. Test it on "42U Test Rack" → `rack` and 42.
- When a station is created, or its type is changed, and its `rack_units` is empty, copy `default_rack_units` from the type. Never shrink `rack_units` below mounted equipment; the existing check in `stations/application/services.py` stays.
- Expose `kind` on the station and station-type serializers and in the resource-mapping payload, then regenerate the OpenAPI file.
- Placement review: add a finding `rack_without_units` for a station whose type kind is `rack` and whose `rack_units` is empty.
- Reference models:
  - catalog defaults for a station type of kind `rack` pick a sized rack shell from its width, depth and units (`server-rack-42u-600x1200` and so on), not the legacy `server-rack`;
  - assigning a storage-cabinet or bench model to a rack-kind type or station returns a validation warning, not a silent success.
- Tests for each rule. Run the `visual_models`, `locations` and `equipment` pytest suites and ruff.

### 2. Backend: shelves in racks have a U position
- A bench on a rack station is a rack shelf. Give the bench optional `rack_unit`, `rack_unit_height` and `rack_face`, validated with the same rules as mounted equipment: inside `rack_units`, no overlap with mounted equipment or other shelves.
- Equipment on that bench is drawn on the shelf at that height. Its weight counts toward the rack's `max_load_kg`, and its power toward the rack's power.
- Do not change bench behavior on table, cabinet or shelf stations.

### 3. Frontend: use the backend's kind and draw shelves inside the rack (beauty)
- `stationVisual.ts`: use `station.type.kind` when the API sends it. Keep the word guess only as a fallback for older APIs.
- **Rack without units:** when the kind is `rack` and `rack_units` is empty, the station card shows "Rack size not set", with an edit link for users who can edit. The 3D Rack button stays hidden; no other code path may assume units exist.
- **Bench inspector on a rack station:**
  - render the station's rack model (through `ImportedModel` or `ArticulatedModel`), and draw the bench as a shelf between the rails at its `rack_unit`, using `readRackZone` and `rackLayout` from `models/rackZone.ts`;
  - never draw `BenchFrame` legs for a bench on a rack station;
  - if the bench has no `rack_unit` yet, show the shelf at the lowest free position with a "Position not set" note, instead of inventing a table.
- `RackInspector` and `RackElevation`: show shelves with their devices in the U map, next to mounted equipment, and open the bench inspector from a shelf.
- Storage button: show **3D Storage** on a rack station only when its model really has compartments. Show the rack first.
- Tests:
  - unit tests for the kind fallback and for placing a shelf;
  - a Playwright test with mocked `/api/labs` responses: a 42U rack station with one shelf bench and one device shows the 3D Rack button, the shelf at its U inside the rack in both inspectors, and no table legs.

### 4. Fix the existing data (after the code is deployed)
- For "Test Station 001":
  - set `rack_units` to 42;
  - set the station's model to the sized shell that matches its width and depth;
  - then either mount "Computing Unit 001" at a U position, if it is rack-mountable, or give "Test Bench 001" a U position as a shelf.
- Write a one-off management command or a documented admin step that lists every rack-kind station with no `rack_units`, or with a non-rack model, so the same problem can be fixed elsewhere. It only lists; it does not change data unless a flag is passed.

## How to deliver
Make one PR per repository, backend first. Keep CI passing in both.

For each PR, include:
- before and after screenshots of the station card, the rack inspector and the bench inspector for "Test Station 001" (or a mocked copy of it);
- a short report covering what changed, what you tested, and what is still not verified.

## Done when
- A station whose type is a 42U rack gets 42 units, a rack shell model, the 3D Rack button, the rack elevation and U mounting, without hand edits.
- A bench on a rack station is drawn as a shelf at its U inside the rack, never as a table.
- A rack with no units, or with a non-rack model, is flagged in the card and in placement review.
- Table, cabinet and shelf stations behave exactly as before.
