# Software jobs: several packages on several computers

**Status:** implemented; not yet tried on a real Windows computer. What can be installed and the state of a computer:
[software spec](../../software/docs/spec.md). How one installation runs: [command spec](../../commands/docs/spec.md).

On the **Software** page a lab operator chooses computers and packages and applies them together. The server then works
through them, so the browser can be closed. Computers run at the same time; each computer does one job after the other.

## Models (`core/agents/models/software_job.py`)

| Model | Meaning |
|---|---|
| `SoftwareBatch` | One request: who, when, and the reason to go ahead during a booking |
| `SoftwareJob` | One package on one computer, with its place in the order. Once started it has an `AgentCommand` |

| `SoftwareJob.status` | Meaning |
|---|---|
| `waiting` | It is not its turn yet |
| `started` | Its command exists; the command's status says how it goes |
| `not_started` | It could not start; `result_code` and `result_detail` say why |
| `cancelled` | An operator cancelled it before its turn |

The API shows `state`, made from both: `waiting`, `running` (command open), `succeeded`, `not_completed` (everything
else). It is never stored.

## Rules

| Rule | Where |
|---|---|
| 1 to 50 computers, 1 to 20 packages, at most 500 jobs; every computer needs an active agent, every version must be in the repository, protected packages are refused. Nothing is stored if one of them is wrong (422) | `application.create_software_batch` |
| An operator can have at most 1000 waiting jobs (`409 too_many_waiting_jobs`) | same |
| A job becomes a command only when its computer has no open command, also none from the computer's own panel | `application.start_next_job` |
| All rules of a command are checked when the job starts, not when it is requested: booking, readiness, repository, and the operator's right (when it is signed) | `commands.public.queue_command` |
| A computer with a booking in progress is skipped (`booking_in_progress`), unless the batch has `is_booking_override` and a reason. The override also holds for a booking that begins before the job's turn. Checked again when the computer collects the command | same; `commands.application.dispatch_pending_commands` |
| A job carries a keyed hash (`request_mac`) of what was requested and by whom; a row that the application did not write never becomes a command (`not_requested_here`) | `application.job_mac` |
| A job that fails or cannot start does not stop the ones behind it | `application.start_next_job` |
| After a command that expired, timed out or was refused by the agent, the rest of the same batch on that computer ends as `computer_not_answering`. So a computer that is switched off ends after 30 minutes | same |
| A job that waited 12 hours never starts (`waited_too_long`); the command of a job that starts just before is valid for 30 minutes as usual | same |
| While commands or the repository are switched off in the settings, jobs keep their place | same |
| Commands of jobs do not count for the limit of 20 commands in 10 minutes | `commands.application.queue_command` |

## API (`agent.manage`, users only)

| Route | Meaning |
|---|---|
| `POST /api/software-batches` | `{agent_ids, changes: [{action, package_name, version?}], is_booking_override?, reason?}`. `Idempotency-Key` required |
| `GET /api/software-batches/{batch_id}` | The request and the number of jobs per state |
| `POST /api/software-batches/{batch_id}/actions/cancel` | Cancels every job no computer has begun. Safe to repeat |
| `GET /api/software-jobs?state=&batch_id=&agent_id=` | Jobs of all computers, newest request first |
| `POST /api/software-jobs/{job_id}/actions/cancel` | Cancels one job its computer has not begun (`409 not_cancellable`) |

An installation requested in a computer's own panel is a command without a job; it is not in this list but in
`GET /api/agent-commands`.

## Known limits

- An error in one package does not stop a package that needs it; that one then fails or brings its own dependency.
- Nothing informs the operator when a batch has finished; the page shows it.
