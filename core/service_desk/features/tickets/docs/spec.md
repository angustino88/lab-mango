# Feature Specification: Service Desk & Ticket Management (`core/service_desk/features/tickets`)

> Status: Implemented. Verified against `api/urls.py`, `api/views.py`, `application/policies.py` and migrations on 2026-11-09. This is the only ticket specification; it replaced the Jira-era draft (`docs/support-ticket-management-spec.md`, removed).

## 1. Domain Overview & Purpose
Internal incident / service-request desk with resource traceability (bench, equipment, license, station, room),
replacing the external Jira dependency. Modelled on ITIL service desks (Jira Service Management, Zendesk, ServiceNow):
typed tickets, impact/urgency-driven priority, SLA clocks, team queues, watchers, ticket links, CSAT and a dashboard.

## 2. Data Model & Invariants

### 2.1 `Ticket`
| Group | Fields |
|---|---|
| Identity | `key` (`SUP-000123`, immutable, unique), `number` (PG sequence `ticket_number_seq`), `idempotency_key` |
| Content | `subject` (200), `description`, `external_reference` (vendor RMA / legacy Jira key), `page_path` (optional relative SPA route, query/fragment stripped, PG check constraint), `client_context` (optional allowlisted diagnostics map: `browser`, `os`, `viewport`, `theme`, `app_version`, `language`) |
| Classification | `ticket_type` (`incident`, `service_request`, `problem`, `change`, `question`, `bug`, `feature_request`, `feedback`), `source` (`web`, `email`, `phone`, `walk_in`, `api`, `system`), `impact` / `urgency` (`1` high … `3` low, optional), `category` FK (optional on create: defaults to matching active code, `general`, or first active), `priority` FK, `labels` M2M |
| Ownership | `requester`, `created_by`, `assignee` (optionally picked automatically on create, see 3.8), `team` FK (defaults from `category.default_team`), `parent` FK (one level of sub-tickets) |
| Workflow | `status` FK, `version` (optimistic lock), `due_date`, `reopen_count` |
| Resolution | `resolution_code` (`fixed`, `workaround`, `cannot_reproduce`, `duplicate`, `wont_fix`, `user_error`, `vendor`), `resolution_summary`, `root_cause`, `resolved_by`, `resolved_at`, `closed_at` |
| SLA | `response_due_at`, `resolution_due_at`, `sla_paused_at`, `sla_paused_seconds`, `response_breached_at`, `resolution_breached_at`, `first_response_at` (`feature_request` and `feedback` tickets bypass SLA clocks) |
| CSAT | `csat_score` (1-5, DB check), `csat_comment`, `csat_submitted_at`; detail responses expose `can_submit_csat` |
| Timeline | `created_at`, `updated_at`, `last_activity_at` (bumped by every audit event except passive SLA events) |

Constraints: a ticket cannot be its own parent; sub-tickets are at most one level deep.

### 2.2 Configuration entities
- `TicketCategory` (`name`, `code` → options `sku`, `default_team`, `default_assignee` = category delegate), `TicketPriority` (`rank`, `code`, `color_hex`, `response_target_minutes`, `resolution_target_minutes`, `is_default`).
- `TicketStatus` (`system_state` ∈ `open|active|waiting|done`, `color_hex`, `is_initial`, **`is_final`** = closed terminal status, **`pauses_sla`**). Validation: final ⇒ `done`; initial ⇒ `open`; `done` cannot pause SLA.
- `TicketStatusTransition` (`allowed_roles`, `requires_reason`, `requires_resolution`) - the only way status may change.
- `ServiceDeskTeam` (`code`, `lead`, `members`, `assignment_strategy` ∈ `manual|round_robin|load_balanced` (DB check), `max_open_tickets_per_member` (null or ≥ 1, DB check), `last_auto_assignee` = round-robin cursor, not exposed), `TicketLabel` (case-insensitively unique), `CannedResponse` (optional team scope; one active title per team and one for every agent (team empty); placeholders `{{requester_name}}`, `{{ticket_key}}`, `{{agent_name}}`).
- `ServiceDeskSettings` singleton: reopen/auto-close windows, attachment limits, comment edit window, `requesters_can_set_priority`, `sla_enabled`, `sla_at_risk_percent`, `csat_enabled`, `csat_window_days`, `default_ticket_type`.
- **Baseline configuration** (`defaults.py`): every `migrate` (or `provision_reference_data`) creates, for each group whose table is empty, the workflow Open → In Progress ⇄ Waiting for Customer (pauses SLA) → Resolved → Closed (final) with its transitions, priorities Critical/High/Medium (default)/Low with SLA targets, and a `General` category. Groups that already hold any row are never touched, so admin edits are kept. Statuses are also editable in the Django admin.

