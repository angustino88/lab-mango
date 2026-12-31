# Agent commands (remote restart and other typed actions)

**Status:** implemented: backend (this feature) and agent (`agent/src/core/commands/`); web app (`beauty`, `src/features/lab-equipment/agents/AgentCommands.tsx`, `CommandDialog.tsx`) in the agent dialog: a Remote actions panel (Power, Session, Diagnostics), the running command as a step tracker with Cancel, booking refusal with override and reason, a required reason for shutdown and the command prompt, recent commands as a table, viewers for the log tail, the process list and command output; polled every 3 s while a command runs.
Design, owner decisions D1–D10 and the threat model: `docs/proposals/agent-remote-restart.md` (pending final
approval). **Owner of the wire contract with the agent:** this feature; schemas in `openapi/agents.yml`.

A lab operator queues a **typed action** for one lab computer in the web app. A separate signing worker signs
the command; the computer's agent claims it, checks the signature against a key it pinned, acknowledges it,
carries the action out and reports the result. Every action is code built into the agent, except
`run_command`: one cmd or PowerShell command line, run once as the agent service account (SYSTEM) with a
timeout, whose output comes back (owner decision D13, 2026-12-21; it replaces D11 "no free-form shell").
Interactive terminals (PTY) and wipes ("Reset this PC") are out of scope and need their own design.

## Actions (`application.ACTION_RULES`)

| Action | On the computer (Windows) | Params | Booking refusal (D5) | Reason | Confirmed by |
|---|---|---|---|---|---|
| `restart` | `shutdown /r` after a warning | `delay_seconds`, `notify_message` | yes, unless overridden | with an override | `succeeded` with a boot time after `pre_boot_at` |
| `shutdown` | `shutdown /s` after a warning | `delay_seconds`, `notify_message` | yes, unless overridden | **always** (`agent_command_needs_reason`) | silence: reconcile marks it `succeeded` (`went_offline`) once no heartbeat arrived 3 min after the warning ran out |
| `logoff` | warning, then the console session is logged off | `delay_seconds`, `notify_message` | yes, unless overridden | with an override | agent `succeeded` once the console session has no user |
| `lock` | console session disconnected (lock screen); programs keep running | — | yes, unless overridden | with an override | agent `succeeded` once the session is disconnected |
| `restart_agent` | the agent service exits and Windows restarts it (service recovery) | — | no | — | agent `succeeded` from its new process |
| `collect_logs` | last `lines` of the agent's own, already redacted log | `lines` 1–5000 (default 500) | no | — | `succeeded` with `result: {lines, is_truncated}` |
| `list_processes` | running processes: PID, name, user, CPU %, memory MB, start time; no command lines | — | no | — | `succeeded` with `result: {processes, is_truncated}` |
| `run_command` | `command_line` run once **as SYSTEM** by `cmd.exe` or Windows PowerShell, no input; the process tree is killed after `timeout_seconds` | `shell` `cmd`\|`powershell` (default `cmd`), `command_line` 1–8000 characters (kept exactly, no NUL), `timeout_seconds` 5–600 (default 60) | no | **always** (`agent_command_needs_reason`) | `succeeded` (any exit code) or `failed` (`command_timed_out`) with `result: {exit_code, stdout, stderr, duration_ms, is_truncated, is_timed_out}` |
| `install_software` | downloads the signed files from Artifactory, checks each SHA-512, runs Chocolatey with only those files | operator: `package_name`, `version`; the server adds `files` `[{name, version, sha512}]` (signed, not shown to operators) | yes, unless overridden | with an override | agent `succeeded` once the package is installed in that version (`result_code` `installed`, or `reboot_required` when Windows needs a restart to finish), with `result: {exit_code, output, duration_ms, is_reboot_required, is_truncated, is_timed_out}`; `failed` may carry it too |
| `remove_software` | `choco uninstall` of one package; its dependencies stay | `package_name` | yes, unless overridden | with an override | as `install_software`, once the package is gone |

A parameter an action does not take is refused (422). `is_booking_override` on an action that does not affect
the user is refused (422). An agent that does not know an action reports `rejected_by_agent`
(`unsupported_action`).

## Model (`core/agents/models/agent_command.py`)

