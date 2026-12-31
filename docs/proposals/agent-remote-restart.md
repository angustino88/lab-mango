# Design: Remote restart of lab computers through the agent

- Tier: T2 · Status: Draft, owner decisions recorded 2026-12-21 (see "Owner decisions"); backend slice
  implemented in `core/agents/features/commands/` (see "Implementation status"); **pending final approval** ·
  Date: 2026-12-21
- Depends on: the shared HTTP idempotency mechanism (MECH-IDEMPOTENCY), delivered first in its own change (D4):
  `core/common/api/idempotency.py`. `AgentPrincipal` must declare `idempotency_credential` (`agent:<agent_uid>`)
  for the agent report endpoint to use it
- Repositories: `lab-mango` (backend), `agent` (endpoint), `beauty` (web app)
- Why T2: a new model and migration, new public operator and agent API contracts, a new permission, a
  background job, and a security-sensitive integration (the backend makes a privileged process act on a
  computer).

## Problem and acceptance criteria

Today a lab operator who wants to restart a lab computer has to walk to it or use an RDP session. The agent
already runs on every computer as a privileged service, but the backend has no way to ask it to do anything:
every agent route is agent → backend.

This change adds one **typed** action, `restart`, which a lab operator starts from the web app and the agent
carries out. Later actions (profile reset, snapshot rollback) reuse the same channel. They are out of scope here.

| ID | Acceptance criterion |
|---|---|
| AC1 | An operator with permission to restart a computer's agent can queue a restart. The response is `201` with `Location` and carries the command. Repeating the request with the same `Idempotency-Key` returns the same command and does not queue a second one. |
| AC2 | At most one open (not terminal) command exists per agent, and PostgreSQL enforces this. |
| AC3 | The backend refuses the restart (`409 conflict`, reason `booking_in_progress`) while the computer has an `in_progress` booking, unless the request sets `is_booking_override: true` and a `reason`. The refusal details carry the booking code, the booking holder's display name and the booking end time. The override and its reason are recorded. The agent does no booking or activity check of its own: a valid command is always carried out (D5). |
| AC4 | The backend refuses commands for agents that are not `active` (`409`, reason `agent_not_active`). |
| AC5 | The agent picks up a queued command within one heartbeat interval (60 s, jittered) of coming online. |
| AC6 | The agent does nothing unless all of these hold: the command signature verifies against a pinned backend command key; `agent_uid` and `backend_key` match its own identity; `expires_at` has not passed by server-corrected time; and it has not run this `command_id` before. Each refusal is reported with a reason. |
| AC7 | The restart reaches `succeeded` only when the agent reports a boot time later than the one it recorded before restarting. The same boot time after the window gives `failed`. No report within the SLA gives `timed_out`. |
| AC8 | A command that is still `queued` at `expires_at` becomes `expired` and is never handed to the agent. |
| AC9 | A queued command can be cancelled until the agent has acknowledged it, by anyone with `AGENT_MANAGE` on that agent. |
| AC11 | An operator who has queued 20 restarts in the last 10 minutes gets `429` for the next one. |
| AC10 | Every state change is visible live on the computer's page in the web app and is kept in the command record (actor, override reason, timestamps, result). |

## Current state (from repository evidence)

- **Agent identity and auth.** `core/agents/models/agent_identity.py` defines `AgentIdentity`, with states
  `pending / active / revoked / decommissioned`. Agent requests are signed with the device's Ed25519 key
  (`core/agents/api/authentication.py`; agent `src/core/agent_api/signing.py`). The signature covers a
  `labmango-agent-request-v1` domain string, `backend_key`, `agent_uid`, method, path, timestamp, nonce and the
  body hash.
- **No server → agent authenticity.** Nothing the backend returns is signed. `GET /agent/info` is `AllowAny`
  (`core/agents/api/views.py:1320`).
- **TLS.** Certificate checking is off by default on the agent, because the gateway has no certificate yet
  (agent `docs/agent-backend-integration.md` § TLS).
