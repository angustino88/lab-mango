# Design: Set up calibration on the equipment, show it everywhere

- Tier: T2 (migration and check constraints, additive public API field)
- Status: Implemented on branch `claude/wonderful-hypatia-6dazv5`; needs human approval before merge.
- Builds on: [maintenance service records](maintenance-service-records.md) (phase A). Roadmap
  [P1.1](professional-lab-management-roadmap.md#p11-maintenance-and-calibration-management).
- Scope: `core/labs/models/resource/equipment/equipment.py`, migration `labs/0001_initial`,
  `core/labs/features/equipment/{api,application}`, OpenAPI, frontend `beauty`
  (`features/lab-equipment`, `features/maintenance`).

## Problem

Calibration is set up in two places that do not know each other:

1. The equipment form has only a yes/no switch, `calibration_required`. It says nothing about *how often*.
2. The next due date is typed by hand on every service record on the Maintenance page.

So the system cannot propose a due date, and the person who edits equipment does not see the calibration
plan or its state. They have to know that the Maintenance page exists. Lab users who lend or set up a
unit see a calibration state only once it is overdue.

## Decision

### One place to set it up: the equipment

A new nullable column `Equipment.calibration_interval_months` (1 to 120). The form shows one control,
**Calibration**, with these values:

| Choice | `calibration_required` | `calibration_interval_months` |
|---|---|---|
| Not required | false | null |
| When needed (no fixed interval) | true | null |
| Every 3, 6, 12, 24, 36 or 60 months | true | N |

Database guards (rule 4):

- `equipment_calibration_interval_range`: the interval is empty or between 1 and 120.
- `equipment_calibration_interval_requires_calibration`: an interval is only stored when calibration is
  required. Turning calibration off therefore clears the interval in the same write. The form sends both
  fields. When a client turns calibration off but keeps the interval, the API answers 422 on
  `calibration_interval_months`. A value outside 1 to 120 is refused with 400 by the field validators,
  which the OpenAPI schema shows as `minimum: 1, maximum: 120`.
- Any other interval (for example 18) can be stored through the API. The form then offers it as an extra
  choice, so editing the unit does not lose it. The form has no free-entry box.
- The workbook import has no interval column. A row with "Calibration Required = No" also clears the
  interval, so the import can still turn calibration off (`workbook_import/application/equipment.py`).

`category.calibratable = false` still refuses calibration (`_category.validate_category_fields`). The
interval follows the same rule because it needs `calibration_required`.

### Due dates come from the interval

Recording a calibration of a unit with an interval pre-fills **Next due = date done + interval**. The
person can still change it, for example to the date printed on the certificate. Records keep the date they
were saved with. A later change of the interval applies from the next calibration on and never rewrites
history.

The service record API is unchanged: an omitted `next_due_at` still means "no fixed date". The pre-fill is
done in the form. The server does not apply a default (see alternatives).

### Visible wherever the equipment is

- **Equipment list:** a *Calibration* column with the status (Calibrated, Due soon, Overdue, Calibration
  needed) and the next due date. It replaces the yes/no column.
- **Equipment details:** the summary shows the real `calibration_status`, the plan ("Every 12 months"), the
  last calibration and the next due date, with a **Record calibration** button.
- **Lend and bench actions:** besides the existing overdue block, a warning for *due soon* and
  *calibration needed* (owner decision D1: warn only).
- **Maintenance page, calibration tab:** a *Plan* column; *Record calibration* pre-fills the due date.

## API

Additive and non-breaking. Every equipment read payload gets `calibration_interval_months` (integer or
null), and equipment create and update requests accept it. No route, task name or status value changes.

## Migration

No new migration. No database is deployed yet, so the column and its two check constraints are folded
into `labs.0001_initial`, as ADR 005 does for every pre-release schema change (owner decision, 2026-12-20).
A database created from an earlier `0001_initial` does not get the column: recreate it, as for any
other change folded into `0001`.

## Not in this change

- Default intervals per equipment category: a planned follow-up. It would fill the interval for many units
  at once.
- Reminders and the daily job (phase B), work orders (phase C).
- Workbook import and export columns for the interval.
- Server-side default `next_due_at` from the interval.

## Alternatives considered

- *A server default for `next_due_at` from the interval.* Rejected for now: it changes what an omitted field
  means on a deployed endpoint (rule 6). It also hides the date from the person who holds the certificate.
- *A `MaintenancePlan` model (resource, kind, interval, lead time).* The right long-term shape for
  inspections and safety tests on all resource types. It is too large for this step and needs owner
  decisions on work orders. The column can later move into a plan with a data migration.
- *`calibration_interval_days`.* Labs and certificates state intervals in months or years. Months avoid
  the odd day counts that leap years and month lengths would produce.

## Tests

Backend: `core/labs/features/equipment/tests/api/test_calibration_interval.py`. It covers create, update,
clearing, both constraints, the payload field, and the non-calibratable category. The workbook import test
`test_turning_calibration_off_clears_the_interval_set_in_the_app` covers the import rule. Frontend:
`calibrationPlan.test.ts` covers the plan control mapping, the due-date arithmetic, and the form's pre-fill
decisions: the initial date, following the done date, and the person's own date winning.
