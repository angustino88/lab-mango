# Bench setup templates

Status: accepted by the repository owner (2026-12-15, asked to merge). It adds tables and a public API
contract (risk tier T2).

## Problem

A lab coordinator sets up the same kinds of benches again and again ("RF conducted test: one DSOX1204G, any
second oscilloscope, two power supplies"). Before starting, they need to know whether the inventory can
supply each line, what is already on the bench, which units to take (nearest first), and what is missing.
Doing that by hand, or through a language model reading the whole inventory, is slow and error-prone. The
backend owns the rules, so it answers in one read.

## Data model (`core/labs/models/resource/bench/setup_template.py`, in `labs.0001_initial`)

`BenchSetupTemplate`: `name` (unique, not empty), `description`, optional `bench_type` (SET_NULL),
`is_active`, timestamps and actor stamps. It is reference data that lab operators maintain.

`BenchSetupTemplateItem`: one requirement line. Fields: `template` (CASCADE; a line means nothing alone),
`position`, `label`, `quantity` (1 to 50, check constraint), `is_optional`, and the criteria `category`,
`kind`, `equipment_type`, `manufacturer`, `product_model` (each nullable, PROTECT). At least one criterion
is set (check constraint). Criteria narrow each other. A template has 1 to 20 lines (command validation).

`BenchSetupTemplateConnection`: a connection the set-up needs, from one line to another line of the same template,
with a `connection_type` and `is_optional` ([connections.md](../../equipment/docs/connections.md)). Unique per pair and
type; at most 40 per template (command validation).

`Bench.setup_template` (optional, SET_NULL): the set-up a bench is meant to follow. Only an active template can be newly
chosen. It is read as `setup_template` and written as `setup_template_id` on the bench; a `PUT` without it keeps it.

The tables are created at the end of `labs.0001_initial` (folded in under ADR 005; see its docstring).
No backfill.

## API (lab operators, `LAB_OPERATIONS_ACCESS`)

| Method and path | Purpose |
| --- | --- |
| `GET /api/labs/bench-setup-templates` | List, filters `q` (name), `bench_type`, `is_active`; paginated |
| `POST /api/labs/bench-setup-templates` | Create with its lines and `connections`; 409 on a duplicate name |
| `GET`, `PUT`, `DELETE /api/labs/bench-setup-templates/{id}` | Read; replace with its lines (idempotent); delete |
| `GET /api/labs/bench-setup-templates/{id}/check?bench_id=` | Check against the inventory, and the bench if given. Read only |

`connections` name their lines by position in `items` (`source_position`, `target_position`, from 0), because lines are
written again on every save. Left out of a `PUT`, the stored connections are kept while their lines can be recognised by
their criteria (and label); otherwise the save is refused (422 on `connections`), so nothing is lost silently.

The check answers `template`, `bench`, `is_ready`, `is_connected`, one entry per line and one per connection. Per line:

- `item`: the line, with `criteria` as text;
- `status`: `on_bench` (on the bench, or elsewhere and feeding it), `available` (the inventory can fill it) or `short`;
- `missing`: units still lacking after the bench and the ready suggestions;
- `on_bench`: units already on the bench that count toward the line;
- `connected`: units that stand elsewhere, feed or drive a unit on the bench (directly or through other units) and
  count toward the line;
- `ready` and `ready_count`: units to add, closest first, as many as still needed, with every matching
  ready unit counted;
- `with_problems` and `with_problems_count`: up to three matching units with warnings (broken, maintenance,
  calibration overdue, reserved), and how many there are.

`is_ready` is true when no required line is `short`. Optional lines never make it false.

Per connection: `connection`, `status` (`present`, `missing`, or `not_checked` when no unit fills the target line) and
`units_without`, the units that lack it. `is_connected` is true when every required connection is `present`; a
`not_checked` one counts as not connected unless its target line is optional. It is null without a bench.

## Rules

- What a unit is: the same hard rules and warnings as `GET /benches/{id}/equipment-candidates`
  (`equipment/docs/bench-equipment-candidates.md`). Units on another bench or on loan are not offered.
- A unit counts toward one line only. Narrower lines go first (product model, then type, manufacturer,
  kind, category), so "any oscilloscope" does not use up the one unit a product-model line needs. The units
  already on the bench are shared out the same way.
- Nothing is reserved or assigned by a check. Two coordinators checking at once can see the same unit.
  The assignment itself stays guarded by `one_active_bench_per_equipment`.

## Write safety

- Create: the unique `name` guards against duplicates. The `IntegrityError` is mapped by constraint name
  (`labs_benchsetuptemplate_name_key`) to a 409.
- Replace: locks the template row (`select_for_update`), then rewrites the lines in the same transaction.
  The same body twice gives the same template.
- Delete: locks the row, then deletes it with its lines.

## Queries

- List: two queries per page (templates with bench type, lines with their references).
- Check: one query for the bench's units, then two per line (counts, then a short page of rows). That is at
  most 41 queries for a 20-line template, whatever the inventory size; covered by a test.

## Code

- Models: `core/labs/models/resource/bench/setup_template.py`.
- Commands: `benches/application/setup_templates.py`.
- Queries: `benches/queries/setup_templates.py`. It calls `equipment.public.check_setup_requirements`
  and `check_required_connections` (`equipment/queries/setup_check.py`), with their DTOs in `equipment/contracts.py`.
- HTTP: `benches/api/setup_templates.py`; routes in `benches/api/urls.py`.
- Tests: `benches/tests/test_setup_templates.py`.

## Not in scope

- Specification requirements on a line ("bandwidth at least 200 MHz"). `equipment/actions/match` already
  evaluates these; a line could later hold `SpecRequirement`s.
- Holding units for a set-up (an equipment reservation per line) and assigning in one action.
- A frontend screen.