- **Heartbeat.** `POST /agent/heartbeat` every 60 s returns `{status, last_seen_at}`
  (`core/agents/api/serializers.py:166`). The agent loop and its intervals are in agent
  `src/core/runtime/runner.py:103`.
- **Agent privilege.** On Windows, `sc.exe create` is run without `obj=`, so the service runs as LocalSystem
  (agent `src/core/runtime/service.py:330`).
- **Permissions.** `LabsPermission.AGENT_MANAGE` ("read, register, grant, revoke and decommission agents") is
  held by the coordinator role and above (`core/users/permissions.py:64,118`). The operator agent routes use
  `AGENT_ACCESS` (`core/agents/api/views.py:140`).
- **Bookings.** `BookingStatus.IN_PROGRESS` is defined in `core/labs/models/booking/base.py:16`.
- **Idempotency.** `core/common/db/idempotency.py` `try_claim_operation` exists. The HTTP-layer mechanism
  (MECH-IDEMPOTENCY) is marked **missing** in `docs/api/mechanisms.md:44`, so this change must not add one
  more local copy of it. Decision D4: build the shared mechanism first.
- **Live updates.** Django Channels with Redis; one folder per feature under `core/websocket/features/`
  (e.g. `computing_activity/handler.py`).
- **Not built.** Service ↔ tray-app IPC (agent doc, "Not done yet"), so a custom countdown UI isn't possible yet.

## Proposed behavior and invariants

### Command state machine (new, separate from booking, activity and lifecycle status: AGENTS.md rule 2)

```
queued ──► dispatched ──► acked ──► reboot_pending ──► succeeded
  │  │          │           │  │           │
  │  │          │           │  └──► failed  └──► failed | timed_out
  │  │          │           └──► succeeded (agent came back before reporting reboot_pending)
  │  │          └──► queued  (no ack within dispatch lease; redelivered, same command_id)
  │  │          └──► rejected_by_agent (signature, identity or expiry check failed)
  │  └──► cancelled  (operator, before acked)
  └──► expired      (expires_at passed while queued or dispatched)
```

Terminal states: `succeeded, failed, timed_out, expired, cancelled, rejected_by_agent`.

Invariants:

- **I1.** One non-terminal command per agent, enforced by a partial unique index.
- **I2.** `status` and its timestamps agree, enforced by check constraints. For example, `acked_at` is set iff
  the status is `acked` or later; `completed_at` is set iff the status is terminal.
- **I3.** Status only moves forward along the arrows above. Each transition is a conditional
  `UPDATE … WHERE status IN (allowed predecessors)`; zero rows updated means a lost race, answered `409`.
- **I4.** The signed envelope is immutable once created. Redelivery sends the same bytes.
- **I5.** `expires_at` = `created_at` + TTL. The default TTL is 5 min, the maximum 30 min, and the server
  clamps it. A restart that waited too long is not run later.

### Dispatch

- The heartbeat response gains `pending_commands: <int>`. That is additive and doesn't break older agents.
- When it is greater than 0, the agent calls `POST /agent/commands/actions/claim` (signed; a POST because it
  changes state, request standard WRT-10). The backend moves `queued` →
  `dispatched`, sets `dispatched_at` and a lease of 120 s, and returns the signed envelopes.
- If the agent doesn't ack within the lease, a periodic task returns the command to `queued`, unless it has
  expired.

### Agent execution (restart)

1. Verify per AC6. On failure, report `rejected_by_agent` with a reason code and stop.
2. If the `command_id` is already in the local executed-ID journal, re-report its last known state and stop.
   The journal keeps IDs for at least 2 × the maximum TTL (60 min).
3. Read the boot time (`Win32_OperatingSystem.LastBootUpTime`). The first release is Windows only (D6).
   Linux and macOS agents don't advertise `commands_v1`.
4. Write a checkpoint `{command_id, action, pre_boot, initiated_at}` to
   `commands\command_checkpoint.json` in the service's own folder (atomic write plus fsync; the folder lies in
   the SYSTEM profile, where users cannot write). Append to the journal.
5. Report `acked` and **restart only after the backend accepts it** (`2xx`). A `409` means the command was
   cancelled or expired in the meantime: stop. No response: retry the report until the envelope's
   `expires_at`, then stop. Then report `reboot_pending` with `pre_boot`; failure to deliver that one does not
   stop the restart.
