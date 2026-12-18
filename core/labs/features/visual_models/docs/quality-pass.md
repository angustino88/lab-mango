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
showed both the keyboard and mouse on the same tray at their typical sizes.

Sizes use the published values or typical dimensions in the brief. The 20-key cabinet uses 50 mm-wide usable
bays to satisfy the supported storage spec minimum. The thumb-size key fobs are smaller. WP3 retains representative
dimensions for most existing devices, so this pass does not certify each manufacturer-specific dimension.
