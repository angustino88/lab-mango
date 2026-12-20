# Shared Teams notifications → Power Automate

Monitoring, telemetry, license, license-check, procurement, equipment-loan and storage-quota notifications all
go to **one** Power Automate flow at `NOTIFICATIONS_TEAMS_WORKFLOW_URL`. Every body carries a finished Adaptive
Card (`card`), so the flow only decides **where** to post it.

These notifications also keep going to the bell (and email where they had it); Teams is added on top.
Bookings and service desk tickets keep their own flows (see the end of this page).

- Schema for the flow's trigger: [`power-automate-payload.schema.json`](power-automate-payload.schema.json)
- Queue: `core.websocket.public.queue_teams_message` (rows written in the feature's own transaction)
- Delivery: `features/teams_delivery/service.py`, Celery task `websocket.deliver_teams_messages` (beat entry
  `teams-notifications-delivery`, every `NOTIFICATIONS_TEAMS_DELIVER_INTERVAL_SECONDS`, default 30 s)
- Card layout: `core/infrastructure/teams/cards.py` (shared with bookings and the service desk)
- Outbox in Django admin: *Configuration and notifications → Teams messages* (read-only)

## 1. Settings

| Variable | Required | Notes |
|---|---|---|
| `NOTIFICATIONS_TEAMS_WORKFLOW_URL` | to turn it on | The flow's HTTP trigger URL. Secret. Empty = off, nothing is queued. |
| `NOTIFICATIONS_TEAMS_ALLOWED_HOSTS` | with the URL | Exact host(s) of the URL; startup fails otherwise. |
| `NOTIFICATIONS_TEAMS_EXPECTED_TENANT_ID` | with the URL | Microsoft Entra tenant UUID. Private chats go only to users with a verified identity in this tenant. |
| `NOTIFICATIONS_APP_URL` | optional | Lab Mango web address, e.g. `https://labmango.example.com`, for the card buttons. Empty = no button. |
| `NOTIFICATIONS_TEAMS_DELIVER_INTERVAL_SECONDS` | optional | 10–300, default 30. |

## 2. The flow

1. **When a HTTP request is received**, with the schema file as the request body schema.
2. **Condition**: `triggerBody()?['audience']` is equal to `user`
   - **Yes → Post card in a chat or channel**: Post as *Flow bot*, Post in *Chat with Flow bot*,
     Recipient `@{triggerBody()?['recipient']?['object_id']}`, Adaptive Card `@{string(triggerBody()?['card'])}`.
   - **No → Switch** on `triggerBody()?['channel']`:
     - `lab_operations` → **Post card in a chat or channel**, Post in *Channel*, your lab operations team and channel;
     - `lab_management` → the same, your lab management channel;
     - Default → do nothing.
     Adaptive Card: `@{string(triggerBody()?['card'])}`.
3. *(Optional)* Skip a `message_id` you have already handled: a retry sends the same id. Do not dedupe on
   `event_id`: one event sent to three people is three messages with the same `event_id`.

New event types need no flow change: they arrive with a `card` and an `audience` like the others.

## 3. Events

| `event_type` | Sent when | Goes to | Tone |
|---|---|---|---|
| `monitoring.device_disconnected` | An expected device is seen disconnected from its computer | Whoever set up the expected device | warning |
| `telemetry.critical` | A room, station, bench or equipment turns critical | `lab_operations` channel | danger |
| `telemetry.device_offline` | A gateway or sensor stops sending | `lab_operations` channel | danger |
| `license.expiring` | 30 and 7 days before a license expires | License owner, else its creator | warning |
| `license.expired` | On expiry | License owner, else its creator | danger |
| `license_check.attention` | An agent finds a license that needs a coordinator (not in inventory, carrier elsewhere...) | The check's owner | warning |
| `license_check.missing` | A license the check expects is not found on any computer | The check's owner | warning |
| `procurement.approval_requested` | Approval is requested | The chosen approvers | info |
| `procurement.approved` / `procurement.rejected` | The approval is decided | Owner, collaborators, requester, approvers | success / warning |
| `procurement.invited` / `procurement.role_changed` | Someone is shared on a requisition | That person | info |
| `procurement.goods_received` | Goods are received | Owner and collaborators | success |
| `procurement.cancelled` / `procurement.returned_to_draft` | Cancelled, or sent back to draft | Owner and collaborators | warning |
| `procurement.remaining_closed` / `procurement.amended` / `procurement.line_replaced` | Order changes after it was placed | Owner and collaborators | info / warning |
| `equipment_loan.overdue` | Daily while borrowed equipment is overdue (up to a week; the last one is "Final reminder") | The borrower, when they have an account | warning / danger |
| `storage_quota.exceeded` | Daily quota check finds the user over quota | The user, when their login matches an account | warning |
| `storage_quota.report` | Daily quota check finds anyone over quota | `lab_management` channel | warning |

The person who caused an event never gets it. Each event is queued once (idempotent keys), so reruns of the
daily jobs add nothing.

## 4. Body

| Field | Type | Notes |
|---|---|---|
| `schema_version` | string | `"1.0"`. Changes only when a field is removed or changes meaning. |
| `message_id` | string (UUID) | One per destination; the same on retries. Dedupe on this. |
| `event_id` | string (UUID) | The event; shared by every recipient of it. |
| `event_type` | string | Section 3. |
| `occurred_at` | string | When the event was queued, ISO 8601 UTC. |
| `audience` | string | `user` (private chat) or `channel`. |
| `recipient` | object \| null | `{tenant_id, object_id}` for `user`; `null` for `channel`. |
| `channel` | string \| null | `lab_operations` or `lab_management` for `channel`; `null` for `user`. |
| `time_zone` | string | Time zone of the times shown in the card. |
| `title`, `summary` | string | The card's heading and first line. |
| `tone` | string | `success`, `warning`, `danger`, `info`, `neutral`. |
| `link` | string \| null | The card's button target. |
| `data` | object | Facts behind the card, per event (below). |
| `card` | object | Adaptive Card 1.5, ready to post. |

`data` per event family (all values are plain JSON; times ISO 8601 UTC):

- `monitoring.*`: `device`, `computer`, `observed_at`
- `telemetry.critical`: `resource`, `resource_type`, `previous_level`, `level`;
  `telemetry.device_offline`: `device`, `role`, `previous`, `last_seen_at`
- `license.*`: `license`, `sku`, `expiry_date`, `days_left`, `threshold_days`
- `license_check.attention`: `product`, `serial`, `computer`, `status {value, label}`, `check`;
  `license_check.missing`: `license`, `sku`, `check`
- `procurement.*`: `requisition`, `status {value, label}`, `supplier`, `currency`, `total_amount`, `needed_by`, `actor`
- `equipment_loan.overdue`: `items [{sku, name, due_at}]`, `days_overdue`, `final_reminder`
- `storage_quota.*`: `quotas [{computer, account, account_name, used_gib, quota_gib, exceeded_gib}]`
  (`account` too for `storage_quota.exceeded`)

Never sent: reasons, notes, purposes or other free text people type (approval notes, cancellation reasons,
loan purposes), and internal numeric IDs.

## 5. Delivery

`POST`, `Content-Type: application/json`, 3 s connect / 5 s read timeout, no proxy, no redirects. Answer `2xx`.
`408`, `425`, `429`, `5xx` and network errors are retried (5 attempts, backoff from 30 s); other answers fail
at once. Messages not sent within a day expire (licenses: two days). A private chat to someone without a
verified Teams identity is skipped (outcome `teams_identity_unavailable`). Finished rows are deleted after 30 days.

## Other flows

- Bookings and slot alerts: `BOOKING_NOTIFICATIONS_TEAMS_WORKFLOW_URL`,
  `core/labs/features/bench_bookings/docs/power-automate.md`.
- Service desk tickets: `SERVICE_DESK_TEAMS_WORKFLOW_URL`,
  `core/service_desk/features/tickets/docs/power-automate.md`.

All three bodies carry `card`, so the same "post the card" step works in each flow.