6. `shutdown.exe /r /t <delay_seconds> /c "<notify_message>" /d p:4:1`. `delay_seconds` is 30 by default,
   10–600 allowed (D7).
7. On startup, if a checkpoint exists: a boot time newer than `pre_boot` reports `succeeded`; the same boot
   time with the delay plus 5 min passed reports `failed` (`restart_did_not_happen`). Remove the checkpoint
   once the backend acknowledges.

The backend accepts `succeeded` from `dispatched`, `acked` or `reboot_pending`. That covers a restart that
happened before the earlier reports got through.

## Module ownership and allowed dependencies

- `core/agents` owns the `AgentCommand` model, the use cases, both APIs, signing and the Celery tasks.
- It reads the booking state through `core.labs` **`public.py`**: a new or existing query along the lines of
  "is there an in-progress booking for this computing equipment", owned by the bench-bookings feature. No
  model imports across features.
- The live update is a new `core/websocket/features/agent_commands/` handler. It is fed by
  `core.websocket.public` publish after commit.
- Signing lives in `core/agents/signing.py`. It reads the key from a setting or file path only. No business
  app imports it.

## API contract (all additive, none breaking)

### Operator (session auth, JSON envelopes per `docs/api/response-standard.md`)

| Method and path | Purpose | Success | Errors |
|---|---|---|---|
| `POST /api/agents/{id}/commands` | Queue a command. Body `{action: "restart", params: {delay_seconds?, notify_message?}, ttl_seconds?, is_booking_override?, reason?}`. Requires `Idempotency-Key`. | `201 {data: command}` with `Location` (replay returns the same, with `Idempotency-Replayed: true`) | `400` missing or malformed `Idempotency-Key`; `422` validation or key reused with another body; `403`; `404` agent not visible; `409` `agent_not_active` · `command_already_open` · `booking_in_progress`; `429` `rate_limited`; `503` `feature_unavailable` |
| `GET /api/agents/{id}/commands` | Command history for this agent, newest first, page-number paginated (shared pagination) | `200` | `403/404` |
| `GET /api/agents/{id}/commands/{command_id}` | One command | `200` | `403/404` |
| `POST /api/agents/{id}/commands/{command_id}/actions/cancel` | Cancel before ack | `200` | `409` `not_cancellable` |

The command representation is `{id, action, status, params, is_booking_override, reason, created_by,
created_at, expires_at, dispatched_at, acked_at, completed_at, result_code, result_detail}`. It never includes
the signature or the signing key ID.

### Agent (signed like every `/agent/...` route)

| Method and path | Purpose |
|---|---|
| `POST /agent/heartbeat` | Response adds `pending_commands: int` |
| `POST /agent/commands/actions/claim` | Returns `{data: [envelope]}` for this agent (at most 1, by the one-open-command index). Moves `queued` → `dispatched`. |
| `POST /agent/commands/{command_id}/actions/report` | Body `{status: acked\|reboot_pending\|succeeded\|failed\|rejected_by_agent, boot_time?, result_code?, detail? (≤ 1 KiB)}`. `Idempotency-Key` optional (a repeated status is already a no-op). A report that is not a legal transition: `409 invalid_transition`. A report for another agent's command: `404`. |
| `GET /agent/info` | Adds capability `commands_v1` and endpoints `commands_claim`, `command_report` (template with `{command_id}`) and `command_keys`. |
| `GET /agent/command-keys` | Returns `{data: [{key_id, public_key}]}`. The agent pins it only when TLS verification is on (D2). |
| `POST /agent/enrollments` | Response adds `command_verify_keys: [{key_id, public_key}]` (see Threat notes) |

### Envelope (signed bytes)

```json
{
  "v": 1,
  "command_id": "uuid",
  "backend_key": "<BACKEND_ID>",
  "agent_uid": "uuid",
  "action": "restart",
  "params": {"delay_seconds": 30, "notify_message": "…"},
  "issued_at": "2026-12-21T10:00:00Z",
  "expires_at": "2026-12-21T10:05:00Z",
  "key_id": "cmd-2026-01",
  "sig": "<base64url Ed25519>"
}
```