### 2.3 Collaboration entities
`TicketWatcher` (unique per ticket+user), `TicketLink` (`relates_to`, `duplicates`, `blocks`, `caused_by`; unique, no self-links; `relates_to` is symmetric), `TicketComment`, `TicketAttachment`, `TicketResourceLink`.

### 2.4 `TicketActivity` (audit)
Append-only. Enforced by model `save/delete` guards **and** PostgreSQL triggers (`trg_prevent_ticket_activity_update|delete` calling `prevent_ticket_activity_modification()`, migration 0002). Event types now include `watcher_added/removed`, `ticket_linked/unlinked`, `sla_breached/paused/resumed`, `csat_submitted`. Field edits are recorded as `updated` with a `changes` map.

## 3. Business Rules

### 3.1 Roles and visibility (security)
- Service desk roles come only from Labs roles (`core.users.public`): Labs `admin` and superusers are support
  admins; Labs `coord` is a service desk agent; everyone else is a requester. Django group names grant nothing
  (owner decision 2026-11-11). Roles are configured on URS groups in Django admin.
- Agents/admins see all tickets. Requesters see tickets they requested, created, or watch.
- An invisible ticket is indistinguishable from a missing one (**404**), for list, detail, comments, activity, attachments (incl. download), resource history and every mutating command.
- Internal notes, restricted attachments and their activity entries are agent-only.

### 3.2 Priority resolution on create
`priority_id` → else derived from `impact × urgency` (score = impact + urgency − 1, spread over active priorities ordered by `rank`) → else the default priority → else `TicketCreationDisabledError`. If `requesters_can_set_priority` is off, a requester's `priority_id` is ignored.

### 3.3 SLA
- Deadlines are set at creation from the priority targets (wall-clock minutes). Disabled via `sla_enabled`; tickets with a target-less priority have none.
- Entering a `pauses_sla` status stores `sla_paused_at`; leaving it pushes pending due dates out by the paused time and accumulates `sla_paused_seconds`. A requester reply that auto-resumes a ticket (waiting → active) does the same.
- Only a **public reply by an agent other than the requester** sets `first_response_at` (internal notes never stop the response clock).
- Changing priority re-bases open deadlines on `clock base + target + sla_paused_seconds`. Each clock's base is `created_at` unless it restarted: reopening sets `resolution_clock_base_at`, reclassifying into an SLA-bound type sets both `*_clock_base_at` (migration 0006; empty means `created_at`). Reopening restarts the resolution clock.
- `feature_request` and `feedback` tickets never run clocks (`sla_applies` in `sla.py`): no deadlines on create or reopen, no pause bookkeeping or `sla_paused/resumed` events, and they are skipped by the breach scan and the stats SLA counts. Reclassifying one to an SLA-bound type starts both clocks at that moment (paused if its current status pauses SLA), so time spent as feedback is never an instant breach.
- `service_desk.flag_sla_breaches` stamps `*_breached_at` exactly once, writes an `sla_breached` activity and notifies assignee + team lead.
- API exposes `sla` = `{state, paused, response{state,due_at,breached_at}, resolution{…}}`, `state ∈ none|ok|at_risk|breached|paused|met`.

### 3.4 Notifications (transactional outbox)
Recipients: requester, assignee, **watchers** (never for internal notes), **team members** for new/routed tickets (all agents if no team). **New tickets that end up with no assignee** (none given, no category delegate or team strategy picked one, or the assignee cannot view the ticket) are also broadcast to lab management, never with the description text (requester, type, category, priority, team and a link only). Assigned tickets are not broadcast:
- by e-mail to every active **lab management mailing list** (`LabManagementEmail`, managed in the Django admin under Users and read through `core.users.public.lab_management_email_addresses`); one outbox row per address (`recipient` empty, `recipient_email` set);

