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
| Optical mouse | 1,914 | 8,016 | 2,048 px |
| Monitor webcam | 1,570 | 2,498 | 2,048 px |
| Barcode scanner | 2,390 | 3,614 | 2,048 px |

The [comparison sheet](../../../../../docs/screenshots/visual-models/quality-pass/desk-peripheral-refinement.jpg)
records the first peripheral refinements. The [scanner comparison](../../../../../docs/screenshots/visual-models/quality-pass/zebra-ds2278-scanner.jpg) shows the subsequent DS2278-inspired model.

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