The signature covers the NUL-joined
`labmango-agent-command-v1, backend_key, agent_uid, command_id, action, sha256_hex(canonical_json(params)), issued_at, expires_at`.
This follows the request-signing scheme, and the domain string keeps a request signature from being replayed
as a command.

## Data model, constraints, concurrency

`core/agents/models/agent_command.py`, table `agents_agentcommand`:

| Field | Type | Notes |
|---|---|---|
| `id` | UUID PK | The `command_id` |
| `agent` | FK `AgentIdentity`, `PROTECT` | |
| `action` | `CharField` choices `restart` | |
| `params` | `JSONField` | Validated per action by the serializer and use case |
| `status` | `CharField` choices (state machine above) | Indexed with `agent` |
| `override_active_session` | bool | |
| `reason` | text ≤ 500 | Required when overriding |
| `envelope` | `JSONField` | Immutable signed envelope (I4) |
| `expires_at`, `dispatched_at`, `lease_expires_at`, `acked_at`, `reboot_pending_at`, `completed_at` | datetime, null | |
| `pre_boot_at`, `post_boot_at` | datetime, null | From agent reports |
| `result_code` | short `CharField` | e.g. `restart_did_not_happen`, `signature_invalid`, `expired_on_agent` |
| `result_detail` | text ≤ 1 KiB | Agent-provided, redacted, shown as text |
| `idempotency_key`, `request_hash` | | For operator replay |
| `created_by` + timestamps | `TimeStampedModel`, `UserStampedModel` | |

Constraints:

- `agent_command_one_open_per_agent`: unique `(agent)` where status is not terminal (I1).
- `agent_command_status_timestamps`: check constraint (I2).
- `agent_command_override_needs_reason`: check `NOT override_active_session OR reason <> ''`.
- `agent_command_idem_unique`: unique `(created_by, idempotency_key)`.
- `agent_command_expiry_after_create`: check `expires_at > created_at`.

| Write path | Race | Guard | Idempotency | Concurrency test |
|---|---|---|---|---|
| Operator create | Two operators, or a double click | `agent_command_one_open_per_agent` (IntegrityError → `409 command_already_open`); `try_claim_operation(agent scope)` before the booking read | `Idempotency-Key` + request hash → same command | Two threads create → one `202`, one `409` |
| Booking starts between check and insert | Check-in races the restart | No guard: the agent does not check bookings or activity (D5). Owner-accepted residual risk: a booking that checks in during the TTL can be restarted. | — | — |
| Agent claim (`POST /agent/commands/actions/claim`) | Two concurrent fetches (retry) | `UPDATE … SET status=dispatched WHERE status=queued AND id=…` | Already dispatched → same envelope returned while the lease is open | Parallel fetch → one transition |
| Agent report | Duplicate or out-of-order reports | Conditional `UPDATE` with the allowed predecessor set | Same `Idempotency-Key` → stored response; the same target state again → `200` no-op | Replayed `succeeded` → no-op |
| Cancel vs. ack | Operator cancels while the agent acks | Both are conditional `UPDATE`s; the loser gets `409` | Cancel of an already-cancelled command → `200` | Race test |
| Expiry and lease task | Task runs twice, or races an ack | Conditional `UPDATE … WHERE status IN (queued, dispatched) AND expires_at < now()` | Natural target state | Run the task twice → stable result |

## Read paths and query budget

| Endpoint | Query function | Loading | Budget | Page cap |
|---|---|---|---|---|
| `GET /api/agents/{id}/commands` | `agents.queries.list_agent_commands` | `select_related("created_by")` | 3 | 50 |
| `GET /api/agents/{id}/commands/{cid}` | `agents.queries.get_agent_command` | `select_related("created_by")` | 2 | — |
| `POST /agent/commands/actions/claim` | `application.dispatch_pending_commands` (locks the rows) | — | 1 + 1 update per queued command | 1 |
| Heartbeat `pending_commands` | Count on the partial-index predicate | — | +1 | — |

