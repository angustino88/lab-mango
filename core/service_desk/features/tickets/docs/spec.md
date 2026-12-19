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
| Ownership | `requester`, `created_by`, `assignee`, `team` FK (defaults from `category.default_team`), `parent` FK (one level of sub-tickets) |
| Workflow | `status` FK, `version` (optimistic lock), `due_date`, `reopen_count` |
| Resolution | `resolution_code` (`fixed`, `workaround`, `cannot_reproduce`, `duplicate`, `wont_fix`, `user_error`, `vendor`), `resolution_summary`, `root_cause`, `resolved_by`, `resolved_at`, `closed_at` |
| SLA | `response_due_at`, `resolution_due_at`, `sla_paused_at`, `sla_paused_seconds`, `response_breached_at`, `resolution_breached_at`, `first_response_at` (`feature_request` and `feedback` tickets bypass SLA clocks) |
| CSAT | `csat_score` (1-5, DB check), `csat_comment`, `csat_submitted_at`; detail responses expose `can_submit_csat` |
| Timeline | `created_at`, `updated_at`, `last_activity_at` (bumped by every audit event except passive SLA events) |

Constraints: a ticket cannot be its own parent; sub-tickets are at most one level deep.

### 2.2 Configuration entities
- `TicketCategory` (`name`, `code` → options `sku`, `default_team`), `TicketPriority` (`rank`, `code`, `color_hex`, `response_target_minutes`, `resolution_target_minutes`, `is_default`).
- `TicketStatus` (`system_state` ∈ `open|active|waiting|done`, `color_hex`, `is_initial`, **`is_final`** = closed terminal status, **`pauses_sla`**). Validation: final ⇒ `done`; initial ⇒ `open`; `done` cannot pause SLA.
- `TicketStatusTransition` (`allowed_roles`, `requires_reason`, `requires_resolution`) - the only way status may change.
- `ServiceDeskTeam` (`code`, `lead`, `members`), `TicketLabel` (case-insensitively unique), `CannedResponse` (optional team scope; one active title per team and one for every agent (team empty); placeholders `{{requester_name}}`, `{{ticket_key}}`, `{{agent_name}}`).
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
Recipients: requester, assignee, **watchers** (never for internal notes), **team members** for new/routed tickets (all agents if no team). Outbox rows are leased (`SELECT … FOR UPDATE SKIP LOCKED` + 5-minute lease) so concurrent workers never double-send; e-mail bodies are HTML-escaped and deep links absolute (`SERVICE_DESK_BASE_URL`).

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

## 4. API
Base `/api/service-desk/`. All responses use the [standard envelope](../../../../../docs/api/response-standard.md). `{key}` is the ticket key. "any" means `HasAPIKey | IsAuthenticated`; "visible" applies §3.1. Generated contract: `openapi/service-desk-tickets.yml`.

