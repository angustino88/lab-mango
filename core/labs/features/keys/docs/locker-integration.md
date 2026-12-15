# Connecting a physical key locker to Lab Mango

**Integration status — design only.** The locker API and the InnoSmart device capabilities have not been verified. Lab Mango currently supports [manual operations](spec.md). A reservation does not unlock a cabinet. A user opening the door does not prove that a key moved.

## What works today

The browser calls the authenticated Django endpoint `/api/labs/keys`. GET returns lockers, slots, key schedules and open loans, with names restricted by permission. POST records one command. Only a lab operator can record a physical handover. The browser polls the overview every 20 seconds.

An operator who has verified a collection against an active booking can submit this example in an authenticated session.

```http
POST /api/labs/keys
Content-Type: application/json

{"action":"checkout","slot":41,"booking":302,"request_id":"3a84aafb-150a-4efb-b571-08a9207336d2"}
```

On HTTP 204, GET the overview again. Suppose the slot with database ID 41 has printed number 5 and its key now has loan ID 807. After checking the physical return, send a separate command.

```json
{"action":"return","slot":41,"loan":807,"request_id":"55c8229f-a216-4d77-bc21-555b6ec20938"}
```

Use the database slot ID, never the printed position, array index, CSS row or vendor port. Retry an ambiguous network failure with the same request ID and identical body. On 403 verify permissions. On 409 or 422 refresh and review before trying another command. A stale return must never close a later loan.

**Do not point a vendor webhook at this endpoint.** Manual commands validate reservations and current custody. Hardware observations must be retained even when a rule was broken.

## 1. Obtain the vendor contract

Ask the supplier for the exact firmware and controller model, a test cabinet, sandbox credentials and event samples for collection, return, reboot, offline replay and a full slot snapshot. Verify the following before implementing an adapter.

| Question | Design impact |
|---|---|
| Is the interface local, on a gateway or cloud-hosted? | Choose a reachable backend or approved local relay. Keep credentials out of the browser. |
| Are signed webhooks available? Can the API replay an event stream from a cursor? | Prefer push with replay. Otherwise poll from a durable cursor subject to vendor limits. |
| Are device serial, slot port and key tag separate stable identifiers? | Confirm each binding on site. A presence-only sensor cannot identify a wrong key. |
| Does the event identify the actual user and action, or only an access session? | Require a verified person mapping before attributing custody. Keep biometric verification on the device. |
| What are the ID scope, ordering, clock offset, reboot behavior and retry rules? | Define the deduplication key and when to request a snapshot. |
| Can we read inventory without remote control? | Start with read-only permissions. Any future unlock feature needs separate authorization and design. |

## 2. Put an adapter behind the backend

```mermaid
flowchart LR
  Device[Locker controller] --> Adapter[Authenticated webhook or polling worker]
  Adapter --> Inbox[(Durable event inbox)]
  Inbox --> Worker[Mapping and reconciliation]
  Worker --> Custody[Key operations transaction]
  Worker --> Review[Coordinator review]
  Custody --> Dashboard[Existing overview API]
  Review --> Dashboard
```

Add vendor-specific transport under the keys feature. Keep business decisions in the application layer. Store device credentials in managed secrets and use a different credential for each installation. Use TLS and the supplier's documented authentication. For signed webhooks, verify the original bytes, timestamp and replay protection before accepting the event. Reject unknown devices and invalid signatures. Avoid logging secrets, card numbers, face templates or raw personnel data.

Proposed internal observation after translation, **not a vendor payload or an endpoint that exists today**.

```json
{
  "device_id": "DEMO-01",
  "event_id": "e-1008",
  "sequence": 1008,
  "type": "key_removed",
  "slot_port": "P05",
  "key_tag": "demo-tag-5",
  "person_ref": "demo-user-12",
  "occurred_at": "2026-06-15T02:15:00Z"
}
```

Map DEMO-01 to the locker, P05 to slot 41, the tag to the assigned physical key and the opaque person reference to a Lab Mango user. Check all four mappings independently. Store observed time and server receipt time in UTC. Do not fabricate missing fields.

## 3. Apply each observation safely

1. Persist the normalized observation before acknowledging a webhook or advancing the polling cursor. Enforce uniqueness on the vendor's documented event identity, for example device plus event ID if IDs survive restart. A duplicate with the same payload succeeds without a second movement. Quarantine a reused ID with different content.
2. Use a worker to process each device in order. Lock the relevant slot and active loan inside a transaction. If an event is older than the last applied observation, or a sequence gap appears, reconcile against history and a fresh snapshot before changing custody.
3. For removal, match the verified person and physical key to a reservation active at the event time. Link a matching loan once. For return, verify both tag and slot against the open loan. Record the source event and resulting movement together. Avoid calling the time-sensitive manual checkout endpoint for replayed events.
4. Add independent presence and discrepancy records before enabling automated writes. The current model infers absence from a loan. An unknown removal must make the key unavailable even if no holder or due time is known. Never infer a holder from the reservation alone.
5. Show last successful device observation, connectivity and unresolved exceptions separately from browser refresh time. Keep booking times unchanged when hardware goes offline.

| Observation | Expected handling |
|---|---|
| Door opened or RFID accepted | No change to slot presence |
| Matched removal | One open loan and one confirmed absent observation |
| Unexpected removal or mismatched borrower | Record absence, flag for review and preserve the original booking |
| Correct return | Close only the matched loan and record presence |
| Wrong tag or wrong slot | Flag both affected positions, preserve the home assignment and avoid closing an unrelated loan |
| Manual return followed by delayed device confirmation | Correlate with the original loan and preserve both audit sources |
| Snapshot-only change | Record observed presence, leave identity and exact movement time unknown |
| Controller offline | Mark observations stale, alert the coordinator and require manual verification |

## 4. Pilot and rollback

- Verify the physical labels on every slot with a coordinator. The browser's slots-per-row setting controls presentation only.
- Replay synthetic fixtures first. Test duplicate deliveries, concurrent manual edits, missed events, delayed returns, wrong slots, clock drift, bad signatures, restart and offline recovery.
- Start one locker in observation-only mode. Compare manual logs with the device feed without changing loans. Reconcile differences and review identity access and retention before enabling writes.
- Enable automation per locker only when the mapping is verified, duplicate events produce no extra loans and gaps are recoverable. Keep a single authoritative movement path and audit any operator correction.
- To roll back, disable automated writes, preserve the inbox and cursor, verify actual inventory and resume manual recording. Reconcile outstanding observations before restarting.

See the [architecture](architecture.md) and [frontend screenshots](https://github.com/angustino88/beauty/blob/feature/key-management-booking/docs/key-management.md).
