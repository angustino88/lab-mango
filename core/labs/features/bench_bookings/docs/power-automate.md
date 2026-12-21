# Bench bookings → Power Automate (Teams)

Every booking notification and slot alert sent to Teams is one JSON POST to
`BOOKING_NOTIFICATIONS_TEAMS_WORKFLOW_URL`. The body carries:

- **`card`**: a finished Adaptive Card (1.5). The flow only posts it; nothing to design per case.
- **The data** behind the card (`booking` or `slot`, `title`, `summary`, `tone`, ...), if you want your own
  design for one case.

Machine-readable contract: [`power-automate-payload.schema.json`](power-automate-payload.schema.json).
Code: `integrations/teams_flow.py` (envelope), `notification_transport.booking_flow_body`,
`slot_watch_transport.slot_flow_body`, card layout in `core/infrastructure/teams/cards.py`.

## 1. The flow (one flow for every case)

1. Trigger **When a HTTP request is received** (or "When a Teams webhook request is received"). Paste the schema
   file as the request body schema.
2. **Post card in a chat or channel**
   - Post as: *Flow bot*; Post in: *Chat with Flow bot*
   - Recipient: `@{triggerBody()?['recipient']?['object_id']}`
   - Adaptive Card: `@{string(triggerBody()?['card'])}`
3. *(Optional)* Before posting, skip the event when `event_id` was already handled (retries send the same id).

The private chat goes only to the verified recipient (`recipient.object_id`, a Microsoft Entra object id).
Never fall back to a shared channel.

To customise one case later, add a **Switch** on `event_type` before step 2: the default branch posts `card`,
and your custom branch builds its own card from the data fields.

## 2. Events

| `event_type` | Sent when | Card title (examples) | `tone` |
|---|---|---|---|
| `booking.created` | A booking is created | "Booking confirmed", "Booking request awaiting approval" | success / warning |
| `booking.updated` | Bench, times, status, approval or project changed | "Booking updated", "Booking cancelled", "Booking request not approved", "Booking completed", "Booking expired" | info / danger / neutral |
| `booking.started` | The booking's start time arrives | "Your booking on Bench 07 starts now" | info |
| `booking.inactive` | No activity on the booked equipment for over 60 minutes | "No activity on PC-LAB-07 for over an hour" | warning |
| `slot_watch.slot_ending_soon` | A booking in a watched time range is about to end | "Bench 07 frees up at 14:00" | info |
| `slot_watch.slot_freed` | A booking in a watched time range was cancelled or ended early | "Bench 07 is available now" | info |
| `slot_watch.booking_ending_soon` | A followed booking is about to end | "Bench 07 frees up at 14:00" | info |
| `slot_watch.booking_released` | A followed booking has ended | "Bench 07 is available now" | info |

The card already reflects the case (cancelled, rejected, awaiting approval...), so one flow covers all of them.
Unknown future `event_type` values still carry a `card`: post it.

## 3. Fields

Common to every event:

| Field | Type | Notes |
|---|---|---|
| `schema_version` | string | `"1.0"`. Changes only when a field is removed or changes meaning. |
| `event_id` | string (UUID) | Same on retries; use it to drop duplicates. |
| `event_type` | string | Section 2. |
| `occurred_at` | string | When the body was built, ISO 8601 UTC. |
| `recipient` | object | `{tenant_id, object_id}`: the person to chat with. |
| `title`, `summary` | string | The card's heading and first line. |
| `tone` | string | `success`, `warning`, `danger`, `info`, `neutral` (the heading colour). |
| `time_zone` | string | Time zone used for the times shown in the card, e.g. `Asia/Ho_Chi_Minh`. |
| `card` | object | Adaptive Card 1.5, ready to post. |
| `recipient_tenant_id`, `recipient_object_id`, `text` | string | Earlier text-only contract, kept for existing flows. |

`booking.*` events add `note` (reminder disclaimer for started/inactive, else empty), `details`
(`{"last_activity_at"}` for `booking.inactive`, else `{}`) and `booking`:

| Field | Type | Notes |
|---|---|---|
| `booking.code` | string | Booking code. |
| `booking.url` | string \| null | My bookings page; `null` when `BOOKING_SLOT_WATCH_APP_URL` is not set (the card then has no button). |
| `booking.status` | object | `{value, label}`: `reserved`, `in_progress`, `completed`, `cancelled`, `expired`. |
| `booking.approval_status` | object | `{value, label}`: `pending`, `approved`, `rejected`. |
| `booking.starts_at`, `booking.ends_at` | string | ISO 8601 UTC. In Power Automate: `convertTimeZone(..., 'UTC', 'SE Asia Standard Time')`. |
| `booking.bench`, `booking.equipment` | string \| null | Friendly names. |
| `booking.lab` | string \| null | Room of the bench's station, `null` if the bench is not placed. |
| `booking.project` | string \| null | Project name. |

