# Workbook import: spec

- Tier: T2 (new public API, cross-feature writes, data entry for every resource type)
- Status: slice 1 implemented on branch `claude/epic-mayer-a4p14n`; slice 2 (update mode and export, section 7)
  on branch `claude/happy-planck-wjwljm`. Both need human approval before merge.
- Owner decisions (2026-11-16): one workbook; create only (slice 1; slice 2 adds an opt-in update mode at the
  owner's request); Labs administrators only; reference data is imported from its own sheets, never created from
  a typo in an equipment row; the v1 data-collection template is a reference and may be improved to fit the system;
  the asset tag (SKU) can never be changed once a record is created.

## 1. What it does

An administrator downloads the **data workbook template**, fills it in, uploads it with **Check** (a dry run that
lists every problem) and then with **Apply** (all rows are created, or nothing).

| Endpoint | Purpose | Success | Failure |
|---|---|---|---|
| `GET /api/labs/workbook-imports/template` | Template v2 (.xlsx) with the current reference data filled in | `200` binary | `403` |
| `POST /api/labs/workbook-imports/actions/check` | Dry run. Runs every write and rolls back | `200` report (also when the report has errors) | `403`, `413`, `415`, `422` (file unreadable) |
| `POST /api/labs/workbook-imports/actions/apply` | Import | `200` report | `422` `validation_failed`, one detail per error, field `Sheet[row].Column`; nothing saved |

Uploads are `multipart/form-data` with one `file` part (UPL-1), at most 10 MB, and at most 5,000 data rows per
sheet. The content must be an .xlsx (zip) archive (sniffed, UPL-3). A .xlsx that unpacks to more than 200 MB is
refused (zip bomb). Formulas are not evaluated: the cached value Excel saved is read.

Report (`data`): `is_dry_run`, `is_valid`, `template_version`, `summary {created, existing, error_count,
warning_count}`, `sheets[] {key, name, rows, created, existing, failed, ignored_columns}`,
`problems[] {sheet, row, column, severity {value,label}, code, message}`, `unknown_sheets[]`.
`row` is the Excel row number, and `column` is the column name as it appears in the template.

## 2. Design choices

| Choice | Why |
|---|---|
| The server parses the file (python-calamine reads, openpyxl writes the template and export; `core/infrastructure/spreadsheets`, [ADR 008](../../../../../docs/architecture/decisions/008-xlsx-reader-python-calamine.md)) | The rules (category fields, slot capacity, utilities, lifecycle) live in the backend. A single parser means the row numbers in the report are exact, and the frontend only uploads and renders the report |
| One declaration (`queries/sheets.py`) drives both the template and the importer | The template and the importer cannot drift apart |
| Check = run the real writes, then roll back | The preview shows exactly what Apply will do, including rows that depend on rows earlier in the same file |
| One transaction; each row in a savepoint | All or nothing (WRT-7), but one bad row does not hide the problems of the other rows (ERR-7) |
| New units are created with their starting condition and storage room in one create command; validation skips queries that cannot fail | About 3 times faster Check and Apply with the same results ([import performance](import-performance.md)) |
| Every write goes through the owner's public command | `create_room`, `create_station`, `create_station_slot`, `generate_room_slots`, `create_bench`, `create_equipment`, `update_equipment`, `change_condition`, `place_equipment`, `connect_equipment`, `update_connection`, `schedule_downtime`, `change_*_lifecycle`. Reference rows use `core.reference_data.public.create_reference` |
| Reference rows that exist are *matched*, never changed | A re-import of the template is safe. Create-only applies to spaces and equipment, where an existing asset tag is an error |
| Names are resolved case-insensitively and scoped by their parent | Kind within its category, type within its kind, model within its manufacturer, city within its country. A name that is still ambiguous is an error that names the column to fill in |
| A dependent row points at its cause | e.g. `'ST-001' is in Stations row 7, which has errors` instead of a cascade of "not found" errors |

Race guard: the owners' row locks and constraints (active-SKU uniqueness, slot uniqueness, one active placement,
downtime exclusion), all inside one transaction, so a concurrent duplicate fails the whole import.
Idempotency: an applied file cannot be applied twice, because the asset tags then exist (`422`). Reference writes
carry an idempotency key derived from the file digest, sheet and row.