## Authorization and threat notes

- **Who may restart and cancel.** The existing `LabsPermission.AGENT_MANAGE` (coordinator and admin), through
  `AGENT_ACCESS`, object-scoped to the agents the actor can already see (D1). No new permission and no role
  change. Anyone who may restart an agent may cancel that agent's queued command (D10).
- **Booking holder disclosure.** The `409 booking_in_progress` details show the holder's display name, the
  booking code and the end time (D5). Coordinators already see bookings through
  `BENCH_BOOKING_MANAGE_ANY`, so this is not new exposure for them. **not verified** for admin-only setups.
- **Agent scope.** An agent sees and reports only its own commands. Another agent's `command_id` gives `404`.
- **T1: on-path attacker (TLS currently off).** Without server signatures, anyone who can intercept lab
  network traffic could make a LocalSystem service restart computers, and later wipe them. Mitigations:
  signed envelopes (AC6), keys pinned at enrollment, and **turning TLS verification on before rollout**
  (rollout gate G1).
- **T2: key distribution.** Command keys are sent in the enrollment response. A one-time grant protects
  enrollment, and that response is the only one the agent can tie to its new identity. Already enrolled agents
  have no trusted way to get the key. `/agent/info` is unauthenticated and must **not** be used to pin it.
  Decision D2: the public key ships inside the signed installer for new installs. Existing agents fetch it once
  through a new signed request `GET /agent/command-keys`, and only while TLS verification is on (otherwise the
  agent refuses to pin it).
- **T3: backend compromise.** If the web process holds the signing key, signing protects against an attacker
  on the network or in the proxy, but not against a compromised backend. Proposed: only a dedicated Celery
  queue/worker (`agent-command-signer`) has the private key and signs commands the API has accepted. The web
  process stores `status=queued` with a null `envelope` until the worker has signed it, so the agent fetch
  skips unsigned rows. This is not a substitute for a KMS; the owner chose it for now (D3).
  Implemented: the signer does not trust the row. The API stores a MAC under `SECRET_KEY` with it
  (`request_mac`); the signer checks the MAC, the dates, and everything the API checked (action, parameters,
  reason, agent active, author active with `agent.manage`), and cancels a row that fails
  (`refused_at_signing`). This stops rows written or changed by an SQL injection or a database account,
  also by someone who can create users there. **Accepted risk:** someone who can write to the database *and* sign in
  can give their own account `agent.manage` there and then use the web app normally; protect database accounts like
  operator accounts. A process that is not the signer refuses to
  start with the private key configured. **Not stopped:** an attacker who runs code in the web process or
  reads `SECRET_KEY` can queue valid commands. Only an approval outside the backend (KMS/HSM with a second
  person) would change that.
- **T4: blast radius.** A per-actor rate limit of 20 restarts in 10 minutes (D9). No bulk endpoint in this
  change (D8). Later, for software only: one request may name up to 50 computers
  (`core/agents/features/software_jobs/docs/spec.md`); restarts stay one computer at a time.
- **T5: stale replay.** Expiry is checked on both sides. The agent uses server-corrected time (the offset from
  the `Date` header / `server_time`, which `doctor` already measures). If the offset is unknown, or larger than
  60 s, the agent refuses with `clock_untrusted`.
- **T6: agent-supplied text.** `result_detail` is length-limited, stored as plain text and HTML-escaped by the
  frontend. It is never interpreted.
- **Not in scope:** arbitrary shell, PTY sessions, factory wipe. None of these may be added as `action`
  values without a separate design and approval.

## Async/integration behavior

- **Celery beat `agents.expire_commands` (every 60 s).** Expires `queued` and `dispatched` commands past
  `expires_at`; returns `dispatched` commands whose lease ran out to `queued`; marks `reboot_pending` commands
  older than delay + 15 min as `timed_out`; marks `acked` commands older than 10 min as `failed`
  (`no_progress`). Each is a conditional bulk `UPDATE`, safe to run twice.
