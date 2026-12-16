# Connecting a physical key locker to Lab Mango

**Status.** The vendor-independent integration layer is in place and tested with a built-in simulator. The
Cykeo CK-GYC20 adapter is a **placeholder**: Cykeo's API documentation has not been received, so it refuses
every report instead of guessing a payload. Manual operation ([spec](spec.md)) keeps working with or without a
device; a device never unlocks a cabinet from Lab Mango.

## How it fits together

```mermaid
flowchart LR
  Device[Locker controller] -->|signed push| Webhook[POST key-devices/id/actions/report]
  Device -.->|or pull| Poller[poll_devices task]
  Webhook --> Adapter[Vendor adapter: verify + translate]
  Poller --> Adapter
  Adapter --> Inbox[(KeyDeviceObservation inbox)]
  Inbox --> Worker[process_device_observations]
  Worker -->|mode apply| Custody[KeyLoan open/close + KeyEvent audit]
  Worker --> Review[Review queue: key-device-observations?status=needs_review]
```

| Piece | Where |
|---|---|
| Vendor contract (`LockerAdapter`, `DeviceEvent`, `PolledEvents`) | `contracts.py` |
| Adapters: `SimulatorAdapter` (reference format), `CykeoAdapter` (placeholder) | `application/adapters.py` |
| Store, process, resolve, webhook receipt | `application/devices.py` |
| Polling for pull-only vendors | `application/polling.py`, task `labs.keys.poll_devices` |
| Processing task | `labs.keys.process_device_observations` (queued after each stored webhook) |
| Device, mappings and inbox models | `core/labs/models/keys/device.py` |
| Set-up and test commands | `configure_key_locker_device`, `simulate_key_locker_event` |

Only `application/adapters.py` knows a vendor's wire format. Supporting Cykeo means filling in `CykeoAdapter`
(and, if it only offers pull, scheduling `labs.keys.poll_devices`); models, reconciliation, endpoints and the
review queue stay as they are.

## Set up a device

1. Create the locker and its keys as usual.
2. Describe the controller and its mappings in a JSON file and apply it (one transaction; slot mappings are
   replaced, tag and person mappings upserted; any unknown locker slot, key code or username fails the whole file):

   ```json
   {"locker": "Main hallway", "vendor": "simulator", "external_id": "DEMO-01", "mode": "observe",
    "slots": {"P01": 1, "P02": 2},
    "tags": {"E200341201": "LAB-101"},
    "persons": {"U-12": "jdoe"}}
   ```

   ```bash
   python manage.py configure_key_locker_device mapping.json
   ```

   Verify every slot label on site with a coordinator. A person mapping is the vendor's opaque enrolled-user
   ID; Lab Mango stores no card numbers, fingerprints or face templates.
3. Put the signing secret in the environment, one per device, keyed `<vendor>:<external_id>`:
   `KEY_DEVICE_WEBHOOK_SECRETS='{"simulator:DEMO-01": "<random 32+ bytes>"}'`. Secrets are never stored in the
   database or sent to the browser.
4. Point the controller at `POST /api/labs/key-devices/{device_id}/actions/report`.
5. Try it: `python manage.py simulate_key_locker_event --device 1 --type key_removed --slot P01 --person U-12`.

## Modes

| Mode | Reports | Custody |
|---|---|---|
| `disabled` | Refused (409 `key_device_disabled`) | Manual only |
| `observe` (default) | Stored and evaluated; outcome recorded as `would_<outcome>` | Unchanged |
| `apply` | Stored and applied | Loans opened and closed; review items raised |

Start every locker in `observe`, compare the outcomes with the manual log for a pilot period, then switch to
`apply`. To roll back, set `observe` or `disabled`: the inbox and cursor are kept.

## Reference (simulator) webhook

