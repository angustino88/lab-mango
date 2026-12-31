# Software jobs: several packages on several computers

**Status:** implemented; not yet tried on a real Windows computer. Updates without anyone asking:
[software rules](../../software_rules/docs/spec.md). What can be installed and the state of a computer:
[software spec](../../software/docs/spec.md). How one installation runs: [command spec](../../commands/docs/spec.md).

On the **Software** page a lab operator chooses computers and packages and applies them together. The server then works
through them, so the browser can be closed. Computers run at the same time; each computer does one job after the other.
A computer that is offline or in use gets its turn later, for up to 7 days.

## Models (`core/agents/models/software_job.py`)

| Model | Meaning |
|---|---|
| `SoftwareBatch` | One request: who, when, and the reason to go ahead during a booking; or the rule that asked |
| `SoftwareJob` | One package on one computer, with its place in the order. Once started it has an `AgentCommand` |

| `SoftwareJob.status` | Meaning |
|---|---|
| `waiting` | It is not its turn yet, or the computer is offline or in use |
| `started` | Its command exists; the command's status says how it goes |
| `not_started` | It could not start; `result_code` and `result_detail` say why |
| `cancelled` | An operator cancelled it before its turn |

The API shows `state`, made from both: `waiting`, `running` (command open), `succeeded`, `not_completed` (everything
else). A job whose command the computer never collected (it expired, or a booking began) is `waiting` again at once; the
scheduled task then gives it its place back. `waits_for` says what a waiting job waits for: `computer_offline`,
`service_stopped`, `computer_in_use`, or nothing (its turn comes by itself). Neither is ever stored.

## Rules

| Rule | Where |
|---|---|
| 1 to 50 computers, 1 to 20 packages, at most 500 jobs; every computer needs an active agent, every version must be in the repository, protected packages are refused. Nothing is stored if one of them is wrong (422) | `application.create_software_batch` |
| An operator can have at most 1000 waiting jobs, not counting those of rules (`409 too_many_waiting_jobs`) | same |
| A job becomes a command only when its computer has no open command, also none from the computer's own panel | `application.start_next_job` |
| It starts only while the computer's service is there (seen within `AGENT_HEALTH_OFFLINE_S`). The desktop app keeps a computer online without it, but only the service collects commands | same |
| All rules of a command are checked when the job starts, not when it is requested: booking, readiness, repository, and the operator's right (when it is signed) | `commands.public.queue_command` |
| While a booking is in progress on the computer, its jobs wait. With `is_booking_override` and a reason they go ahead, but only for the booking that was in progress on that computer when the batch was requested (`override_booking_id`); nobody decided about another one. Checked again when the computer collects the command, with or without an override | same; `commands.application.dispatch_pending_commands` |
| A job carries a keyed hash (`request_mac`) of what was requested and by whom; a row that the application did not write never becomes a command (`not_requested_here`). A cancelled job loses it. A given-up job keeps a second kind, which proves that it was asked for and cannot start it | `proof.py` |
| A job that fails or cannot start does not stop the ones behind it | `application.start_next_job` |
| A command the computer never collected gives its job the place back. That cannot run a job twice: the agent acts only after the server accepted its `acked`, which it refuses for an ended command | `application._put_back` |
| After a command that timed out or was refused by the agent, the rest of the same batch on that computer ends as `computer_not_answering` | `application.start_next_job` |
| A job that waited 7 days never starts (`waited_too_long`) | `application.start_next_job`, `_give_up_old_jobs` |
| A job of a software rule ends as `rule_changed` when that rule has been paused or ended, or another rule names the computer. At most 20 jobs of one rule run at the same time; the others keep their place | `application.start_next_job` |
| While commands or the repository are switched off in the settings, jobs keep their place | same |
| Commands of jobs do not count for the limit of 20 commands in 10 minutes | `commands.application.queue_command` |

## API (`agent.manage`, users only)

| Route | Meaning |
|---|---|
| `POST /api/software-batches` | `{agent_ids, changes: [{action, package_name, version?}], is_booking_override?, reason?}`. `Idempotency-Key` required |
| `GET /api/software-batches?states=&origin=&q=` | Requests, newest first, each with what it changes, its state and the number of computers per state. `origin`: `operator` or `rule`. `q`: a package or a computer |
| `GET /api/software-batches/{batch_id}` | One of them |
| `GET /api/software-batches/{batch_id}/computers?state=` | How each of its computers goes, with its jobs |
| `POST /api/software-batches/{batch_id}/actions/retry` | Asks again for what failed, only on the computers where it failed, as a new batch of the caller and without the booking override. Takes no body. `Idempotency-Key` required. `409 nothing_to_retry` when `can_retry` is false |
| `POST /api/software-batches/{batch_id}/actions/cancel` | Cancels every job no computer has begun. Safe to repeat |
| `GET /api/software-jobs?state=&batch_id=&agent_id=` | Jobs of all computers, newest request first |
| `POST /api/software-jobs/{job_id}/actions/cancel` | Cancels one job its computer has not begun (`409 not_cancellable`) |

An installation requested in a computer's own panel is a command without a job; it is not in this list but in
`GET /api/agent-commands`.

## State of a request

Worked out when it is read, never stored. A computer, and the whole request, is in the first of these states that one of
its jobs is in: `running`, `waiting`, `failed`, `cancelled`, `succeeded`.

- `cancelled` is what nobody wanted any more: cancelled by hand, or its rule changed. Everything else that did not work
  is `failed`, also a command the server refused to sign.
- A failure is open until somebody asks for the same package on that computer again (a new request that was cancelled
  does not count), a command from the computer's own panel installs or removes the package, the computer is ready and
  reports what was asked for, its rule ends or is replaced, or the computer loses its agent. The overview shows the open ones.
- `can_retry` is true when one of the open failures can be asked for again: the row carries its proof, so that asking
  again never vouches for a job that somebody wrote into the database, and the repository still has the version. What it
  no longer has is left out.

## Known limits

- Whoever can write to the database can mark a job that has ended as waiting, and it runs once more: its keyed hash
  stays, because it says who asked for what. That installs only what an operator had asked for on that computer.

- An error in one package does not stop a package that needs it; that one then fails or brings its own dependency.
- The limit of 20 running jobs of one rule is read when a job starts. Workers that start jobs of the same rule at the
  same moment can go over it by one each.
- Whoever can write to the database and has kept an earlier copy of a row can write that copy back. The keyed hash does
  not stop that.
- Nothing informs the operator when a batch has finished; the page shows it.