- **Signing worker** (T3) on its own queue. It is retried, and an unsigned command simply expires.
- **Live updates.** `transaction.on_commit` → publish `agent_command.updated` to the group for the agent's
  equipment.

## Migration, rollout, rollback

- **Migration.** Owner decision (2026-12-21): no new migration. The `AgentCommand` table and its constraints
  are added to `agents/0001_initial.py`, with no data migration. A database that has already applied
  `agents.0001_initial` does not get the table: reset it (`migrate agents zero`, then `migrate agents`, which
  drops the agent identities and grants) or create the table by hand before turning the feature on.
- **Settings.** `AGENT_COMMAND_SIGNING_KEY_PATH` and `AGENT_COMMAND_KEY_ID`. Both are absent by default, and
  then the feature is off: `/agent/info` doesn't advertise `commands_v1`, and the create endpoint returns
  `503 feature_unavailable`.
- **Order:**
  - G0: shared MECH-IDEMPOTENCY merged (D4).
  - G1: TLS verification on for the lab network.
  - G2: backend deployed with the feature off.
  - G3: agent release with `commands_v1` support. It ignores `pending_commands` until it holds a pinned key.
  - G4: keys provisioned and the feature turned on for one lab.
  - G5: wider rollout.
- **Rollback.** Unset the signing key. Queued commands then expire and nothing new is dispatched. The agent is
  unaffected.

## Implementation status (backend, 2026-12-21)

Implemented in `core/agents/features/commands/` with the table in `agents/0001_initial` (no new migration, owner decision). The
built behavior is documented in the feature folder: `core/agents/features/commands/docs/spec.md` and `docs/architecture.md`. Differences from the
text above, decided during implementation:

- Create returns `201` with `Location` (HTTP-4), not `202`: the command row exists when the response is sent.
- The agent fetch is `POST /agent/commands/actions/claim` (WRT-10: a GET never changes state).
- The agent restarts only after its `acked` report is accepted, so a cancel that wins the race stops the
  restart (Agent execution, step 5). This replaces "failure to get a response does not stop the restart".
- The report endpoint takes `Idempotency-Key` as optional.
- Review follow-ups: an unacknowledged command past `expires_at` refuses `acked`, `reboot_pending` and
  `succeeded` (`409`; the agent may still report `rejected_by_agent`); `succeeded` needs a boot time after the
  reported `pre_boot`; `cancelled_by` records who cancelled (only on cancelled commands, a check constraint);
  each transition logs one `agent_command.transition` line (command, agent, from → to, actor, result code;
  never the envelope); reconciliation re-enqueues a command still unsigned after 30 s and selects timeouts by
  their due time in SQL.
- The API names the override flag `is_booking_override` (NAM-2: boolean keys start with `is_`); the column
  stays `override_active_session`.
- Reconciliation (`agents.commands.reconcile`, every 60 s) times out `acked` and `reboot_pending` commands
  after their start + delay + 15 min as `timed_out` (`result_code` `no_report`); there is no separate
  10-minute `acked` → `failed` rule.
- Settings: `AGENT_COMMAND_VERIFY_KEYS` (`key_id=base64url_spki;…`), `AGENT_COMMAND_KEY_ID`,
  `AGENT_COMMAND_SIGNING_KEY_PATH` (signing worker only) and `AGENT_COMMAND_SIGNER_QUEUE` (default
  `agent_command_signer`). The feature is on only when the active key ID is among the verify keys.
- Signature format: golden vector `core/agents/features/commands/tests/command_signature_vector.json`; the
  agent repository must check the same file.
- Agent side: built in `angustino88/agent` `src/core/commands/` (Windows service only). It checks the same
  golden vector (`tests/commands/command_signature_vector.json`, a copy). Its keys are pinned only from the
  installer, the enrollment response or one `GET /agent/command-keys`, network sources only with TLS
  verification on. The installer does not ship a key yet: until it does, existing agents need TLS on to pin.
- Web app: built in `angustino88/beauty` (`src/features/lab-equipment/agents/AgentCommands.tsx`,
  `CommandDialog.tsx`), in the computer's agent dialog, for `agent.manage` only: a Remote actions panel with
  every action, a step tracker for the running command, and viewers for `collect_logs`, `list_processes` and
  `run_command` results.
