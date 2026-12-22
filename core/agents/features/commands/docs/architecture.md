# Agent commands architecture

> Status: Proposed (design pending final approval) | Verified against code on 2026-12-21 (commit 7081a7f2)

Behavior and wire contract: [spec.md](spec.md). Design and threat model:
`docs/proposals/agent-remote-restart.md`.

## 1. Purpose and scope
Lets an operator have a lab computer's agent carry out a typed, signed action (`restart`, `shutdown`, `logoff`, `lock`, `restart_agent`, `collect_logs`,
`list_processes`; spec "Actions"). Owns the
command record, its status machine, signing, dispatch to agents and reconciliation. Does not own agent
identity or enrollment (`core/agents` application), bookings (`core/labs` bench bookings) or live web-app
updates (not built).

## 2. Responsibilities and ownership
| Concept / rule | Owned here? | Notes |
|---|---|---|
| `AgentCommand` and its status | yes | `core/agents/models/agent_command.py`; separate from booking, activity and agent lifecycle status (AGENTS.md rule 2) |
| Command signing format and keys | yes | `signing.py`; agent mirror `agent/src/core/commands/envelope.py` |
| "Is a booking in progress on this computer" | no | `core.labs.features.bench_bookings.public.in_progress_booking_on_computer` |
| Agent authentication, `AgentPrincipal` | no | `core/agents/api/authentication.py` |
| `Idempotency-Key` handling | no | MECH-IDEMPOTENCY, `core/common/api/idempotency.py` |

Models owned: `AgentCommand`. Models used, owned elsewhere: `AgentIdentity`, `User`; bookings only through
the bench-bookings public query.

## 3. Public interface and contracts
- `public.py`: what `core/agents/api` needs (`commands_enabled`, `command_verify_keys`, `pending_command_count`).
- `contracts.py`: `QueueRestartInput`, `CommandReportInput`, limits.
- `exceptions.py`: the domain errors and their codes (spec "Rules").
- Routes: `api/urls.py`; schemas in `openapi/agents.yml`.

## 4. Dependencies
| Depends on | Through | Direction rule |
|---|---|---|
| `core.labs` bench bookings | `public.py` (`in_progress_booking_on_computer`, `InProgressBookingOnComputer`) | read only |
| `core.agents` models and authentication | direct (same app) | — |
| `core.common` | `atomic_command`, `operation`, views, MECH-IDEMPOTENCY | technical, no business imports back |
| Celery | `tasks.py` | signer on its own queue |

```mermaid
flowchart LR
  api[api views] --> app[application]
  api --> q[queries]
  tasks[tasks] --> app
  app --> models[AgentCommand / AgentIdentity]
  app --> bb[bench_bookings public.py]
  app --> sign[signing]
  q --> models
```

## 5. Workflows
```mermaid
sequenceDiagram
  participant O as Operator
  participant W as Web API
  participant S as Signer worker
  participant A as Agent
  O->>W: POST commands (Idempotency-Key)
  W->>W: lock agent, checks, insert queued (atomic)
  W-->>S: on commit: sign task
  S->>S: lock row, store envelope
  A->>W: heartbeat → pending_commands
  A->>W: claim → envelope (dispatched, lease 120 s)
  A->>A: verify against pinned key, checkpoint
  A->>W: report acked (must be accepted)
  A->>W: report reboot_pending
  A->>A: shutdown /r /t delay
  A->>W: after boot: report succeeded
```
Side effects outside the database (the signing task) run only after commit.

## 6. Lifecycle and state transitions
See spec "Status". Transitions are guarded in `application.py` by locking the row and checking the allowed
predecessors; reconciliation uses conditional bulk updates.

## 7. Invariants, concurrency, failure handling
- Database: `agent_command_one_open_per_agent`, `_status_valid`, `_action_valid`, `_override_needs_reason`,
  `_expiry_after_create`, `_completed_iff_terminal`, `_cancelled_by_only_cancelled`, `_dispatched_at_set`,
  `_acked_at_set`, `_dispatched_is_signed`, `_needs_reason` (shutdown, run_command), `_result_only_finished`, `_result_bounded`.
- Create: agent row locked; the unique index maps to `409`; the rate limit is soft. Replays via MECH-IDEMPOTENCY.
- Sign, claim, report, cancel: `select_for_update` on the command row; cancel and ack serialise, the loser
  gets `409`.
- Reconcile: conditional updates in batches of 500; timeouts selected by due time in SQL; safe to run twice.
- Lost signing message: re-enqueued by reconcile after 30 s; the task also retries.

## 8. Security and authorization
- Operators: `agent.manage` (`LabsAccessPolicy`, D1); object check `require_agent` before the idempotency lookup.
- Agents: signed requests; every query filters on the calling identity. `IsAgentService` refuses the desktop app's
  key.
- The private key exists only on signer workers (D3), enforced at start (`AGENT_COMMAND_IS_SIGNER`). The signer
  signs only rows whose `request_mac` proves the API wrote them, so database write access alone is not enough. Database access
  together with a login is: such a person can give themselves `agent.manage` (accepted risk, design T3). A
  compromised web process can still queue commands in an operator's name; it cannot sign.
- Agents pin keys only from the installer, enrollment or one TLS-verified fetch, never replaced by a fetch (D2).
- Envelope binds backend, agent, command ID, action, params and expiry; the agent refuses on clock offset over 60 s.

## 9. Observability and operations
- Log `agent_command.transition` per transition (command, agent, from → to, actor, result code; never the
  envelope), `agent_command.reconciled` with counts, `agent_command.signing_refused` (warning: a row the
  signer would not sign) and `agent_command.results_purged` with the count.
- Settings, rollout and rollback: spec "Configuration" and "Rollout".

## 10. Tests and enforcement
- `tests/test_restart_commands.py`: API, conflicts, idempotency, claim/report, cancel races, expiry, boot
  time, reconcile, query budgets; `tests/test_discovery.py`: info, enrollment, beat; `tests/test_signature_vector.py`.
- `tests/test_typed_actions.py`: per-action parameters, reason and booking rules, results and their bounds,
  shutdown confirmation by silence, timeouts of actions without a delay.
- `tests/test_run_command.py`; `tests/test_signing_checks.py` (rows written past the API are never signed);
  `tests/test_result_storage.py` (NUL, size, the list without results);
  `tests/test_result_retention.py`.
- `bench_bookings/tests/application/test_in_progress_booking_on_computer.py`.
- Gates: contract rules, runtime probes, `tests/architecture` (idempotency contracts, mechanisms).

## 11. Decisions, assumptions, open questions
- Owner decisions D1–D10 in the design note; no new migration (2026-12-21).
- Typed actions; shutdown always needs a reason (owner, 2026-12-21).
- D13 replaces "no free-form shell": `run_command` runs one cmd or PowerShell command line as SYSTEM, with
  `agent.manage`, a reason always, no booking check (owner, 2026-12-21).
- The signer checks every row again before signing; results are cleared after
  `AGENT_COMMAND_RESULT_RETENTION_DAYS`, 30 by default (owner, 2026-12-21).
- Open: final approval of the design; installer-shipped key; live updates (AC10); a late
  `succeeded` after `timed_out` is refused (kept strict).
