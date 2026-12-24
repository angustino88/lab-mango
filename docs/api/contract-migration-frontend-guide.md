# API contract migration: frontend guide

What changes on the wire as the API is brought in line with the standards ([ADR 007](../architecture/decisions/007-api-contract-gate.md)).
Each section lists the renames for one feature. The OpenAPI schema in `openapi/` is authoritative; regenerate
client types from it.

## Patterns that apply everywhere

| Before | After | Rule |
| --- | --- | --- |
| User as `{id, username, display_name}` or `{id, username, full_name}` | `{id, name}`, `name` = full name, else username | REL-3 |
| Lookup with extras (`{id, name, code}`, status with `color_hex`) | `{id, name}`; read extras from the lookup's catalog endpoint | REL-3, REL-5 |
| `room_id` + `room_name` (one relation split over two keys) | `room: {id, name}` | REL-4, REL-16 |
| A bare id under the relation's own name (`"room": 5`) | `room_id` | REL-6 |
| Enum as `"open"` | `{"value": "open", "label": "Open"}` | ENU-1 |
| `active`, `occupied`, `overdue` | `is_active`, `is_occupied`, `is_overdue` | NAM-2 |
| `created`, `modified` | `created_at`, `updated_at` | NAM-3 |
| `period_start` / `period_end` | `period: {starts_at, ends_at}` | NAM-9 |
| `valid_from` / `valid_until`, `starts_on` / `ends_on` (dates) | `start_date` / `end_date` | NAM-3, NAM-9 |
| Polymorphic `{type, id, name}` | `{id, name, type}` (`type` stays a plain string) | REL-13 |

Write bodies are unchanged unless a section says so: relations are still written as `<relation>_id`, enums as
the plain `value` string.

## Changes by feature

Sections are added as each feature is migrated.

### Shared Labs shapes (rooms, stations, benches, equipment, licenses, bookings, downtime)

| Field | Before | After |
| --- | --- | --- |
| `actor`, `creator`, `borrower`, `ended_by`, `performed_by`, `auditor` | `{id, username, display_name}` | `{id, name}` |
| `availability` | `{value, blocked_by: {type, id, name}, condition, reason}` (plain strings) | `{status, blocked_by: {id, name, type}, condition, reason}`; `status`, `condition`, `reason` are `{value, label}` |
| Department `active` | boolean | `is_active` |
| Service record `kind`, `result` | plain string | `{value, label}`; `created` → `created_at` |

### Catalog (reference-data) records, all features

| Field | Before | After |
| --- | --- | --- |
| Parent relation, e.g. `city_id`, `country_id`, `vendor_id`, `category_id` | | unchanged (id form, REL-16) |
| Many-to-many, e.g. `categories` | array of ids under `categories` | `category_ids` on read and write |
| `active` (and other booleans) | boolean | `is_active`; list filter `?active=` → `?is_active=`; write key `is_active` |
| Choice columns (e.g. `value_type`) | plain string | `{value, label}` (written as the plain value) |
| Lab project `starts_on` / `ends_on` | date | `start_date` / `end_date` (read and write) |

### Downtime

| Field | Before | After |
| --- | --- | --- |
| `resource` | `{type, id}` | `{id, name, type}` |
| `state` | plain string | `{value, label}` |

### Licenses

| Field | Before | After |
| --- | --- | --- |
| `expiry_date` (a date-time) | `expiry_date` | `expires_at` |
| Agreement `valid_from` / `valid_until` | read and write | `start_date` / `end_date` |
| Agreement `billing_period` | plain string | `{value, label}` (written as the plain value) |

### Locations

| Field | Before | After |
| --- | --- | --- |
| Room slot `room`, station slot `station` | integer under the relation's name | `room_id`, `station_id` |
| Slot `occupied` | boolean | `is_occupied` |
| Room slot `slot_type` | plain string | `{value, label}` |
| City `country`, building `city` | nested object with `code` / `country` | `{id, name}` |
| Room history `room`, station history `station`, room observation `room` | integer under the relation's name | `room_id`, `station_id` |
| Storage layout `spec_source`, compartment `kind`, actuator `kind` | plain string | `{value, label}` |