- Not yet built: live updates (AC10; the web app polls the command list every 3 s while one runs). A
  threaded concurrent-create test is not written; the database constraint is tested directly.
- The backend tests in "Test plan" live in `core/agents/features/commands/tests/` under descriptive names.

## Observability

- Structured log lines per transition (command_id, agent_uid, from → to, actor, result_code). No envelope
  signature in the logs.
- Metrics: commands by final state, time to `succeeded`, rejections by agent with reason, expired before dispatch.
- On the agent: the `doctor` output shows the pinned key IDs, clock offset, and the last command and its state.

## Test plan (criterion → test)

| AC | Backend test (`core/agents/tests/…`) | Agent test (`agent/tests/…`) |
|---|---|---|
| AC1 | `api/test_agent_commands.py::test_create_restart_202`, `::test_idempotent_replay`, `::test_same_key_different_body_422` | — |
| AC2 | `test_agent_command_constraints.py::test_one_open_per_agent` (DB-level), plus the concurrent-create test | — |
| AC3 | `::test_refused_during_in_progress_booking` (asserts code, holder name and end time in the details), `::test_override_requires_reason` (constraint + API) | `test_commands.py::test_restarts_regardless_of_local_activity` |
| AC4 | `::test_revoked_agent_409` | — |
| AC5 | `::test_heartbeat_reports_pending_count`, `::test_fetch_dispatches_once` | `::test_runner_fetches_when_pending` |
| AC6 | — | `::test_bad_signature`, `::test_wrong_agent_uid`, `::test_expired`, `::test_replayed_command_id`, `::test_unknown_key_id`, `::test_clock_untrusted` |
| AC7 | `::test_succeeded_from_dispatched_accepted`, `::test_illegal_transition_409` | `::test_checkpoint_newer_boot_succeeds`, `::test_same_boot_fails`, `::test_report_lost_then_resent` |
| AC8 | `test_tasks.py::test_expire_queued`, `::test_task_idempotent`, `::test_lease_requeue` | — |
| AC9 | `::test_cancel_before_ack`, `::test_cancel_after_ack_409`, cancel vs. ack race | — |
| AC10 | `test_agent_command_ws.py::test_publish_on_commit` | — |
| AC11 | `::test_rate_limit_21st_restart_429` | — |
| Authz | `::test_requires_restart_permission`, `::test_object_scope_404`, `::test_agent_cannot_report_other_agents_command_404` | — |
| Signing | `test_signing.py::test_golden_vector` (shared vector file in both repos) | `test_command_signature.py::test_golden_vector` |

Gates: the commands in `docs/ai-team/quality-gates.md` for the touched paths, plus OpenAPI regenerated
(`openapi/`) in the same change.

## Alternatives considered

