# Reference model quality pass

| Package | Finding | Change | Evidence |
|---|---|---|---|
| WP1 | Rack interiors lacked close-up fittings. The KVM needed a true 1U mechanism. | Added rail and cable hardware, a nested KVM screen, and HIL tray clearance. | Rack-zone, articulation, and frozen legacy room tests |
| WP2 | Several containers had fixed doors or incomplete interiors. | Added 16 charging bays, a transit lid and foam insert, fume hood sash, and cabinet fittings. | Storage spec and outline tests |
| WP3 | Existing models lacked readable details or working mechanisms. | Improved 54 close-ups and added moving parts to laptops, desks, and test enclosures. | Articulation, detail budget, and decal tests |
| WP4 | Desk and power accessories were missing from the library. | Added 17 models including keyboards, adapters, and a dual VESA monitor arm. | Dimensions, key counts, and nested mounting tests |
| WP5 | Security storage, cases, and safety equipment were missing. | Added 13 models with doors, fobs, and compartment layouts. | Storage spec and actuator tests |
| WP6 | Rack frames and accessories lacked individual reference models. | Added eight including a 0U PDU and two frames with declared U spans. | Flange, rail-span, and detail tests |
| WP7 | New devices needed catalogue defaults and placement sizes. | Matched category and product aliases, added typical dimensions, and checked tray fit. | Alias regressions and keyboard-and-mouse fit tests |

The red interfaces retain their original accent and trim colours, with generic legends. The 38 additions bring the
library to 215 models. The full seed assigns catalogue defaults where a model has not already been selected.
Use `python manage.py seed_reference_models --library-only` to refresh the library alone.

## Intentional room hash changes

The 38 new room files were pinned along with 28 existing models.

`battery-cabinet`, `battery-test-cabinet`, `cable-tray-overhead`, `component-drawer-cabinet`, `device-charging-locker`, `electronics-dry-cabinet`, `esd-corner-bench`, `esd-parts-bin`, `fume-hood`, `hil-operator-workstation`, `hil-test-rack`, `instrument-transit-case`, `lab-chair`, `lab-workbench`, `laptop-13`, `mobile-hil-rack-cart-16u`, `mobile-tool-drawer-cabinet`, `pegboard-tool-wall`, `power-distribution-cabinet`, `rack-kvm-console`, `rack-ups-pdu`, `rf-shielded-test-box`, `safety-cabinet`, `storage-cabinet`, `storage-shelving`, `thermal-chamber`, `ventilated-equipment-locker`, `workstation-laptop-16`.

## Visual review

The [contact sheets](../../../../../docs/screenshots/visual-models/quality-pass) show front, rear, left, top,
isometric, opened, and close-up views. Existing models use the same view settings before and after.

The [rack inspector](../../../../../docs/screenshots/visual-models/quality-pass/rack-inspector.png) loaded
the revised 42U model and operated its detachable left panel. The [bench inspector](../../../../../docs/screenshots/visual-models/quality-pass/bench-inspector.png)
showed both the keyboard and mouse on the same tray at their typical sizes. The [storage inspector](../../../../../docs/screenshots/visual-models/quality-pass/storage-inspector.png)
loaded the charging locker and opened all 16 bays. The [rear elevation](../../../../../docs/screenshots/visual-models/quality-pass/zero-u-inspector.png)
loaded the new PDU in its assigned 0U side channel.

Sizes use the published values or typical dimensions in the brief. The 20-key cabinet uses 50 mm-wide usable
bays to satisfy the supported storage spec minimum. The thumb-size key fobs are smaller. WP3 retains representative
dimensions for most existing devices, so this pass does not certify each manufacturer-specific dimension.

## Desk peripheral refinements