Behaviour changes:

- `GET /api/labs/rooms/options`, `/stations/options`, `/cities/options` and `/buildings/options` need `q` or a
  parent filter, else 400 `invalid_query` with a `required` entry per accepted field: rooms `building_id` or
  `city_id`, stations `room_id` or `station_type_id`, cities `country_id`, buildings `city_id`. `include_ids` alone
  does not count; send it with `q` or a filter to keep a retired selection in the list.
- `POST /api/labs/{rooms|stations|benches}/{id}/actions/change-lifecycle` answer a disallowed move between known
  lifecycle values with 409 `invalid_state_transition` (was 422). An unknown value stays 422.

### Benches

| Field | Before | After |
| --- | --- | --- |
| Setup assignment `equipment` | `{id, uid, sku, name, kind}` | `{id, uid, name}`; the kind moves to the row as `equipment_kind: {id, name}` |
| Reference-data `types`, `groups`, `stations`; station reference-data `types`, `rooms` | unchanged keys | unchanged; marked `x-embedded-resource` in the schema |

### Expenses and financial report

| Field | Before | After |
| --- | --- | --- |
| Expense `expense_type`, `billing_period`; payment `transaction_type` | plain string | `{value, label}` on read; written as the plain value |
| Expense `valid_from` / `valid_until` | read and write | `start_date` / `end_date` |
| Payment `paid_at` (a date) | read and write | `paid_date` |
| Report `room_id` + `room_name` (items and `by_room`) | two keys | `room: {id, name}` |
| Report `expense_type`, `billing_period`, `payment_status`, `status` | plain string | `{value, label}` |
| Report item `valid_from` / `valid_until` | dates | `start_date` / `end_date` |

### Bench bookings: lab projects

| Field | Before | After |
| --- | --- | --- |
| `active`, `starts_on`, `ends_on` | | `is_active`, `start_date`, `end_date`; list filter `?active=` → `?is_active=` |

### Procurement

| Field | Before | After |
| --- | --- | --- |
| Requisition `status`; transaction `transaction_type`; allocation `resource_kind` | plain string | `{value, label}` on read; written as the plain value |
| Requisition detail `created` / `modified` | | `created_at` / `updated_at` |

### Monitoring events

| Before | After |
| --- | --- |
| `computer_id`, `computer_name` | `computer: {id, name}` |
| `bench: {id, sku, bench_name}` | `bench: {id, name}` |
| `agent_id`, `event_id` | `agent_key`, `event_key` |
| `action` (string) | `{value, label}` |
| `subject_type`, `subject_id`, `subject_name` | `subject: {type, key, name}` |
| `remote_user_displayname` | `remote_user_display_name` |
| Duplicates `source`, `event_type`, `category`, `object_name`, `object_id`, `details`, `details_str`, `created`, `modified` | removed; use `agent_key`, `action`, `subject`, `payload`, `occurred_at`, `reported_at` |

The write body is unchanged, including its legacy aliases.

### Resource audit

| Field | Before | After |
| --- | --- | --- |
| Audit `resource_type`, `resource_id`, `resource_name`, `resource_sku` | four keys | `resource: {id, name, type}` |
| Audit `auditor` | `{id, username, display_name}` | `{id, name}` |
| Audit `result` | plain string | `{value, label}` (written as the plain value) |
| Catalog item `resource_type` | plain string | `{value, label}` |
| Catalog item `expiry_date`, `deleted` | | `expires_at`, `is_deleted` |
| Catalog `meta.server_time` | | `meta.sync_started_at` |

### Leaderboard

`last_remote` → `last_remote_at`.

### Notifications

| Field | Before | After |
| --- | --- | --- |
| `message_type` | plain string | `{value, label}` on read; written as the plain value |
| `expiry_date` | read and write | `expires_at` |
| `target_user` | integer | `{id, name}` or `null` |
| `created` / `modified` | | `created_at` / `updated_at` |

### Equipment

