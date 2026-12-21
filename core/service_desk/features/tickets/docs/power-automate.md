# Service desk → Power Automate: event payload

For each ticket event below the backend POSTs one JSON body to the Power Automate flow at
`SERVICE_DESK_TEAMS_WORKFLOW_URL`. The body carries a finished Adaptive Card (**`card`**) that the flow simply
posts, and the data behind it, in case you want your own design for a case. The card layout is shared with the
booking notifications (`core/infrastructure/teams/cards.py`).

- Machine-readable contract: [`power-automate-payload.schema.json`](power-automate-payload.schema.json)
  (paste it into the flow's **Parse JSON** step).
- Code: `application/power_automate.py` (`flow_body`), sent through the notification outbox
  (`application/notifications.py`, `application/tasks.py`).
- Tests: `tests/application/test_power_automate_payload.py` validates every body against the schema.

## 1. Setup

1. In Power Automate create a flow with the trigger **When a HTTP request is received** (or the Teams
   template "Send webhook alerts to a channel"). Set *Who can trigger the flow* as your tenant policy allows.
2. Copy the trigger URL into `SERVICE_DESK_TEAMS_WORKFLOW_URL` (it contains a signature: treat it as a secret).
3. Put the URL's host in `SERVICE_DESK_TEAMS_ALLOWED_HOSTS`, e.g.
   `prod-12.westeurope.logic.azure.com` or `<env>.environment.api.powerplatform.com`. Startup fails if the URL
   is not HTTPS, has credentials, points at a private IP or its host is not listed. The error never prints the URL.
4. Empty `SERVICE_DESK_TEAMS_WORKFLOW_URL` = nothing is sent.

Delivery: `POST`, `Content-Type: application/json`, one request per event, sent by the Celery outbox
worker (usually within a minute). The flow must answer `2xx` (`200`/`202`). On `408`, `425`, `429` or `5xx` the
backend retries with backoff (up to 5 attempts); other `4xx` answers fail at once and are not retried.
A retry sends the **same** `event_id`: use it to drop duplicates.

## 2. Events

| `event_type` | Sent when | `actor` | `details` |
|---|---|---|---|
| `ticket.created_unassigned` | A new ticket ends up with **no assignee** (none given, no category delegate or team strategy picked one). Assigned new tickets are not sent. | requester (or whoever opened it) | `{}` |
| `ticket.assigned` | Assignee set or changed (not when cleared) | who assigned | `{}` |
| `ticket.routed` | Ticket moved to another team | who moved it | `{}` |
| `ticket.comment_added` | **Public** comment added. Internal notes are never sent. | comment author | `{}` |
| `ticket.status_changed` | Status changed (other than resolve/reopen) | who changed it | `{}` |
| `ticket.resolved` | Ticket moved to a resolved status | who resolved | `{"resolution_code": {"value", "label"}}` or `{}` |
| `ticket.reopened` | Ticket reopened | who reopened | `{}` |
| `ticket.sla_breached` | Response or resolution target missed (system job) | `null` | `{"sla_kind": "response" \| "resolution"}` |

Not sent: field edits (subject, priority…), internal notes, attachments, watchers. New event types may be
added later: route unknown `event_type` values to a **Default** branch that does nothing.

## 3. Fields

| Field | Type | Notes |
|---|---|---|
| `schema_version` | string | `"1.0"`. Changes only when a field is removed or changes meaning; new fields can appear without a bump. |
| `event_id` | string (UUID) | Unique per event; identical on retries. |
| `event_type` | string | See section 2. |
| `occurred_at` | string | ISO 8601 UTC, e.g. `2026-12-20T04:51:14.029160Z`. |
| `summary` | string | Ready-made one-line English sentence, e.g. "Ticket SUP-000001 is now assigned to agent1." Use it as a title or fallback text. |
| `actor` | object \| null | `{name, email}` of who caused the event; `null` for system jobs. |
| `ticket.key` | string | e.g. `SUP-000001`. |
| `ticket.subject` | string | Title typed by the requester. |
| `ticket.url` | string | Absolute link to the ticket (`SERVICE_DESK_BASE_URL` + `/service-desk/<key>`). |
| `ticket.type` | object | `{value, label}`: one of the ticket types (`incident`, `service_request`, `problem`, `change`, `question`, `bug`, `feature_request`, `feedback`); show `label`. |
| `ticket.status` | object | `{name, state}`. `name` is the configured status name; `state` is `open`, `active`, `waiting` or `done`. |
| `ticket.priority` | object | `{name, color}`; `color` is `#RRGGBB` or empty string. |
| `ticket.category` | string | Category name. |
| `ticket.team` | string \| null | Team name, `null` if none. |
| `ticket.requester` | object | `{name, email}`. |
| `ticket.assignee` | object \| null | `{name, email}`, `null` if unassigned. |
| `ticket.created_at` | string | ISO 8601 UTC. |
| `ticket.response_due_at`, `ticket.resolution_due_at` | string \| null | SLA targets, `null` when no SLA applies. |
| `details` | object | Event-specific, see section 2. Always present (may be `{}`). |
| `card` | object | Adaptive Card 1.5, ready to post: coloured title per event, `summary`, facts (ticket, type, priority, status, category, team, requester, assignee, resolution, due dates in `TIME_ZONE`) and an "Open ticket" button. |

Never sent: the ticket description, comment text, status-change reasons, resolution summary/root cause or
any other free text, so the flow cannot leak them to a channel.

## 4. Sample body (`ticket.created_unassigned`)

```json
{
  "actor": {
    "name": "requester1",
    "email": "requester1@example.com"
  },
  "ticket": {
    "key": "SUP-000001",
    "url": "https://mango.example.com/service-desk/SUP-000001",
    "team": null,
    "type": {
      "label": "Incident",
      "value": "incident"
    },
    "status": {
      "name": "Open",
      "state": "open"
    },
    "subject": "Fume hood alarm",
    "assignee": null,
    "category": "General Hardware",
    "priority": {
      "name": "Medium",
      "color": ""
    },
    "requester": {
      "name": "requester1",
      "email": "requester1@example.com"
    },
    "created_at": "2026-12-20T04:51:14.007933Z",
    "response_due_at": null,
    "resolution_due_at": null
  },
  "details": {},
  "summary": "New ticket SUP-000001 opened by requester1 has no assignee.",
  "event_id": "9b74a0d6-e6d8-424d-ade6-c9076afb735b",
  "event_type": "ticket.created_unassigned",
  "occurred_at": "2026-12-20T04:51:14.029160Z",
  "schema_version": "1.0",
  "card": { "type": "AdaptiveCard", "version": "1.5", "body": ["…title, summary, facts…"], "actions": ["…Open ticket…"] }
}
```

Other events have the same shape; only `event_type`, `summary`, `actor`, the `ticket` values and `details`
differ. For example `ticket.sla_breached` has `"actor": null` and `"details": {"sla_kind": "resolution"}`.

## 5. The flow

The simplest flow posts the card the backend built:

1. **When a HTTP request is received**, with the schema file as the request body schema.
2. **Post card in a chat or channel**: Post as *Flow bot*, Post in *Channel* (your lab management team and
   channel), Adaptive Card `@{string(triggerBody()?['card'])}`.
3. *(Optional)* Skip events whose `event_id` you have already handled (retries send the same id).

To route by event, add a **Switch** on `event_type` before step 2, for example:
- `ticket.created_unassigned` → lab management channel;
- `ticket.assigned` → *Chat with Flow bot*, recipient `ticket.assignee.email`;
- `ticket.sla_breached` → escalation channel;
- **Default** → the general channel, or nothing.

Every branch can post the same `card`; build your own from the data fields only where you want a different design.

Booking notifications and slot alerts go to their own flow with the same card layout; see
`core/labs/features/bench_bookings/docs/power-automate.md`.