| Field | Meaning |
|---|---|
| `id` | UUID; also the envelope's `command_id` |
| `agent` | `AgentIdentity` (PROTECT) |
| `action`, `params` | One of the actions above; its parameters with defaults filled in (these are signed) |
| `status` | Command status (below). Separate from booking, activity and agent lifecycle status |
| `override_active_session`, `reason` | Run a user-facing action during an in-progress booking; the reason is then required. API name `is_booking_override`. `shutdown` and `run_command` need a reason always |
| `envelope` | The signed envelope, set once by the signing worker; immutable afterwards |
| `request_mac` | HMAC under `SECRET_KEY` over what the operator asked for (ID, agent, action, params, override, reason, author, expiry), written with the row and checked before signing; never exposed |
| `created_by`, `cancelled_by` | Operator who queued it; operator who cancelled it (only on `cancelled`) |
| `created_at`, `expires_at` | `expires_at` = creation (whole seconds) + TTL |
| `dispatched_at`, `lease_expires_at` | First claim; the 120 s claim lease |
| `acked_at`, `reboot_pending_at`, `completed_at` | Progress times; `completed_at` set exactly on terminal statuses |
| `pre_boot_at`, `post_boot_at` | Boot time the agent reported before and after the restart |
| `result_code`, `result_detail` | Agent or system reason (`expired`, `no_report`, `went_offline`, `cancelled_by_operator`, `bad_signature`, …); detail ≤ 1 KiB, plain text |
| `result` | What a read action returned; only on `succeeded`, or `failed` for a `run_command` that timed out (`agent_command_result_only_finished`); at most 262 144 characters of JSON (`agent_command_result_bounded`). A process list names signed-in users and command output can hold anything the command printed: readable only with `agent.manage`. NUL characters, which PostgreSQL cannot store, are removed; the size is counted as PostgreSQL counts it |

## Status

| From | To | By |
|---|---|---|
| `queued` | `dispatched` | agent claim (after signing) |
| `queued`, `dispatched` | `cancelled` | operator |
| `queued`, `dispatched` | `expired` | reconcile, past `expires_at` |
| `dispatched` | `queued` | reconcile, claim lease ran out |
| `dispatched` | `acked` | agent report |
| `dispatched` | `rejected_by_agent` | agent report (bad signature, expired, unsupported, …) |
| `dispatched`, `acked` | `reboot_pending` | agent report |
| `dispatched`, `acked`, `reboot_pending` | `succeeded`, `failed` | agent report |
| `reboot_pending` (`shutdown`) | `succeeded` | reconcile, no heartbeat 3 min after the warning ran out |
| `acked`, `reboot_pending` | `timed_out` | reconcile, start + delay (0 for actions without one) + 15 min passed (60 min for `install_software` and `remove_software`) |

Terminal: `succeeded`, `failed`, `timed_out`, `expired`, `cancelled`, `rejected_by_agent`. Repeating the
current status is a no-op; any other report that is not an arrow above is `409 invalid_transition`.

## Rules

| Rule | Where |
|---|---|
| Only an `active` agent takes commands (`409 agent_not_active`) | `application.queue_command` |
| One open command per agent (`409 command_already_open`) | partial unique index `agent_command_one_open_per_agent` |
| An in-progress booking on the computer's bench refuses `restart`, `shutdown`, `logoff`, `lock`, `install_software` and `remove_software` (`409 booking_in_progress`, details `booking_code`, `holder`, `ends_at`) unless `is_booking_override` with a `reason` | `bench_bookings.public.in_progress_booking_on_computer`; reason also `agent_command_override_needs_reason` |
| Software without an override is checked again when the computer collects the command: with a booking in progress it ends as `cancelled` / `booking_in_progress`, because it may have waited 30 minutes | `application.dispatch_pending_commands` |
| 20 commands per operator per 10 minutes, all actions together (`429 rate_limited`; soft limit) | `application.queue_command` |
| `delay_seconds` 10–600 (default 30), `ttl_seconds` 60–1800 (default 300), `notify_message` ≤ 200 | `contracts.py`, serializers |
| Cancel only `queued` or `dispatched` (`409 not_cancellable`) | `application.cancel_command` |
| An unacknowledged command past `expires_at` refuses `acked`, `reboot_pending` and `succeeded`; `rejected_by_agent` is still accepted | `application.report_command` |
| `succeeded` needs a boot time after the reported `pre_boot_at` | `application.report_command` |
| `reboot_pending` needs `boot_time`; `succeeded` of a `restart` too (422) | `application.report_command` |
| `succeeded` of `collect_logs` / `list_processes` needs `result` with a `lines` / `processes` list; any other report with a `result` is refused (422) | `application.report_command` |
| The agent does no booking or activity check of its own (D5) | agent |