| Field | Before | After |
| --- | --- | --- |
| `warranty_until` (date) | read and write | `warranty_end_date` |
| `calibration_required` | read and write | `is_calibration_required` |
| `calibration_overdue` | | `is_calibration_overdue` |
| Loan `batch_id`, `booking_id` | | unchanged |
| Loan `overdue` | | `is_overdue` |
| Placement `target_type` | plain string | `{value, label}` |
| Category `capabilities` | array of strings | array of `{value, label}` |
| Reference-data kind `category`, type `kind`, product model `manufacturer` | integer under the relation's name | `category_id`, `kind_id`, `manufacturer_id` |
| Product model specification `definition_id`, `name` | two keys | `definition: {id, name}`; `value_type` is `{value, label}` |
| Reference-data `owners` | `{id, username}` | `{id, name}` |
| Department / group catalog `active` | | `is_active`; group `department` is `{id, name}` |
| Computing activity `status`, `modified` | | `status` is `{value, label}`; `updated_at` |

### Resource mappings

| Before | After |
| --- | --- |
| Assignment `monitor` | `is_monitored` |
| Room slot `slot_type`, `status` | `{value, label}` |
| Station type `kind` (also the visual-models floorplan `stations[].type.kind`) | `{value, label}` |
| Rack item `rack_face`, `mount_type`, `zero_u_side` (null when not 0U); bench rack `rack_face` | `{value, label}` |

References between collections stay in the id form (`room_id`, `station_id`, `bench_id`, …): the client
joins them inside the response (REL-16).

### Dashboard

| Before | After |
| --- | --- |
| `bench_group: {id, name, description}` | `{id, name}` |
| `location: {station_id, station_name, room_id, room_name, building_name, slot_label}` | `location: {station, room, building, slot_label}` with `{id, name}` relations |
| Booking `user: {id, username, display_name}` | `{id, name}` |

### Analytics

| Before | After |
| --- | --- |
| `period_start` / `period_end` (summary, booked-vs-used, equipment availability, finance) | `period: {starts_at, ends_at}` |
| Booked-vs-used `bench_id` + `bench_name` | `bench: {id, name}` |
| Equipment availability `equipment_id` + `equipment_name` | `equipment: {id, name}` |
| Finance breakdown `source` | `{value, label}` |
| `lab-efficiency` and `booked-vs-used` accept a window of any length | at most 1830 days between `ends_at_gte` and `starts_at_lt`, else `400` with `invalid_range` on `starts_at_lt` |
| `lab-efficiency` has one row per bench and computer | one row per bench, which `top` and `order` now rank; `computer_name` lists its computers, separated by commas. A computer that stood on no bench keeps its own row, named "No bench" |
| `lab-efficiency` `duration` sums the active time of the sessions | official working hours (Mon-Fri 09:00-17:00 lab time) with someone logged in on the bench, idle or not; sessions that overlap count once. A bench used only outside those hours has no row |
| `lab-efficiency` `efficiency` and `booking` are per computer | per bench: `efficiency` (still 0 to 1) follows the new `duration`, `booking` counts the different bookings used on the bench in official working hours |

The 1830-day limit is breaking only for a custom period longer than about five years; no preset is. The two cards that
can meet it are "Bench utilization" (formerly "Computer utilization") and "Booked vs used hours": until they show the server's message, they answer such
a period with their general "Unable to load" alert, and Retry cannot help. The backend can be deployed first.

The `lab-efficiency` fields keep their names and types, but their values change meaning, so old and new percentages do not
compare. Deploy the backend first: the former card shows the new rows correctly, while the "Bench utilization" card on
the former backend lists a bench once per computer. No stored data changes.

### Agent API (`/agent/*`, `/api/agents`)