**Power Automate / Teams:** when `SERVICE_DESK_TEAMS_WORKFLOW_URL` is set (host must be in `SERVICE_DESK_TEAMS_ALLOWED_HOSTS`), every new unassigned ticket, assignment, routing, public comment, status change, resolve, reopen and SLA breach is POSTed to the flow as JSON data plus a ready-made Adaptive Card (`card`) that the flow posts as is. Contract: [power-automate.md](power-automate.md) and [power-automate-payload.schema.json](power-automate-payload.schema.json). One outbox row per event with channel `teams` and no recipient; no descriptions or comment text are sent. Transient HTTP failures retry with backoff; permanent ones fail at once. Only a code is stored, never the URL.

A DB check constraint (`outbox_user_or_address_recipient`) allows a user row (e-mail or in-app), an address row (e-mail only) or a Teams row (no recipient). Outbox rows are leased (`SELECT … FOR UPDATE SKIP LOCKED` + 5-minute lease) so concurrent workers never double-send; e-mail bodies are HTML-escaped and deep links absolute (`SERVICE_DESK_BASE_URL`).

**Ticket edits** (`ticket_updated`, e-mail + in-app to requester, assignee and watchers, never the editor) are filtered by `NOTIFIED_UPDATE_FIELDS` in `application/notifications.py`: subject, priority, category, type, due date and description. The message lists only those fields as before/after rows; the description is reported as "Updated" without its text. Impact, urgency, external reference, team, labels and parent are recorded in the activity history only (a team change still sends the in-app `ticket_routed` note to the new team). E-mails use the shared `emails/email_base.html` layout via `emails/service_desk_notification.html`. **Anti-spam:** edits are not sent one by one. Each edit merges into the recipient's pending update message for the ticket (per channel); it is sent once the ticket has been quiet for 5 minutes (`UPDATE_QUIET_PERIOD`), and at the latest 15 minutes after the first edit (`UPDATE_MAX_DELAY`). Merged rows keep the first "before" and latest "now" per field, list every editor, and drop fields edited back to their original value (nothing is sent if all edits were undone). A message a worker has already claimed is never merged into: the next edit starts a new one.

### 3.5 Attachments
Type/size/count limits (from `ServiceDeskSettings`) and magic-byte checks. The default allow-list covers images (png, jpg, gif, webp, bmp), documents (pdf, doc/docx, xls/xlsx, ppt/pptx, odt/ods/odp, rtf, md), text/data/logs (txt, log, csv, json, xml) and zip; migration `0002` widens installations still on the original list. Scanning is pluggable: set `SERVICE_DESK_ATTACHMENT_SCANNER` to a dotted callable `(attachment) -> AttachmentScanStatus`. Without it uploads are `clean` immediately and verified by SHA-256 integrity; with it uploads start `pending` and **cannot be downloaded** (409) until scanned clean.

### 3.6 Ticket workspace

Support staff can choose an assignee when creating a ticket and can optionally subscribe watchers.
The people selector returns active users and limits assignee suggestions to service desk staff. The existing
assignment API remains compatible with older clients. Assignment notifications go to assignees who can
view the ticket. Watcher subscriptions persist in the same transaction as the ticket, including when
the requester is explicitly selected. A create replay key belongs to its original actor. A collision
with another actor returns 409 with `idempotency_key_conflict`.

Ticket detail includes `available_transitions` for the viewer, with the target status, finality, SLA
pause, and required input. Only active, configured destinations are included. Transitions out of a
done state apply the reopen policy regardless of the destination name. Reopening clears the current
outcome and keeps the previous outcome in activity history. Existing resolution codes still work.
The ticket editor offers request-type outcomes such as fulfilled, partially fulfilled, guidance
provided, change implemented, declined, and withdrawn.

### 3.7 Work logs
- Anyone who can view a ticket can list its work logs and record effort. An entry's author and service desk agents or admins can edit or remove it. Entries are visible to the same people as the ticket, including its watchers.
- Each entry records 1–14,400 whole minutes, a start timestamp (defaults to the current time), and an optional description up to 4,000 characters. Lists use page-number pagination and sort by most recent start, then highest entry ID.
- Create requires a UUID `Idempotency-Key`. The actor can replay the original result for 24 hours with the same key, ticket, and input. Edits and deletes require the current entry `ETag` in `If-Match`. A stale edit or delete returns 412. A no-op edit retains its ETag.
- Reports share the same scope and filters across entries, totals, and contributor rollups. Personal reports cover the caller's entries on tickets they can still view. Ticket reports require visibility of that ticket. Cross-ticket team reports require service desk staff permissions. The team filter follows a ticket's current team. Start-time bounds are inclusive at the start and exclusive at the end.
- Work-log writes lock the parent ticket before reading or modifying the entry. Changes and their activity record commit together. Activity records include the duration, and edit events capture changed fields. An activity record survives removal of the entry.

