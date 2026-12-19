# Reference-model quality pass: hand-off

Branch `claude/sharp-darwin-pb2xt1`, pull request
[angustino88/lab-mango#125](https://github.com/angustino88/lab-mango/pull/125).
The brief is the unmerged package in
[angustino88/lab-mango#124](https://github.com/angustino88/lab-mango/pull/124)
(branch `claude/magical-carson-w52n4n`). That brief was not merged.

## Status

| Package | State |
|---|---|
| P0 / WP0: level-aware decals, decal text clean-up, library finishes | Done (commit `02f65f2`) |
| P1 / WP1: racks | Done (this commit) |
| P2 / WP2: containers | Not started |
| P3 / WP3 A, B, C: low-detail models | Not started |
| P4, P5, P6: 38 new models and WP7 wiring | Not started |
| D1 to D7: design notes (no code) | Not started |
| PZ: release check | Not started |

The next session starts at P2. Use the P2 prompt from the brief as it is.

## P1: what changed

All builders are in `reference_models.py`.

- `rack-kvm-console`: rebuilt as a real 1U drawer.
  - Closed it is 482.6 × 43.65 mm, with the screen folded flat.
  - `drawer` slides out 0.48 m.
  - `drawer_screen` is a hinge nested in the drawer (open −105°, `requires: ["drawer"]`, `linked: true`).
  - The keyboard and touchpad are in the drawer.
  - **Room file re-pinned.**
- `hil-test-rack`: the DUT shelf is now part `tray_dut`, sliding 0.35 m. The rear door is part `door_rear`, a hinge opening −110°.
  - Compartments: `tray_dut` (drawer) and `rear_bay` (locker).
  - Detail adds caster axles and brakes, an earthing stud, roof cable glands, side vents, the door's hinges and lock, and ESD press studs on the shelf.
  - **Room file re-pinned.**
- `mobile-hil-rack-cart-16u`: the top frame is now a plate on rails, with a 16 mm keyboard tray (`tray_keyboard`) sliding 0.40 m in the slot.
  - Compartments: `worktop` (shelf) and `tray_keyboard` (tray).
  - The rack zone is unchanged. The tray's slides use `steel`, not `rail`, because the rails test reads the `rail` material as the rack rails.
  - **Room file re-pinned.**
  - There is no room for a lower shelf: the 16U zone starts at the base frame. The worktop and the tray stand in for "work surface and lower shelf".
- The 18 `server-/network-rack-*` shells: new `_rack_shell_interior()` (detail only) adds:
  - two 0U PDU channels with outlets;
  - a copper earthing bar with studs;
  - in 800 mm racks, finger cable managers, one finger per U.
  The brush cable entries, door locks and cage nuts were already there. Room files are unchanged. The largest detail file, `network-rack-48u-800x1200`, is 29.4k triangles and 2037 KiB, close to the 2048 KiB limit.
- `server-rack` (legacy): new `_legacy_rack_hardware()` (detail only) adds:
  - the rear door's handle, lock and hinges;
  - side latches;
  - fan blades and guards;
  - the roof brush strip;
  - plinth and roof screws.
  The rails are left to the dashboard, which draws them in the open front. The room file is byte-identical (`c59813ba…`).
- `open-frame-rack-12u` and `tabletop-rack-6u`: new `_rail_cage_nuts()` adds cage nuts and screws flush with the rails. It also adds base bolts, foot lock nuts and handle grips. The U-scale decals are 2048 in detail since WP0.
- `rack-ups-pdu`: detail adds the rear C20 inlet, breaker, management-card slot, EPO terminal, fans, screws, battery-door seam and side vents. The docstring no longer names a vendor.
- `network-switch`: detail adds EMI fingers, latch tabs and dust plugs on the SFP+ cages, RJ45 latch notches, a rear C14 inlet, earthing stud, fans and lid screws. The docstring no longer names a vendor.
- `embedded-test-rack`: no change needed; its texture has been 2048 since WP0.

`RACK_MODEL_KEYS` and every `labmango_rack` zone are unchanged. The contact sheet is
`docs/screenshots/visual-models/wp1-racks-before-after.jpg` ("before" is `main` before WP0; "after" is shown with the models open).

## Checks (P1)

Each check is listed with its command and result.

- `uv run pytest -q core/labs/features/visual_models core/labs/features/equipment core/labs/features/locations core/labs/features/benches core/labs/features/resource_mappings core/labs/tests`: 1720 passed.
- `uv run ruff check core/labs/features/visual_models/`: passed.
- Per-model check (outline within 0.5 mm, storage spec, triangle and size budgets, floor and centring) on every P1 model: passed.
- Room pins: only `rack-kvm-console`, `hil-test-rack` and `mobile-hil-rack-cart-16u` changed. `server-rack` is unchanged.
- Khronos validator on the P1 detail files: not run in this package. Run it in PZ.
- Frontend checks: not run. The frontend did not change. Its fixtures pin only `server-rack-42u`, which did not change.

## Notes for the next sessions

- Keep line endings: read and write `reference_models.py` with `newline=''`.
- Don't run `ruff format` on whole files.
- Some library names still carry vendor names (17 found in WP0, plus "ITECH IT8512A+" on `electronic-dc-load`). The brief says to leave library names unchanged. Ask the owner before renaming them.
- The trade dress (crimson and grey bands on the network-interface models, green on the debug probe) is left for WP3.
- After P4–P6 add models, re-seed the reference models (`seed_reference_models`) in each environment.