| Before | After |
| --- | --- |
| Agent `equipment` (integer), `equipment_sku`, `equipment_name` | `equipment: {id, name}` |
| Agent `state`, `key_algorithm`, `key_storage`; activity `status`; session log `access_type` | `{value, label}` |
| Agent `created` / `modified` | `created_at` / `updated_at` |
| Info `backend_id` | `backend_key` |
| Session log `event_id`, `login_time`, `logout_time` (request and response) | `event_key`, `login_at`, `logout_at` |
| `eligible`, `checked_in`, `completed`, `extended` | `is_eligible`, `is_checked_in`, `is_completed`, `is_extended` |
| Extension refusal `details[].limit` | `details[].limit_at` |

The stub agent (`tools/stubs/agent.py`) reads `backend_key`.

### Routing sync

No change: its payloads follow `docs/agent-platform/routing-sync.md` (response standard GEN-7) and carry
`x-protocol-spec` in the schema.

### Licenses

License product `vendor`: `{id, name, created_at, updated_at}` → `{id, name}`.

New write routes (additive, not breaking), for lab coordinators and admins:

| Route | Body | Result |
| --- | --- | --- |
| `POST /api/labs/licenses` | `sku`, `product_id`, `vendor_id`, `type_id`, `category_id` required; `name`, `remark`, `max_version`, `seats`, `expires_at`, `restriction_id`, `department_id`, `group_id`, `owner_id`, `identifier` optional | `201`, the license |
| `PATCH /api/labs/licenses/{id}` | any of the above except `sku` | `200`, the license |
| `DELETE /api/labs/licenses/{id}` | none | `204`; `409` while the license is assigned |

`identifier` (the license key) is write-only and never appears in a response. See
`core/labs/features/licenses/docs/spec.md`.

Additive on license reads: `assigned_equipment` (`[{id, uid, sku, name}]`), the equipment currently holding a
seat. Assigning beyond `seats` is now `409` (it used to succeed).

### Leaderboard (wire fix)

Persona, lab and export rows were sent unserialized, so `last_remote` was still on the wire. They are now
serialized: the key is `last_remote_at`, as documented.

### Leaderboard scorecards (breaking)

Members and benches are ranked by one scorecard ([kpis.md](../../core/labs/features/leaderboard/docs/kpis.md)); the score
on the board is the score in the assessment.

`leaderboard/export` returns the member or bench rows below, so it changes with them.

| Endpoint | Before | After |
| --- | --- | --- |
| Member and bench rows, `leaderboard/users/{id}/profile` | `points` | `score` (0-100, null with too little evidence) |
| Member rows | `wfo_rate`, `wfh_rate` | `office_session_rate`, `home_session_rate`, `unknown_location_rate`, `access_location` |
| Member and bench rows | `booking_compliance` | `booking_attendance`, with `resolved_bookings` and (members) `attended_bookings` |
| Member rows | `usage_efficiency` | removed; see `session_hours` against `session_hours_target` |
| Member rows, new | | `released_hours` |
| Bench rows, new | | `session_hours`, `session_hours_target`, `availability`, `reserved_unused_rate`, `reserved_unused_minutes`, `held_minutes`, `nominal_minutes`, `available_minutes` |
| `.../assessment` | values and targets always 0-1 | `unit` says `ratio` or `hours`; `target` may be null; `attainment` is new |
| `.../weekly-usage` | always 168 slots of 0; query parameters ignored | session minutes; optional `date_gte` / `date_lt` (default: the last 30 days); any other parameter is a 400 |

Same name, new meaning (bench rows):

| Field | Before | After |
| --- | --- | --- |
| `utilization_rate` | active time against nominal hours | time with at least one session against available hours; null without available hours |
| `utilization_rate`, later change | time with at least one session at any hour | only official working hours (Mon-Fri 09:00-17:00 lab time) with at least one session; target 70% instead of 60%. `score`, rank and the assessment of a bench move with it, for past periods too |
| `booking_fill` | booked time against nominal hours | time the bookings held the bench against available hours; null without available hours |
| `downtime_minutes` | always 0 | recorded downtime in the window |