### 3.8 Automatic assignment on create
`application/auto_assign.py::pick_auto_assignee` runs inside `create_ticket`'s transaction when the ticket has no explicit assignee. Precedence:
1. Explicit `assignee_id` from an agent (unchanged).
2. The category delegate (`TicketCategory.default_assignee`), if active, still a service desk agent (`service_desk.handle`) and not the requester.
3. The team's `assignment_strategy`: `manual` (default; nobody is picked), `round_robin` (next eligible member after `last_auto_assignee`, ordered by user id, wrapping), `load_balanced` (fewest open tickets, i.e. status not `done`; ties follow the round-robin order). Eligible members are active, hold `service_desk.handle`, are not the requester, and are below `max_open_tickets_per_member` when set. Load counts a member's open tickets across all teams; the category delegate is not subject to the cap.
4. Nobody eligible: unassigned, and the team (or every agent) is notified as before.

The chosen rule is stored in the `created` activity payload as `auto_assignment_rule` (`category_delegate`, `round_robin`, `load_balanced`). The assignee gets the usual "Ticket assigned" e-mail + in-app message. Race guard: the team row is locked (`SELECT … FOR NO KEY UPDATE`, also taken by `update_team` so a team save cannot write back a stale cursor) before reading the cursor and load counts, so concurrent creations for one team are serialized (lock order: team row, then the new ticket). Automatic assignment applies on create only; re-routing an existing ticket to another team does not reassign it.

Admin API: `POST/PATCH /api/service-desk/teams` accept `assignment_strategy` and `max_open_tickets_per_member` (`null` removes the cap); `POST/PATCH /api/service-desk/categories` accept `default_assignee_id` (`null` removes the delegate; must be an active agent, else `422`). Responses add `assignment_strategy` (`{value, label}`), `max_open_tickets_per_member` and `default_assignee` (`{id, name}` user reference).

### 3.9 Working hours
With `is_business_hours_enabled`, deadlines, pauses and the at-risk percentage count only time inside `business_hours` (weekday 0 = Monday, several windows a day, a close time of `00:00` means midnight) in `business_timezone`, and never on `holidays`. Off by default: clocks run 24/7 as before. A ticket keeps the clock type it started with (`is_sla_in_working_hours`): switching working hours on or off affects tickets created, or reclassified into an SLA-bound type, afterwards. Editing the hours or holidays keeps stored deadlines too, but measures the used percentage of open working-hours tickets with the new hours. Set at least 8 working hours a week. The at-risk percentage is time used of the *current* clock, so a reopened ticket starts at 0 %. A paused clock shows `paused`, unless it was already overdue when it paused.

### 3.10 Early warnings
`service_desk.send_sla_warnings` alerts once per ticket, clock, stage and clock cycle (`TicketSlaAlert`): `warning` at `sla_at_risk_percent` to the assignee (the team when unassigned), `escalation` at `sla_escalation_percent` to the team lead. Nothing is sent for paused, met or breached clocks, and no escalation while the team has no active lead.

### 3.11 Priority after triage
When an agent changes impact or urgency, the priority is derived again (§3.2), unless the same request sets `priority_id` or the priority was set by hand (`is_priority_set_by_hand`: chosen in the form, by a template or by an agent; older tickets, where it is empty: the priority differs from what the previous pair derives). Clearing both returns to the default priority. The `updated` activity then carries `is_priority_derived`. A requester's edit never changes the priority.