`slot_watch.*` events add `slot`:

| Field | Type | Notes |
|---|---|---|
| `slot.bench` | string \| null | Bench name. |
| `slot.free_from`, `slot.free_until` | string, string \| null | Free window, ISO 8601 UTC; `free_until` `null` = open-ended. |
| `slot.watching` | string | `time_range` (a watched range) or `booking` (a followed booking). |
| `slot.watched_from`, `slot.watched_until` | string \| null | The watched range; `null` when following a booking. |
| `slot.book_url` | string \| null | Opens the booking form with bench and times filled in. |
| `slot.alerts_url` | string \| null | Where the user manages alerts. |

Never sent: internal numeric IDs, the booking reason or any other free text a user typed.

## 4. Sample (`booking.created`)

```json
{
  "schema_version": "1.0",
  "event_id": "3f1c2a9e-5b7d-4c1e-9a2b-6d8e0f4a1b2c",
  "event_type": "booking.created",
  "occurred_at": "2026-10-19T08:15:02.123456Z",
  "recipient": {
    "tenant_id": "11111111-1111-1111-1111-111111111111",
    "object_id": "22222222-2222-2222-2222-222222222222"
  },
  "title": "Booking confirmed",
  "summary": "Your booking for Bench 07 is confirmed.",
  "tone": "success",
  "time_zone": "Asia/Ho_Chi_Minh",
  "recipient_tenant_id": "11111111-1111-1111-1111-111111111111",
  "recipient_object_id": "22222222-2222-2222-2222-222222222222",
  "text": "**Booking confirmed**\nYour booking for Bench 07 is confirmed.\n\nBooking code: BK-2026-00042\nBench: Bench 07\nEquipment: PC-LAB-07\nWhen: Tue 20 Oct 2026, 17:30 – 20:00\nTime zone: Asia/Ho_Chi_Minh\nStatus: Reserved · Approved",
  "note": "",
  "booking": {
    "code": "BK-2026-00042",
    "url": "https://labmango.example.com/my-bookings",
    "status": {
      "value": "reserved",
      "label": "Reserved"
    },
    "approval_status": {
      "value": "approved",
      "label": "Approved"
    },
    "starts_at": "2026-10-20T10:30:00Z",
    "ends_at": "2026-10-20T13:00:00Z",
    "bench": "Bench 07",
    "equipment": "PC-LAB-07",
    "lab": "Clean Room 3",
    "project": "Apollo"
  },
  "details": {},
  "card": {
    "$schema": "http://adaptivecards.io/schemas/adaptive-card.json",
    "type": "AdaptiveCard",
    "version": "1.5",
    "msteams": {
      "width": "Full"
    },
    "body": [
      {
        "type": "TextBlock",
        "text": "Booking confirmed",
        "wrap": true,
        "weight": "Bolder",
        "size": "Large",
        "color": "Good"
      },
      {
        "type": "TextBlock",
        "text": "Your booking for Bench 07 is confirmed.",
        "wrap": true,
        "spacing": "Small"
      },
      {
        "type": "Container",
        "separator": true,
        "spacing": "Medium",
        "items": [
          {
            "type": "FactSet",
            "facts": [
              {
                "title": "Booking code",
                "value": "BK-2026-00042"
              },
              {
                "title": "Bench",
                "value": "Bench 07"
              },
              {
                "title": "Equipment",
                "value": "PC-LAB-07"
              },
              {
                "title": "Lab",
                "value": "Clean Room 3"
              },
              {
                "title": "Project",
                "value": "Apollo"
              },
              {
                "title": "When",
                "value": "Tue 20 Oct 2026, 17:30 – 20:00"
              },
              {
                "title": "Time zone",
                "value": "Asia/Ho_Chi_Minh"
              },
              {
                "title": "Status",
                "value": "Reserved · Approved"
              }
            ]
          }
        ]
      }
    ],
    "actions": [
      {
        "type": "Action.OpenUrl",
        "title": "View booking",
        "url": "https://labmango.example.com/my-bookings"
      }
    ]
  }
}
```

## 5. Delivery

`POST`, `Content-Type: application/json`, 3 s connect / 5 s read timeout, no proxy, no redirects. Answer `2xx`.
`408`, `425`, `429`, `5xx` and network errors are retried (5 attempts, backoff); other answers fail at once.
See [notifications.md](notifications.md) for the ledger, expiry and monitoring.