## Operator API (`agent.manage`, session or JWT)

| Endpoint | Meaning |
|---|---|
| `POST /api/agents/{agent_id}/commands` | Body `{action, params?: {delay_seconds?, notify_message?, lines?}, ttl_seconds?, is_booking_override?, reason?}`. **`Idempotency-Key` required.** `201` + `Location`; a replay returns the first response with `Idempotency-Replayed: true`. `503 feature_unavailable` while keys are not configured |
| `GET /api/agents/{agent_id}/commands` | History, newest first, page-number paginated. Without `result`; `has_result` says whether the detail has one |
| `GET /api/agents/{agent_id}/commands/{command_id}` | One command with its `result`. The web app polls the list and fetches this when a result is opened |
| `POST /api/agents/{agent_id}/commands/{command_id}/actions/cancel` | Cancel; repeating it on a cancelled command is a no-op |
| `GET /api/agent-commands` | Commands of all agents with their computer; filters `action`, `status` (comma-separated), `agent_id` |

Commands made by [software jobs](../../software_jobs/docs/spec.md) are in these lists too, but do not count for the rate
limit. When a report, a cancel or a refusal at signing ends a command, `signals.command_finished` tells other features.

The representation never includes the envelope, the signature or the key ID.

## Agent API (signed `X-Agent-*`; an agent sees only its own commands, another agent's is `404`)

The command routes accept only the enrolled key, which the service holds. The desktop app signs with its own key
(`PUT /agent/app-key`), which the computer's users can read, and gets `403` here.

| Route | Meaning |
|---|---|
| `POST /agent/heartbeat` | Response adds `pending_commands` (signed, unexpired, queued or dispatched) |
| `POST /agent/commands/actions/claim` | `{"data": [envelope]}`; queued → dispatched with a 120 s lease; the same envelope again within the lease |
| `POST /agent/commands/{command_id}/actions/report` | `{status, boot_time?, result_code?, detail?, result?}`; `Idempotency-Key` optional. The agent acts only after `acked` is accepted, so a cancel that wins stops it |
| `POST /agent/commands/{command_id}/actions/authorize-download` | Addresses and repository credential for an acknowledged `install_software` ([software spec](../../software/docs/spec.md)) |
| `GET /agent/command-keys` | `[{key_id, public_key}]`; the agent pins it only over verified TLS and never replaces a pin |
| `POST /agent/enrollments` | Response adds `command_verify_keys` |
| `GET /agent/info` | Capabilities `commands_v1`, `software_v1` and endpoints `commands_claim`, `command_report` (`{command_id}` template), `command_keys`, only while the feature is on |

## Envelope and signature (`signing.py`)

```json
{"v": 1, "backend_key": "...", "agent_uid": "...", "command_id": "...", "action": "restart",
 "params": {"delay_seconds": 30, "notify_message": "..."}, "issued_at": "2026-12-21T10:00:00Z",
 "expires_at": "2026-12-21T10:05:00Z", "key_id": "...", "sig": "<base64url Ed25519>"}
```

Signed bytes, NUL-joined: `labmango-agent-command-v1`, `backend_key`, `agent_uid`, `command_id`, `action`,
`sha256_hex(canonical_json(params))` (sorted keys, no spaces, UTF-8), `issued_at`, `expires_at` (UTC, whole
seconds, `Z`). Golden vector: `tests/command_signature_vector.json`, copied byte for byte to
`agent/tests/commands/`; both repositories test it. Change both together.

## Configuration (`config/settings/base.py`)

