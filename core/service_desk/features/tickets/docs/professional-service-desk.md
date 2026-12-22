# Design: professional service desk (intake, working-hours SLA, repair workflow, templates, workspace, reports)

- Tier: T2 (migration, public API, background jobs, new cross-feature edge). Needs human approval before merge.
- Scope: `core/service_desk`, `config/settings/base.py` (beat schedule), frontend `beauty`.
- Behavior contract: [spec.md](spec.md) sections 3.9 to 3.15.

## Owner questions and the default taken
| Question | Default | Where to change it |
|---|---|---|
| Support hours, time zone, holidays | Off: clocks stay 24/7 until an administrator switches working hours on | `ServiceDeskSettings` (Django admin or `PATCH admin/settings`) |
| Does an unverified repair block resolving the ticket? | No, the screen warns (as decided for calibration) | `repair_verification_required` |
| Which requests need approval, and from whom | None; approvers are chosen per request template | `RequestTemplate` (Django admin) |

## Decisions
1. **Working hours** (`application/business_time.py`): deadlines, pauses and the at-risk percentage are all measured by
   one `WorkCalendar`. Switched off, it is a 24/7 calendar and the results equal the previous arithmetic. Each
   ticket stores whether its clocks count working hours, so switching the setting never distorts open tickets.
2. **At-risk percentage** is time used / time allowed of the *current* clock, so a reopened ticket starts at 0 %.
3. **Early warnings**: `TicketSlaAlert`, unique per (ticket, clock, stage, cycle). `warning` goes to the assignee (or
   team), `escalation` to the team lead. The breach message is unchanged.
4. **Priority follows impact/urgency** when an agent changes them, unless the priority was set by hand (stored on
   the ticket) or the same request sets `priority_id`.
5. **Repair workflow**: `TicketResourceOutage` drives the existing downtime and service records; it adds no second
   resource status (AGENTS.md rule 2). New edges: `service_desk -> labs.downtime.public.{schedule_downtime,end_downtime}`
   and `service_desk -> labs.maintenance.public.{record_service,list_service_records}`.
6. **Templates** snapshot their questions and checklist on the ticket, so later template edits never rewrite history.
   While approval is not granted the SLA is paused and work cannot start. A requester never approves their own request.
7. **Presence** is a small table, not a cache entry: an upsert on (ticket, user) needs no read-modify-write.

8. **Approved text is locked** for the requester. The alternative, a new approval round after each edit, needs a second
   approval cycle per ticket.
9. **Work notes** (checklist, repair notes) are for agents. What the requester needs to know goes in a public reply.

## Race guards and idempotency (write-safety)
| Write | Guard | Run twice |
|---|---|---|
| SLA alert | unique `sla_alert_once_per_cycle` | second insert is ignored, nothing is sent |
| Start outage | ticket row lock; unique `one_open_outage_per_resource`; labs `downtime_no_overlap` | `409` |
| Repair / verify / cancel | ticket row lock, then outage row lock | same target state is a no-op, otherwise `409` |
| Approve / reject | ticket row lock, then approval row lock | same decision is a no-op, otherwise `409` |
| Checklist tick | row lock, set to target | no-op |
| Presence | upsert on unique `ticket_presence_once_per_user` | refreshes |
| Saved view | unique `saved_view_name_per_user`; user row lock for the limit of 50 | `409` |
| Bulk update | ticket rows locked in primary-key order | set to target, no-op |

Outage and approval writes bump `Ticket.version`, so a transition that read the older state fails with a version
conflict instead of passing a stale check.

## Standards preflight
Operations: the 15 new ones in spec section 4, plus new optional fields on `POST tickets`, `GET tickets/{key}` and
`admin/settings`. Not breaking (resp VER-2): only operations, optional inputs and response fields are added.

| Rule | Mechanism (`docs/api/mechanisms.md`) | Status |
|---|---|---|
| SAF-3/4, BDY-2 to BDY-6 | project JSON parser, `AppAPIView.validate_request` | used |
| QRY-1 | `AppAPIView.validate_query`, on writes too (`_WorkflowAPIView`) | used |
| ERR-1/3 | domain errors through the central handler | used |
| HTTP-4 | `Location` on `POST saved-views`, declared in the schema | used |
| DOC-2 | `operation(...)` / `OperationContract` | used |
| SEC-1, SEC-15 | `permission_classes`; tickets load through the actor-scoped query (`404`) | used |
| BLK-1/2, ACB-3 to ACB-8 | `{mode, operations[{action, id, data}]}`; the contract gate now accepts the target `id` that ACB-4 requires | used |
| RW-5, RW-6, ACB-9 | `If-Match`, `Idempotency-Key` | missing, see below |

## Known gaps (shared mechanism missing, `docs/api/mechanisms.md`)
`Idempotency-Key` (RW-6, ACB-9) and `If-Match` (RW-5) are not implemented for the new writes, because the shared
mechanisms do not exist and local copies are forbidden. Every new write is guarded as listed above instead.

## First run after deployment
The outbox, breach, scan and auto-close tasks were never in the beat schedule. If no Periodic Task was created by hand,
their first runs send every pending `NotificationOutbox` row, flag old breaches, warn about tickets already past a
warning stage and close old resolved tickets.
Check the pending count first, and delete hand-made duplicates of the six `service-desk-*` entries.

## Migration and rollback
The schema is part of `service_desk.0001_initial` (owner request 2026-12-22, ADR 005 addendum). It applies only to a
blank database; an existing one must be dropped and recreated. There is no separate reverse step: roll back by deploying
the previous version on a recreated or restored database.