Documented same-app reads (feature template 3.3): the importer reads Labs models only to resolve names to ids
(departments, groups, geography, catalogs, rooms, room slots, stations, station slots, benches, equipment,
computing profiles for the `.rdp` file clean-up). It never writes them directly.

Side effect outside the database: creating a computing unit writes its `.rdp` file. When a run rolls back (a check,
or an apply with errors), the importer deletes the files it wrote.

## 3. Template v2

Only files made from the v2 template import; sheet and column names must match it (a trailing `*` and case are
ignored). Sheets and columns the importer does not know are listed in the report as unknown.

| Area | v2 | Reason |
|---|---|---|
| Status columns | `Lifecycle`, `Access`, `Condition` | The system keeps these separately (resource-status design). Condition opens a downtime from now |
| Room/station lifecycle | In service or Retired | Rooms and stations are created in service; *planned* has no create path |
| Equipment lifecycle | Planned (on order) or In service | `create_equipment` accepts only these; Transferred, Lost and Borrowed are recorded in the app afterwards |
| Equipment placement | `Storage Room` on Equipment, or a row in **Bench Placements** | One active placement per unit. Placements start now. Importing an older export moves units back to the places in it |
| Connections | From, To and Type, with optional ports, cable label and note | Section 9 |
| Detail sheets | Asset tag plus category fields only | |
| Computing | Hostname, MAC address, Technical User | The operating system is reported by the agent |
| Station Types | Its own sheet | |
| Equipment Types / Product Models | Optional Category / Kind columns | Make repeated names unambiguous |
| Benches | No Department column | The department comes from the group |
| Users, Equipment Categories | Read-only, filled from the system | Users come from URS; categories are provisioned |
| Hidden sheets | `Lists` (choices for the dropdowns), `_Meta` (template version) | |

## 4. Sheets in slice 1

References: Departments, Groups, Countries, Cities, Buildings, Station Types, Bench Groups, Bench Types,
Screen Sizes, Resolutions, Lookups (interfaces, materials, network protocols, sample customers, sample
characteristics, technical users), Equipment Kinds, Equipment Types, Manufacturers, Product Models.
Spaces: Rooms (with Grid Rows × Grid Columns the room slots `R1C1 …` are created), Stations, Station Slots, Benches.
Equipment: Equipment, the eight detail sheets, Bench Placements, Connections (section 9).