### 3.12 Out of service, repair, verification
A lab coordinator (`lab_operations.manage` and `service_desk.handle`) takes a room, station, bench or equipment unit linked to the ticket out of service. This opens a labs downtime window; overlapping bookings are refused (`409`) unless `cancel_conflicting_bookings`. States: `out_of_service → repaired → returned`; a failed check goes back to `out_of_service`; `cancelled` ends an outage recorded by mistake. The resource is back in use only after a passed verification, which writes a labs service record and ends the window. The record keeps the schedule of its kind; when that is overdue a new `next_due_at` is required (`422`). One open outage per resource. When the downtime was ended on the labs screens instead, the next outage of that resource closes the old one as `released`, at the time the downtime ended (nobody verified it here). A passed check is refused (`409`) while any other current downtime covers the resource, maintenance included; downtime of its room or station is not checked. An outage may start before approval: safety comes first. Requesters, watchers and approvers see the state and times, not the staff notes. Resolving a ticket with an open outage records `unverified_outages` in the activity, or is refused with `repair_verification_required` when `is_repair_verification_required` is on.

### 3.13 Request templates and approval
A template (Django admin) has its own questions, checklist, routing defaults and optional approvers. `request_template_id` and `form_answers` on create are validated per question (`422`, field `form_answers.<key>`). Questions with answers and the checklist are copied to the ticket, so later template edits never change it. Checklist steps are visible to agents only.
With approvers, the ticket gets a `pending` approval: the SLA is paused and the ticket cannot move to an active or done status (`approval_required`); pending or rejected, it can only be finished as declined, duplicate or withdrawn, or closed without an outcome. Once an approval exists, the requester can no longer change subject, description, type or category (`request_locked_by_approval`); agents can, and the history shows it. Approvers can read the ticket, also after deciding, but not add files, work logs, resources or themselves as watcher. Only an approver or a service desk administrator decides, never the requester or the person who filed it. If no configured approver is left, administrators decide.

### 3.14 Agent workspace
- Presence: an agent's page calls `PUT presence` every 20 s; the answer lists other agents seen in the last 60 s.
- Saved views belong to one agent and hold a queue query string (at most 50).
- Bulk: up to 100 tickets, one operation per ticket and action, through the same commands as single changes. `atomic` rolls back on the first failure; `partial` reports a result per operation.

### 3.15 Report
`GET reports?days=7..365&team_id=`: SLA compliance (tickets with a target that were answered or resolved in the window, or breached in it without an answer or resolution), reopen rate, current backlog by age, tickets created and resolved per week, categories, and the resources with most tickets with their outages through tickets of the chosen team; only the hours inside the window count.

## 4. API
Base `/api/service-desk/`. All responses use the [standard envelope](../../../../../docs/api/response-standard.md). `{key}` is the ticket key. "any" means `HasAPIKey | IsAuthenticated`; "visible" applies §3.1. Generated contract: `openapi/service-desk-tickets.yml`.