New query parameter on the leaderboard rankings, export, profiles, weekly usage and assessments: `all_time=true` covers
the day of the lab's first recorded session until now, at most 1830 days. Sending no parameters still means the last 30
days. It is a 400 together with `date_gte` or `date_lt`. In an assessment `previous_value` and `previous_score` are then
null, and `previous_period` can be ignored. A date window may now cover 1830 days instead of 731.
Deploy every backend before the web app that sends `all_time`, and roll the web app back first: an older backend answers
400 to the unknown parameter.

Assessment `kpis[].kpi.value`:

| Before | After |
| --- | --- |
| `show_up_rate` | `booking_attendance` |
| `early_release_rate` | `release_rate` |
| `booking_utilization_rate`, `booking_occupancy_rate` | unchanged |
| `bench_utilization_rate` | same name; value and target changed with `utilization_rate` above |
| `active_time_ratio`, `slot_adherence_rate`, `ad_hoc_session_rate`, `workday_utilization_rate`, `extended_hours_activity` | no longer assessed |
| | new: `session_hours`, `availability`, `reserved_unused_rate` |

Migration: the web app has read the new fields since its scorecard release, and nothing else in this repository reads the
old ones, so they are replaced without a deprecation period. Any other client of these endpoints must switch before this
is deployed. Rolling back is redeploying the previous version: there is no migration and no stored data to change.

### Service Desk tickets

| Field | Before | After |
| --- | --- | --- |
| Every user (`requester`, `assignee`, `created_by`, `resolved_by`, `author`, `uploaded_by`, `linked_by`, `unlinked_by`, watcher `user`, team `lead` / `members`) | `{id, username, full_name}` | `{id, name}` |
| Ticket list / detail `category`, `priority`, `status` | full catalog objects | `{id, name}`; color, rank, code and `system_state` come from the catalog endpoints |
| `team` (tickets, categories, canned responses) | `{id, name, code}` | `{id, name}` |
| `ticket_type`, `source`; comment `visibility`; attachment `scan_status`; activity `event_type`; link `link_type`; status `system_state`; settings `default_ticket_type` | plain string | `{value, label}` (written as the plain value) |
| `parent`, `children`, link `ticket` | `{id, key, subject, status, system_state}` | `{id, name}`, `name` = `"<key>: <subject>"` |
| Resource link `resource_type`, `resource_id` | two keys | `resource: {id, name, type}` |
| Activity `correlation_id` | | `correlation_key` |
| Status transition `from_status`, `to_status` | full status objects | `{id, name}` |
| Status `pauses_sla` | read and write | `is_sla_paused` |
| Transition `requires_reason`, `requires_resolution` | read and write | `is_reason_required`, `is_resolution_required` |
| Settings `requesters_can_set_priority`, `sla_enabled`, `csat_enabled` | read and write | `can_requesters_set_priority`, `is_sla_enabled`, `is_csat_enabled` |
| Queue stats `priority_id` + `name`, `team_id` + `name`, `user_id` + `username` | two keys each | `priority`, `team`, `assignee` as `{id, name}` (`assignee.name` is the display name) |
| Resource ticket summary `system_state` | plain string | `{value, label}` |

### Money (all features)

Every amount is one `{amount, currency}` object (FMT-2), named by its role (FMT-7), and the same object is
sent on write (TYP-4): `amount` is a decimal string, `currency` is ISO 4217 uppercase. Money that belongs to a
parent (a payment of an expense, a line of a requisition) must use the parent's currency; another currency is
`422`.

| Where | Before | After |
| --- | --- | --- |
| Expense (read and write) | `amount`, `currency`, `amount_display` | `cost` |
| Expense payment (read and write) | `amount` | `total` |
| Financial report summary | `total_budgeted`, `total_paid`, `total_pending`, `total_refunded` | `budgeted`, `paid`, `pending`, `refunded` |
| Financial report items and breakdowns | `amount`, `paid_amount`, `pending_amount` (+ item `currency`) | `cost`, `paid`, `pending` |
| Requisition (read and write), requisition detail, draft header | `currency`, `total_amount` (+ `total`) | `total` |
| Requisition line `unit_price` (read and write, draft lines too) | decimal | `{amount, currency}` |
| Requisition transaction (read and write) | `amount` | `total` |
| Allocation `acquisition_price` (write) | decimal | `{amount, currency}` (read was already an object) |
| License agreement write | `price`, `currency` | `price` (read was already an object) |

