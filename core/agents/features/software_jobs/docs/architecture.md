# Software jobs architecture

Behavior and rules: [spec.md](spec.md).

```mermaid
flowchart LR
  post[POST /api/software-batches] --> create[create_software_batch] --> jobs[(SoftwareBatch / SoftwareJob)]
  create -->|on commit| next[agents.software_jobs.start_next]
  ended[commands: command_finished signal] -->|on commit| next
  beat[Celery beat, every minute] --> waiting[agents.software_jobs.start_waiting]
  next --> start[start_next_job]
  waiting --> start
  start -->|public.py| queue[commands.queue_command] --> cmd[(AgentCommand)]
  start --> jobs
```

- **Direction:** this feature uses `commands/public.py` and `software/public.py`. Neither imports it. `commands`
  announces the end of a command with the `command_finished` signal and does not know who listens.
- **Why a queue table and not a chain of tasks:** a Celery message can be lost and cannot be shown or cancelled. The
  rows are the truth. The signal only makes the next job start at once; the schedule finds it within a minute anyway.
- **Why a job is not a command:** a command is signed, expires within 30 minutes and holds the computer's only open
  slot. A job may wait for hours, and what it needs is checked when its turn comes.

## Races

| Race | Guard |
|---|---|
| Two workers start the next job | Agent row lock, then `agent_command_one_open_per_agent` |
| Cancel against start | The job row lock: it is cancelled or started, never both (`software_job_started_iff_command`) |
| Same request sent twice | `Idempotency-Key` |
| Cancelling a batch against `reconcile_commands` | The batch update skips locked commands, so it never waits while holding others |
| Lock order | `start_next_job`: agent, then jobs. Cancelling: jobs, then commands; it never locks an agent |

## Rollout

Migration `agents/0002` only adds two empty tables. Rolling back: stop the workers, deploy the earlier version, and
migrate `agents` to `0001`; waiting jobs are lost, commands stay.