```http
POST /api/labs/key-devices/3/actions/report
X-Key-Timestamp: 1765800000
X-Key-Signature: sha256=<hex HMAC-SHA256(secret, "<timestamp>." + raw body)>
Content-Type: application/json

{"events": [{"event_id": "e-1008", "sequence": 1008, "type": "key_removed", "slot": "P05",
             "tag": "E200341201", "person": "U-12", "occurred_at": "2026-12-15T02:15:00Z"}]}
```

- The request carries no user session; signed-in users and API keys are refused. The timestamp must be within
  5 minutes of server time. Unknown device, missing secret, vendor without push or bad signature all return the
  same 403 `key_device_rejected`.
- An unreadable body returns 400 `key_device_payload_invalid`; 1 to 500 events per request.
- 200 returns `{"stored": n, "duplicates": n, "conflicts": [event ids]}`. A redelivered `event_id` is a
  duplicate; the same `event_id` with different content is a conflict and is not stored (the first wins).
- `type` is one of `key_removed`, `key_returned`, `door_opened`, `door_closed`, `access_denied`, `online`,
  `offline`; anything else is stored as `other`. Only removals and returns touch custody.

## Reconciliation rules

Reports are stored first and processed afterwards, per device, in device time order (`occurred_at`, then
`sequence`), one transaction each, under the key row lock the manual commands also take.

| Situation | Status / outcome | Effect in `apply` |
|---|---|---|
| Removal by a mapped person with a reservation active at that time (early pickup window included) | `applied` / `opened_from_booking` | Loan linked to the reservation, due at its end |
| Removal by the person who already holds it | `applied` / `already_recorded` | None |
| Removal by a mapped person without a reservation | `needs_review` / `no_reservation` | Loan to that person, due in 1 minute (shows overdue) |
| Removal by an unmapped or missing person | `needs_review` / `unknown_person` | Loan to "Unidentified (locker)", due in 1 minute |
| Removal while out to someone else | `needs_review` / `already_out` | None |
| Return with an open loan | `applied` / `closed_loan` | Loan closed at the device time |
| Return with no open loan | `ignored` / `already_returned` | None |
| Unmapped slot or tag, or tag of a key that lives in another slot | `needs_review` / `unknown_slot`, `unknown_tag`, `wrong_slot` | None |
| Sequence skips a number, or arrives after a later one | `needs_review` / `sequence_gap`, `out_of_order` | None |
| Door, access, online/offline reports | `ignored` / `no_custody_change` | None |

A removal is always recorded as custody (even when nobody can be identified), so the key is never promised to
someone else while it is physically gone. Device-made changes appear in the audit trail as
`Locker <name>` with `details.source = "device"`.

Operators work the review queue with `GET /api/labs/key-device-observations?status=needs_review`, correct
custody through the normal checkout and return commands, then close the item with
`POST /api/labs/key-device-observations/{id}/actions/resolve` and a note. `GET /api/labs/key-devices` shows each
controller's mode, last report (device and server time) and queue sizes.

## What to get from Cykeo (CK-GYC20)

| Question | Why |
|---|---|
| Push (HTTP callback, MQTT) or pull (REST event log with a cursor)? | Decides `supports_webhook` / `supports_polling` |
| How are callbacks authenticated (HMAC, token, mTLS)? Is there a timestamp? | `verify_webhook` |
| Is the event ID stable across reboots and unique per cabinet? Is there a sequence? | Deduplication and gap detection |
| Do events carry RFID tag, slot/port and enrolled user ID separately? | Mapping; wrong-slot detection |
| Event types and payload samples for take, return, wrong slot, door, offline replay | `parse_webhook` / `poll` |
| Can we read a full slot snapshot? Rate limits? Sandbox cabinet? | Reconciliation after gaps; pilot |
| Can user permissions be time-limited through the API (for future reservation sync)? | Later: push reservations to the cabinet |

Implement the answers in `CykeoAdapter`, add fixtures from real payload samples to the tests, set the device to
`observe`, and pilot.