| Method & Path | Access | Purpose |
|---|---|---|
| `GET/POST tickets` | any / any | List (scoped, filterable) / create |
| `POST tickets/bulk` | agent | Change up to 100 tickets (§3.14) |
| `GET reports` | agent | Service report (§3.15) |
| `GET request-templates` | any | Request forms (§3.13) |
| `GET/POST saved-views`, `GET/DELETE saved-views/{id}` | agent (own) | Saved queue views |
| `POST tickets/{key}/actions/{approve,reject}` | approver, admin | Decide a request; `comment` required to reject |
| `POST tickets/{key}/actions/start-outage`, `POST tickets/{key}/outages/{id}/actions/{record-repair,verify,cancel}` | lab coordinator | Repair workflow (§3.12) |
| `PATCH tickets/{key}/checklist-items/{id}` | agent | Tick a step |
| `PUT tickets/{key}/presence` | agent | Heartbeat; returns other viewers |
| `GET tickets/stats?days=30` | agent | Workload, SLA health, throughput, CSAT |
| `GET/PATCH tickets/{key}` | visible (requester may edit only while `open`) | Detail / partial update (`version` required); `label_ids`, `team_id`, `parent_key` are agent-only; labels read as `{id, name}` and are written only by `label_ids`; `null` clears `team_id`, `due_date`; empty `parent_key` clears parent |
| `POST tickets/{key}/actions/assign` | agent | Assign / reassign (`version` optional) |
| `POST tickets/{key}/actions/transition` | per `TicketStatusTransition.allowed_roles` | Change status; accepts `reason`, `resolution_code` as the transition requires |
| `POST tickets/{key}/resources`, `DELETE …/resources/{type}/{id}` | link: agent, or a requester who can view the resource; unlink: agent | Link / unlink lab resources |
| `POST tickets/{key}/watchers`, `DELETE …/watchers/{user_id}` | visible (self) / agent (others) | Follow (`user_id` optional) / unfollow by path |
| `GET/POST tickets/{key}/links`, `GET/DELETE …/links/{id}` | read: visible; write: agent | Ticket links; each link carries the other ticket (`ticket`) and its `ticket_status` and `ticket_system_state` |
| `POST tickets/{key}/csat` | requester | Rate 1-5 within `csat_window_days` of resolution |
| `GET/POST tickets/{key}/comments`, `GET/PATCH/DELETE …/comments/{id}` | visible (internal notes: staff); edit/delete by author within the edit window | Public replies and agent-only internal notes (list paged) |
| `GET people/options` | agent | Search active people for watchers, or service desk staff with `is_assignee=true` |
| `GET work-logs` | scoped | Paginated entries, with links to their tickets |
| `GET work-logs/summary` | scoped | Time, entry, distinct ticket, and contributor totals for all matching entries |
| `GET work-logs/contributors` | scoped | Paginated contributor totals, ordered by logged time |
| `GET/POST tickets/{key}/work-logs`, `GET/PATCH/DELETE …/work-logs/{id}` | visible; edit/delete by author or service desk staff | Track effort and audit changes (§3.7) |
| `GET/POST tickets/{key}/attachments`, `GET/DELETE …/attachments/{id}`, `GET attachments/{id}/download` | visible (restricted files: staff) | Upload (multipart only), read, remove, download (blocked until scanned clean, §3.5) |
| `GET tickets/{key}/activity` | visible | Audit trail (agent-only entries hidden from requesters) |
| `GET resources/{type}/{id}/tickets` | any (scoped) | Resource incident history |
| `GET {categories,priorities,statuses,teams,labels}/options` | any | Flat `{id, sku, name}` selectors; `labels/options` needs `q` or `include_ids` ([ADR 002](../../../../../docs/architecture/decisions/002-catalog-and-selector-api.md)); category/team `sku` = `code`, priority `sku` = `code` or `null`, label/status `sku` = `null` |
| `GET {categories,priorities,statuses,teams,labels}`, `GET …/{id}` | admin | Catalog read (paged; configuration view, other callers use the `/options` selectors above) |
| `POST {categories,…}`, `PATCH/DELETE …/{id}` | admin | Catalog configuration |
| `GET canned-responses[?ticket=KEY]` | agent | Usable templates (paged), with `rendered_body` filled for a ticket, else `null` |
| `GET/POST admin/{transitions,canned-responses}`, `GET/PATCH/DELETE …/{id}` | admin | Workflow and canned-response configuration |
| `GET/PATCH admin/settings` | admin | Singleton settings |

### Ticket list filters
`key, status, status_id, system_state, priority_id, category_id, requester_id, assignee_id, unassigned, team_id, no_team, ticket_type, source, impact, urgency, label, parent_key, watcher_id, resolution_code, external_reference, resource_type, resource_id, created_at_gte/_lt, updated_at_gte/_lt, resolution_due_at_gte/_lt` (`_gte` included, `_lt` excluded, QRY-5; enum filters accept only their listed values, else `400`); search over `key, subject, description, external_reference`; ordering by `priority, created_at, updated_at, last_activity_at, resolution_due_at, number, id`.

## 5. Background Tasks (Celery)
`process_notification_outbox`, `auto_close_resolved_tickets` (moves to the `is_final` status), `scan_pending_attachments`, `flag_sla_breaches`, `send_sla_warnings`, `purge_ticket_presence`. All six are scheduled in `CELERY_BEAT_SCHEDULE` (`config/settings/base.py`, entries `service-desk-*`).

## 6. Operational notes
- Migrations: one squashed `0001_initial` (2026-11-12, before production) creates the schema, the `pg_trgm` label search index, the ticket number sequence and the activity immutability triggers. Existing tickets get **no retroactive SLA**. `0005` adds the `pg_trgm` label search index (ADR 002).
- `0002_canned_response_title_unique_for_all_teams` makes the active canned-response title unique for responses without a team too (`nulls_distinct=False`, same constraint name, 5 s lock timeout). If active team-less responses already share a title it stops with a message and changes no data: rename or deactivate the extras, then migrate again. Reverse restores the old constraint.
- Not yet implemented (deliberate follow-ups): e-mail-to-ticket ingestion, automation rules.