| Setting | Meaning |
|---|---|
| `AGENT_COMMAND_VERIFY_KEYS` | `key_id=base64url_spki;…` public keys served to agents (two during rotation) |
| `AGENT_COMMAND_KEY_ID` | Key that signs; the feature is on only when it is listed in `AGENT_COMMAND_VERIFY_KEYS` |
| `AGENT_COMMAND_SIGNING_KEY_PATH` | Ed25519 PEM private key; **set only on workers consuming the signer queue**, never on the web process |
| `AGENT_COMMAND_IS_SIGNER` | True only in the signer worker (its start script sets it). A process that has the key path but not this flag refuses to start |
| `AGENT_COMMAND_SIGNER_QUEUE` | Celery queue of `agents.commands.sign` (default `agent_command_signer`) |
| `AGENT_COMMAND_RESULT_RETENTION_DAYS` | Days a finished command keeps its `result` (default 30; 0 keeps it forever) |

## Scheduled jobs and tasks (`tasks.py`)

| Task | When | What |
|---|---|---|
| `agents.commands.sign` | after commit of a create; retried 3 times | Signs a queued, unsigned command; safe to run twice. Before signing it checks the row: `request_mac` is right (the API wrote it and nobody changed it), not created in the future, expiry within the longest TTL; then again as the API would: known action, only that action's parameters, parameters and reason pass the action's rules and equal what the API would have stored, agent `active`, author active and holding `agent.manage`. A row that fails is never signed: it becomes `cancelled` with `result_code` `refused_at_signing` and the reason in `result_detail`, and a warning `agent_command.signing_refused` is logged. An expired row is left to reconcile. While the feature is off nothing is signed or claimed |
| `agents.commands.purge_results` | daily 03:17 (`agent-command-result-retention`) | Clears `result` on commands finished more than `AGENT_COMMAND_RESULT_RETENTION_DAYS` ago (default 30; 0 keeps results). The row, its reason and its audit fields stay. Batches of 500 on the partial index `agent_command_result_age_idx`; safe to run twice |
| `agents.commands.reconcile` | every 60 s (`agent-command-reconciliation`) | Expires queued/dispatched past `expires_at`; re-queues dispatched whose lease ran out; re-enqueues signing for commands unsigned after 30 s; confirms quiet shutdowns (`went_offline`); times out `acked`/`reboot_pending` after start + delay + 15 min (`no_report`). Batches of 500, conditional updates, safe to run twice |

## Rollout

The table is created by `agents/0001_initial` (owner decision: no new migration). A database that already
applied `agents.0001_initial` must be reset (`migrate agents zero`, which drops agent identities and grants)
or get by hand the table, and on `labs_agentidentity` the columns `app_public_key`, `app_public_key_sha256`,
`service_last_seen_at` and the constraint `agent_app_key_differs`. The software feature adds the tables
`agents_softwarepackage`, `agents_softwarerelease`, `agents_softwarecatalogstate` and `agents_agentsoftware`, and on
`agents_agentcommand` the index `agent_command_action_idx`. `migrate` does not notice that they are missing. Then: TLS verification on for the lab network; keys provisioned; the signer worker
started; the feature turned on for one lab. Rollback: unset `AGENT_COMMAND_KEY_ID`; agents get no command from
then on, also none already signed, and queued commands expire. A command an agent has already claimed still runs.

The signer worker is the compose service `agent-command-signer` (profile `agent-commands`): one process that
consumes only the signer queue and is the only container the key file is mounted in. Set
`COMPOSE_PROFILES=agent-commands` and put the key at `${LABMANGO_STATE_DIR}/agent-command-key.pem`;
`scripts/deploy/backend.sh` checks the file first and gives it to the container's user, mode 600. The worker
does not start when it cannot read the key or its public half is not in `AGENT_COMMAND_VERIFY_KEYS`, knows no task
but `agents.commands.sign`, and takes no Celery remote control. Changing `SECRET_KEY` invalidates `request_mac`: commands
queued but not yet signed are cancelled (`refused_at_signing`) and have to be sent again.

Windows agents: the service keeps its identity in its own folder. A computer enrolled with an earlier agent
version is enrolled once more, as administrator, with a new grant: users could read its old key (agent
`docs/agent-backend-integration.md`).