Not imported yet (each is a later slice through its owner's command): room slots by hand, specifications,
requisitions and costs.

## 5. Findings from the owner's v1 file (dry run, 2026-11-16, empty database)

457 rows would be created. The remaining errors are data questions:

- Category **Electronics** is used by 3 kinds and 18 manufacturers but does not exist in the system
  (`features/equipment/defaults.py` lists Accessory, Computing, Debugging, Display, Furniture, Instrument,
  Laboratory, Mechanical, Networking, Other, Power, Sample). Either add it to the defaults (equipment owner) or
  move those rows to an existing category.
- Owner IDs must be existing users (synced from URS); unknown logins are errors.
- Rooms: `Usable Square (m2)` has no model field (computed from length × width); reported, not imported.

## 6. Tests

`core/labs/features/workbook_import/tests/`: check vs apply, the full happy path through every sheet type, matching
existing references, all-or-nothing with error paths, create-only, unknown sheets and columns reported, administrator
access, a non-xlsx upload, the template round trip (download → check is valid with 0 created), and cell parsing
(numbers, decimals with a comma, Yes/No, `YYYY-Qn`, utilities, choices, the formula guard on export).
`test_upsert_export.py`: create mode names an existing tag (`already_exists`), an unchanged re-import in upsert
reports every row unchanged, changed cells update while blank cells keep values, new tags are created, a
different tag never renames a record, access/lifecycle changes and the open-downtime warning, the export round
trip (export → upsert check: 0 created, 0 updated), export → edit → upsert applies the edit, export access, and an
unknown mode.

## 7. Slice 2: update mode (upsert) and export

Design note (T2: public API addition, changed write behaviour behind an opt-in flag).

| Endpoint / field | Change |
|---|---|
| `POST …/actions/check`, `…/actions/apply` | Optional multipart field `mode`: `create` (default, slice 1 behaviour) or `upsert` |
| Report | Adds `mode {value,label}`, `summary.updated`, `sheets[].updated`. `existing` now also counts unchanged rows in upsert |
| `GET /api/labs/workbook-imports/export` | New. The template with Rooms, Stations, Station Slots, Benches, Equipment, Bench Placements and Connections filled with the current data. Labs administrators only, like the other endpoints |

Compatibility: additive only. Without `mode`, Check and Apply behave as in slice 1; the only visible difference is
that an existing asset tag in create mode is now reported as `already_exists` with a message naming the tag and the
update mode, instead of the generic constraint `conflict`.

Rules of update mode:

| Rule | Why |
|---|---|
| A row is matched by its exact asset tag among active records; no match creates the record | The asset tag is the business key and the active-SKU constraint already enforces it |
| The asset tag never changes (also enforced by the update APIs: `409 resource_field_immutable`) | Owner decision; bookings, labels and integrations refer to it |
| A blank cell keeps the stored value; an import cannot clear a field | Exported files and partial files are both safe to upload |
| Buildings are matched by name and city; `Address`, `Latitude`, `Longitude` and `Time Zone` are updated. Other reference sheets are matched, never changed | Many buildings can be placed on the site map from one exported file |
| A row equal to the stored record is `existing` and writes nothing (values compared ignoring 2 vs 2.0, spacing) | The report shows what really changes; re-importing an export is a no-op |
| Updates go through the owners' update commands: `update_building`, `update_room`, `update_station`, `update_station_slot`, `update_bench`, `update_equipment`, `change_*_lifecycle`, `change_condition`, `change_lifecycle`, `place_equipment`; grid changes re-run `generate_room_slots` | Same validation and row locks as the app |
| Space condition: operational → maintenance / out of service opens a downtime; any other change is a warning (`condition_not_changed`) | Ending or changing an open downtime is a decision about that window (bookings, reason), made in the app |
| Equipment condition and lifecycle use the equipment commands, which handle both directions | |
| Detail-sheet rows are written as given (counted as updated) | Relations and many-to-many values are not diffed in this slice |
| Bench placement on the same bench is `existing`; a different role/position is a warning; another bench moves the unit (`updated`) | `place_equipment` closes the old placement in the same transaction. A move ends the unit's connections: the row gets a warning (`connections_ended`, section 9) |

Race guard: as slice 1 (one transaction; the owners' row locks; the active-SKU, slot and placement constraints).
A concurrent create of the same asset tag fails the whole import. Idempotency: applying the same upsert file twice
leaves the data as after the first apply; the second report shows the rows as unchanged.

Export: one query per sheet plus one prefetch (condition is a correlated-subquery annotation); at most 5,000 rows
per sheet (what one import accepts). A longer sheet is cut and the README says which (`Incomplete`). Values are
written in the importer's own format (choice labels, Yes/No, names, related asset tags, `name=value` utilities,
local wall-clock datetimes). Equipment lifecycle states that an import cannot set (lost, retired, transferred out,
loaned) are exported blank, which keeps them. Not exported in this slice: the equipment detail sheets.

Residual risks: an export holds all inventory data (administrators only, no personal data beyond owner logins
already in the Users sheet); a detail sheet re-applies its values even when equal.

## 8. Licenses and assignments in template v2.1

The same workbook can create reference data, spaces, equipment, licenses and license assignments in one transaction.
The license sheets are optional. Existing v2.0 workbooks that omit them still load through Check and Apply.

- **License Catalog** lists existing vendors, products, each product's vendor, types, categories and restrictions.
  Manage those values through the license catalog. Workbook references match catalog names case-insensitively.
- **Licenses** requires an asset tag and, for new records, a vendor, product, type and category. Seats default to one
  and range from 1 to 32767. Optional values include Vendor Serial, Expires At, ownership and notes. Asset tags
  and vendor serials are Excel text cells. Activation keys are entered through the license form.
- **License Assignments** takes a license asset tag and equipment asset tag from the workbook or live inventory.
  Each row grants one seat at import time. An already active pair counts as unchanged. A repeated pair in the file
  is reported on its second row. Expired, revoked and suspended licenses cannot receive another seat through import.
- **Update existing** patches populated license fields and retains stored values for blanks. The asset tag
  identifies the license, and changing the seat count cannot displace active assignments.

Workbook import calls the license feature's public catalog, lock, create, update and assign operations. It
imports licenses after equipment, then grants seats. The license workflow locks equipment and then licenses,
in ascending primary-key order within each set, before applying updates or assigning seats. Its database constraints
protect active asset tags, vendor serials and active assignment pairs. The parent license lock guards seat capacity
against concurrent assignments, releases and license updates. Apply and license-bearing Check use the workbook
advisory lock. Check rolls back the whole transaction, and Apply rolls back on any row error.
If PostgreSQL aborts a transaction due to a concurrent write, the workbook report asks the user to rerun Check.


## 9. Connections in template v2.3

Design note (T2: public file format, cross-feature writes). Status: built on branch `claude/tender-pasteur-g20bks`, asked
for by the owner on 2026-12-26; needs the owner's approval before merge. What a connection is and its rules are owned by
[the equipment feature](../../equipment/docs/connections.md); this section covers only the sheet.

**Connections** has one row per cable, lead or radio link: `From Asset Tag`, `To Asset Tag` and `Type` are required;
`From Port`, `To Port`, `Cable Label` and `Note` are optional. The sheet is optional, so v2.0 to v2.2 workbooks still import.
Type takes the app's label, with or without its brackets and in any case, or the API value. "Power" alone is refused,
because it does not say DC or AC.

| Rule | Why |
|---|---|
| A connection is recognised by its two units, type and ports. An equal row is `existing`, in both modes | A file can be uploaded again safely |
| Equal ports match first. Then a blank port, in the row or in the system, may stand for any port, but only when exactly one row and one connection fit each other and the result is not a connection that another row or the system already has. Several fits are an error (`ambiguous_reference`). Row order plays no part | Without this, a row without ports would add a second connection next to the one whose ports were filled in later |
| Ports are compared with their case, asset tags and types without | As in the app, where `CH1` and `ch1` are two ports |
| Another port, cable label or note on a recognised connection: `updated` in update mode, `already_exists` in create mode. Blank cells keep the stored text | As for every other sheet |
| A row that adds a connection next to one of the same units and type that the file does not name gets a warning (`adds_connection`) | Changing `CH1` to `CH2` in an exported file adds a connection; a port is changed in the app |
| **A missing row disconnects nothing** | A partial file must be safe. Disconnecting is a decision made in the app |
| Units are placed first, then connected | A row can use units and placements of the same file. Moving a unit ends its connections, as in the app; the placement row says how many, and a Connections row connects the unit again at its new place. An exported file has these rows: leave out the cables that were unplugged |
| Ports and cable labels are Excel text cells; a value that Excel turned into a date or time is an error | Port `1-2` would become 2 January |

Export: active connections in the same columns. Text that a spreadsheet would run as a formula is written with a leading
quote, and the importer removes that quote again (all text columns; text with its own quote survives too). Before, port `+12V`
would have come back as `'+12V`.

Race guard: with this sheet, `lock_units` locks every existing unit that the workbook names in Equipment, Bench Placements
or Connections before the first space is written, in primary-key order; that keeps the equipment feature's lock order (units,
places, placements), so an import does not deadlock with a move over a bench they both change. `lock_units_for_connections` then
locks the placements before the first connection, so none of these units can gain a connection or move until the import
commits. `connect_equipment` and `update_connection` keep their own locks, and `one_active_equipment_connection` is the last
guard. Apply, and a Check with this sheet, take the workbook advisory lock. Idempotency: applying the same file twice changes
nothing the second time.

Known limits of the lock order: an import that moves units off a bench can still deadlock with deleting that bench at the same
moment, and units named only in License Assignments are locked late. PostgreSQL then stops one side; the import reports
`concurrent_write` and saves nothing.

Known cost of that guard: moves, loans and new connections of the named units wait until the Check or Apply ends, also for
a Check. Unchanged rows are fast; import thousands of new connections outside working hours or in parts.

Cost: 9 queries for a new connection (about 6 ms in the test setup: 1,500 rows took 9 seconds), 2 for an unchanged one, plus
a fixed number per sheet. A test keeps both numbers constant.

Access is unchanged: Labs administrators (`workbook.import`). Lab operators, who may connect units in the app, cannot import.

API contract: no operation, field or enum changes. Reports can hold the sheet key `connections` and the new problem codes
above; both are open strings (VER-2: non-breaking).

Not in this slice: setup templates and which template a bench follows. Known limit: a unit at a station (a rack) keeps its
place, but the workbook cannot put it there, so place it in the app before connecting it.