### Free-text search: `q`

Every list that searches by free text takes `?q=` (QRY-7), 1 to 200 characters. `?search=` is **removed**: it is
no longer in the schema and a request that sends it is rejected as an invalid query. Move every call to `q`.

### Operations are actions (ACT-1)

| Before | After |
| --- | --- |
| `POST /api/service-desk/tickets/{key}/assign` | `POST /api/service-desk/tickets/{key}/actions/assign` |
| `POST /api/service-desk/tickets/{key}/transitions` | `POST /api/service-desk/tickets/{key}/actions/transition` |
| `POST /api/service-desk/tickets/{key}/csat` | `POST /api/service-desk/tickets/{key}/actions/submit-csat` |
| `POST /api/labs/equipment/{id}/assignment` (sets the assignment) | `PUT /api/labs/equipment/{id}/assignment` |
| `POST /api/labs/benches/{bench_id}/actions/unfavorite` | `DELETE /api/labs/benches/{bench_id}/actions/favorite` |
| `DELETE /api/labs/licenses/{license_id}/actions/assign` | `POST /api/labs/licenses/{license_id}/actions/unassign` (same `{equipment_id}` body; answers `200` with the released assignment instead of `204`, and `409` `invalid_state_transition` instead of `404` when the equipment does not hold the license; DELETE is removed, 405) |
| `GET/POST/DELETE /api/labs/equipment/{id}/actions/assign` | `GET/PUT/DELETE /api/labs/equipment/{id}/assignment` |
| `GET/POST /api/labs/lab-monitoring` | `GET/POST /api/labs/monitoring-events` |
| `GET /api/labs/lab-monitoring/export` | `GET /api/labs/monitoring-events/export` |
| `GET /api/labs/financial-report` | `GET /api/labs/expenses/report` |
| `GET /api/labs/analytics/lab-group` | `GET /api/labs/analytics/bench-group` |
| `GET /api/labs/analytics/dashboard-summary` | `GET /api/labs/dashboard/summary (different payload: check the schema)` |
| `GET /api/labs/lab-dashboard/summary` | `GET /api/labs/dashboard/summary` |
| `GET /api/labs/profile/{id}` | `GET /api/labs/benches/{id}/profile` |
| `GET /api/labs/weekly-usage/{id}` | `GET /api/labs/benches/{id}/weekly-usage` |
| `GET /api/labs/users/profile/{id}` | `GET /api/labs/leaderboard/users/{id}/profile` |
| `GET /api/labs/users/weekly-usage/{id}` | `GET /api/labs/leaderboard/users/{id}/weekly-usage` |

The old routes are **removed**: they are no longer routed or in the schema, so calls to them fail (404, or 405
for `POST /api/labs/equipment/{id}/assignment` and `DELETE /api/labs/licenses/{license_id}/actions/assign`).
Request and response bodies of the new routes are unchanged.

### Licenses, license checks, and telemetry breaking fixes

- `GET /api/labs/license-checks/{check_id}/runs` is now paginated (`meta.pagination` + `data: LicenseCheckRun[]`,
  accepting `page` and `page_size`; unknown query keys are `400`) instead of returning `{data: {items: [...]}}`
  capped at 500 rows. It still lists the newest run per computer.
- Sending a key the server sets (for example `id`, `status`, `seats_in_use`, `revision`, a device's `state`, or
  `created_at`) in a license, license-check, or telemetry write body now returns `422` `read_only_field` on that
  key instead of `unknown_field` (BDY-7). Those keys are `readOnly` in the request schemas: build request bodies
  from the writable fields only.
- Telemetry device conflicts are split: an action the device's state does not allow (claiming a device twice,
  changing a retired one) is `409` `invalid_state_transition` (ACT-3); a gateway ID on a source route, or the
  reverse, is `409` `telemetry_device_role_mismatch`. Both replace `telemetry_device_state_conflict`.