| Method & Path | Access | Purpose |
|---|---|---|
| `GET/POST tickets` | any / any | List (scoped, filterable) / create; create takes an `Idempotency-Key` header (the body `idempotency_key` is deprecated) |
| `GET tickets/stats?days=30` | agent | Workload, SLA health, throughput, CSAT |
| `GET/PATCH tickets/{key}` | visible (requester may edit only while `open`) | Detail (with `ETag`) / partial update with `If-Match: <etag>`: a stale tag is 412, a missing one 428 while the deprecated body `version` is not sent; `labels`/`label_ids`, `team_id`, `parent_key` are agent-only; `null` clears `team_id`, `due_date`; empty `parent_key` clears parent |
| `POST tickets/{key}/actions/assign` | agent | Assign / reassign (`If-Match` optional; body `version` deprecated) |
| `POST tickets/{key}/actions/transition` | per `TicketStatusTransition.allowed_roles` | Change status; accepts `reason`, `resolution_code` as the transition requires |
| `POST tickets/{key}/resources`, `DELETE …/resources/{type}/{id}` | link: agent, or a requester who can view the resource; unlink: agent | Link / unlink lab resources (`DELETE tickets/{key}/resources` with a body is deprecated) |
| `POST tickets/{key}/watchers`, `DELETE …/watchers/{user_id}` | visible (self) / agent (others) | Follow / unfollow (`DELETE tickets/{key}/watchers?user_id=` is deprecated) |
| `GET/POST tickets/{key}/links`, `GET/DELETE …/links/{id}` | read: visible; write: agent | Ticket links |
| `POST tickets/{key}/csat` | requester | Rate 1-5 within `csat_window_days` of resolution |
| `GET/POST tickets/{key}/comments`, `GET/PATCH/DELETE …/comments/{id}` | visible (internal notes: staff); edit/delete by author within the edit window; create takes an `Idempotency-Key` header | Public replies and agent-only internal notes |
| `GET people/options` | agent | Search active people for watchers, or service desk staff with `is_assignee=true` |
| `GET work-logs` | scoped | Paginated entries, with links to their tickets |
| `GET work-logs/summary` | scoped | Time, entry, distinct ticket, and contributor totals for all matching entries |
| `GET work-logs/contributors` | scoped | Paginated contributor totals, ordered by logged time |
| `GET/POST tickets/{key}/work-logs`, `GET/PATCH/DELETE …/work-logs/{id}` | visible; edit/delete by author or service desk staff | Track effort and audit changes (§3.7) |
| `GET/POST tickets/{key}/attachments`, `GET/DELETE …/attachments/{id}`, `GET attachments/{id}/download` | visible (restricted files: staff) | Upload (multipart, `Idempotency-Key` header), read, remove, download (blocked until scanned clean, §3.5) |
| `GET tickets/{key}/activity` | visible | Audit trail (agent-only entries hidden from requesters) |
| `GET resources/{type}/{id}/tickets` | any (scoped) | Resource incident history |
| `GET {categories,priorities,statuses,teams,labels}/options` | any | Flat `{id, sku, name}` selectors; `labels/options` needs `q` or `include_ids` ([ADR 002](../../../../../docs/architecture/decisions/002-catalog-and-selector-api.md)); category/team `sku` = `code`, priority `sku` = `code` or `null`, label/status `sku` = `null` |
| `GET {categories,priorities,statuses,teams,labels}`, `GET …/{id}` | admin | Catalog read (paged) |
| `POST {categories,…}`, `PATCH/DELETE …/{id}` | admin | Catalog configuration |
| `GET canned-responses[?ticket=KEY]` | agent | Usable templates, optionally rendered for a ticket |
| `GET/POST admin/{transitions,canned-responses}`, `GET/PATCH/DELETE …/{id}` | admin | Workflow and canned-response configuration |
| `GET/PATCH admin/settings` | admin | Singleton settings |

### Ticket list filters
`key, status, status_id, system_state, priority_id, category_id, requester_id, assignee_id, unassigned, team_id, no_team, ticket_type, source, impact, urgency, label, parent_key, watcher_id, resolution_code, external_reference, resource_type, resource_id, created_after/before, updated_after/before, resolution_due_after/before` (date windows follow ADR 003: `_after` inclusive, `_before` exclusive, a date or an offset date-time; `_after` must be earlier than `_before`; enum filters accept only their listed values); search over `key, subject, description, external_reference`; ordering by `priority, created_at, updated_at, last_activity_at, resolution_due_at, number, id`.

## 5. Background Tasks (Celery)
`process_notification_outbox`, `auto_close_resolved_tickets` (moves to the `is_final` status), `scan_pending_attachments`, **`flag_sla_breaches`** (schedule every 1-5 minutes).

## 6. Operational notes
- Migrations: one squashed `0001_initial` (2026-11-12, before production) creates the schema, the `pg_trgm` label search index, the ticket number sequence and the activity immutability triggers. Existing tickets get **no retroactive SLA**. `0005` adds the `pg_trgm` label search index (ADR 002).
- Not yet implemented (deliberate follow-ups): business-hours calendars, automatic assignment (round-robin / load based), e-mail-to-ticket ingestion, automation rules.