The optical mouse uses a curved shell that follows the lower moulding, with a recessed wheel and click seam,
a cable exit, and optical sensor details underneath. The webcam exposes its lens at rest and retains its sliding
privacy cover. The barcode scanner uses the Zebra DS2278 cordless 2D imager as its design reference, with a
wide scan head and a desktop charging cradle. The docked model uses an approximate 82 × 184 × 114 mm
envelope (width × height × depth). The catalogue matches DS2278 product names to the existing scanner key.
[Zebra DS2200 Series reference](https://www.zebra.com/us/en/products/scanners/general-purpose-handheld-scanners/ds2200-series.html)

| Model | Room triangles | Close-up triangles | Longest close-up texture edge |
|---|---:|---:|---:|
| Optical mouse | 2,000 | 8,500 | 2,048 px |
| Monitor webcam | 1,570 | 2,498 | 2,048 px |
| Barcode scanner | 2,390 | 3,614 | 2,048 px |

The [comparison sheet](../../../../../docs/screenshots/visual-models/quality-pass/desk-peripheral-refinement.jpg)
records the first peripheral refinements. The [scanner comparison](../../../../../docs/screenshots/visual-models/quality-pass/zebra-ds2278-scanner.jpg) shows the subsequent DS2278-inspired model.

## Physical fit of compartments

Every compartment must hold what a user places in it: its floor, width, depth and clear height are free of the
model's own geometry, it stays inside the model, and its drawer or door opens far enough to reach in.
A review of all 241 compartments (room level, closed) found these, now fixed:

| Model | Finding | Change |
|---|---|---|
| `hil-test-rack` | The 70 mm rear cabling bay was a compartment and became bench tier 1. | No longer a compartment. The rear door still opens. |
| `smd-reel-tower` | Reels were drawn inside the decks, and the lower decks claimed 355 mm clear under a 313 mm gap. | Decks drawn empty. Clear height 310 mm on the lower decks. |
| `lithium-battery-safe-cabinet` | The outlet strip and front lip cut 12 mm into each shelf. | Shelf depth 490 mm, moved 7.5 mm forward. |
| `wall-mount-rack-9u` | The bay used the 482.6 mm flange width, through the rails. | Bay width 446 mm, between the rails. |
| `embedded-test-rack` | The bottom bay's 500 mm clear height ran into the closed lower ESD tray. | Clear height 385 mm. Width and depth unchanged. |
| `electronics-dry-cabinet` | The 65 mm desiccant module stood in shelves 4 and 5 and crossed a steel shelf. | A 12 mm module on the back wall between the shelves. |
| `esd-stackable-tote` | The two floor runners stood inside the 576 mm-wide compartment. | Width 520 mm, between the runners. |
| `battery-test-cabinet` | Twenty-four cells were drawn on each shelf, with a bus bar across the front. | Empty cell fixtures. The bus bar moved to the back wall. |

Effect on saved placements, after `seed_reference_models` runs:

- Can block a save (`out_of_bounds` or `invalid_compartment`): a footprint reaching past ±223 mm from the centre
  of the 9U bay, past ±260 mm in the tote, or outside the battery-safe shelves' new depth; and any bench position
  at level 1 of `hil-test-rack`, which was the rear bay. All four models' compartments are new in this pass:
  none of them has a storage spec on `main`.
- Warning only (`height_exceeded`): the clear heights of `embedded-test-rack`'s bottom bay and the lower reel
  decks.
- No effect: the dry-cabinet and battery-test-cabinet changes are geometry only.

`test_compartment_fit.py` checks the fixed models at both levels: no triangle of the model crosses a compartment.
Single-purpose slots stay small by design: key hooks, 50 mm organiser cells, laptop slots, louvre bins and
keyboard trays. Known gaps, all older than this pass: a 36 mm control crossbar along the front of
`embedded-test-rack`'s top shelf (left as is, because a shallower tier could block saves on existing stations),
and, at the close-up level only, rail hardware inside the bays of the server and network racks, the drawers of
the drawer cabinets and the laptop slots.

## Keyboard and mouse

The keyboards have a 5 mm top bezel round the key well, switch housings visible between the caps (close-up),
and tapered two-tone caps sculpted by row. Each legend is drawn on its cap's own colour and finish. The mouse
has two thumb buttons and a rubber grip on the thumb side, a grip on the other side, a DPI button behind the wheel
and, at the close-up level, the seam where the main buttons end. Its shell is unchanged.

| Model | Room triangles | Close-up triangles |
|---|---:|---:|
| Full-size keyboard | 2,328 | 5,264 |
| Compact keyboard | 2,124 | 4,720 |
| Optical mouse | 2,000 | 8,500 |

These eleven room files were re-pinned and now write exact float32 accessor bounds (`EXACT_ROOM_BOUNDS`).
They pass the Khronos validator with zero errors at both levels: `battery-test-cabinet`, `compact-keyboard`,
`electronics-dry-cabinet`, `embedded-test-rack`, `esd-stackable-tote`, `full-size-keyboard`, `hil-test-rack`,
`lithium-battery-safe-cabinet`, `optical-mouse`, `smd-reel-tower`, `wall-mount-rack-9u`.

## Verification commands

| Check | Command | Result |
|---|---|---|
| Backend | `.venv/bin/pytest core/labs/features/visual_models core/labs/features/equipment core/labs/features/locations core/labs/features/benches core/labs/features/resource_mappings core/labs/tests tests/architecture -q -p no:cacheprovider --reuse-db` | 1,973 passed. One telemetry failure and six teardown errors in the reused test database were cleared by the fresh telemetry run below. |
| Telemetry recovery | `.venv/bin/pytest core/labs/tests/test_telemetry_constraints.py -q -p no:cacheprovider --reuse-db` with a new test database name | 41 passed |
| Changed Python files | `git diff --name-only origin/main...HEAD -- '*.py' \| xargs .venv/bin/ruff check` | Passed |
| Repository lint | `.venv/bin/ruff check --output-format concise` | Failed with the same 25 existing findings |
| Repository formatting on changed files | `git diff --name-only origin/main...HEAD -- '*.py' \| xargs .venv/bin/ruff format --check` | Existing formatting differences remain |
| Types | `git diff --name-only origin/main...HEAD -- '*.py' \| xargs .venv/bin/mypy --follow-imports=silent` | Failed with six existing findings |
| OpenAPI | `.venv/bin/python manage.py spectacular_modules --output-dir openapi --check --settings=config.settings.test` | Passed |
| Migrations | `.venv/bin/python manage.py makemigrations --check --dry-run --settings=config.settings.test` | Passed |
| Khronos glTF | `node validate_gltf.mjs /tmp/review7/after/closeup` | 135 files passed with zero errors or warnings |
| Beauty | `node_modules/.bin/tsc -b`, `node_modules/.bin/eslint src/features/interactive-dashboard/components/scene/RackInspector.tsx`, `npm test`, `node_modules/.bin/vite build` | Passed, including 747 unit tests |
| Dashboard fixtures | `node_modules/.bin/playwright test --config playwright.quality.config.ts` | Rack, bench, storage and 0U checks passed with revised models |