| Option | Why not now |
|---|---|
| WebSocket or NATS persistent channel (research doc's default) | New infrastructure and dependency (rule 7). A 60 s heartbeat is fast enough for a restart. A Channels WebSocket "wake up" hint can be added later without changing the command model. |
| mTLS instead of request signing | The existing Ed25519 request signing already proves device identity. mTLS would need a CA and certificate lifecycle, and doesn't by itself make server → agent payloads authentic. |
| No server signature, rely on TLS | TLS is off today. Even with it on, signatures keep proxies and Redis out of the trust chain at little cost. |
| Generic "run script" command | A remote root shell on every lab computer. Out of scope, and it would need its own Tier-0 design. |
| New `AGENT_COMMAND_RESTART` permission | Would separate restart from registration rights. The owner chose to reuse `AGENT_MANAGE` (D1). |
| Agent-side refusal when the computer is `active` | Would close the check-in race. The owner chose: the agent always obeys a valid command (D5). |

## Owner decisions (2026-12-21)

| ID | Question | Decision |
|---|---|---|
| D1 | Who may restart | Reuse `AGENT_MANAGE` (coordinator, admin). No new permission. |
| D2 | Command key for existing agents | Ship it in the signed installer. Existing agents fetch it once through `GET /agent/command-keys`, only with TLS verification on. |
| D3 | Where the signing key lives | A dedicated Celery signing worker. The web process never holds it. |
| D4 | Idempotency | Build the shared MECH-IDEMPOTENCY first, in a separate change, then use it here. |
| D5 | In-progress booking | The server refuses unless override + reason, and shows the booking code, holder name and end time. The agent does no local booking or activity check and always carries out a valid command. |
| D6 | Platforms | Windows only in the first release. |
| D7 | Defaults | 30 s warning delay, 5 min TTL. |
| D8 | Bulk restart | Not in the first release. One computer at a time. |
| D9 | Rate limit | 20 restarts per operator per 10 minutes. |
| D10 | Cancel | Anyone with `AGENT_MANAGE` on the agent. |
| D11 | More actions (2026-12-21) | Typed actions only, no free-form cmd/PowerShell: `shutdown`, `logoff`, `lock`, `restart_agent`, `collect_logs`, `list_processes`. "Reset" means power off, not a wipe. |
| D12 | Shutdown guard | Stricter than restart: always needs a reason, besides the booking refusal and override. |
| D13 | Command line (2026-12-21, replaces D11's "no free-form cmd/PowerShell") | Add `run_command`: one cmd or PowerShell command line, run once as the agent service (SYSTEM), output returned. Allowed with `agent.manage` (no separate permission), a reason always, no booking check, no per-computer opt-in. Not an interactive terminal. |

### Typed actions (D11, D12)

Same table, same signing, same state machine and race guards; the action name and its parameters are signed.
Rules per action live in `ACTION_RULES` (feature spec "Actions"). Points that differ from restart:
- `shutdown` cannot report from a powered-off computer. The backend confirms it by silence: no heartbeat 3 min
  after the warning ran out (30 s tolerance for one last heartbeat). An agent still running after the warning
  reports `failed` itself; otherwise the 15 min timeout applies.
- `collect_logs` and `list_processes` return data in `result` (≤ 262 144 characters, only on `succeeded`). A
  process list names signed-in users, and a log may hold host names: readable only with `AGENT_MANAGE`. The
  agent sends no command lines (they can carry secrets) and only its own log, which it already redacts.
- `restart_agent` and the read actions do not affect the signed-in user, so they skip the booking check.
- The rate limit counts all actions together. An older agent rejects an action it does not know
  (`unsupported_action`).
- `result` is cleared after `AGENT_COMMAND_RESULT_RETENTION_DAYS` (default 30) by a daily task; the command row
  and its audit fields are kept. Database backups keep older results for as long as the backups are kept.

### Command line (D13)

`run_command` carries `shell` (`cmd` | `powershell`), `command_line` (≤ 8000 characters, kept exactly) and
`timeout_seconds` (5–600). It is signed like every action, so only the backend's signer can make an agent run
one, and the agent refuses it if the signature, identity or expiry checks fail. The agent runs it on a
background thread (heartbeats go on), with no input and no window; at the timeout it kills the process and all
it started. It reports `succeeded` with the exit code and output (any exit code), or `failed`
(`command_timed_out`) with the output so far. An agent that stops while a command line runs reports
`interrupted` and never starts it again.

What this changes in the threat model, accepted by the owner:
- Anyone with `agent.manage`, or anyone who takes over such an account, can run any program as SYSTEM on every
  active lab computer, one at a time per computer, 20 commands per 10 minutes per operator. Mitigation: reason
  always kept with the command text, the actor and the output; structured transition logs. Not mitigated:
  no second approver, no separate permission, no per-computer opt-in (all were offered and declined).
- Output is stored as returned and can contain secrets the command printed (cleared after the result
  retention period, 30 days by default). The command text is stored and
  signed, so a password typed into a command line is kept in the database. Operators must not type secrets.
- A command line runs even during a booking and can disturb the user.

No open questions remain. Before merge this still needs the T2 process: security and QA review, an independent
review, and owner approval of the implementation.

Inputs: the uploaded research "Remote PC Control Architecture Research" (generic RMM survey). Claims from it
that aren't checked against this repository or vendor documentation are not relied on here.
