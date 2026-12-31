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

- **Direction:** this feature uses `commands/public.py`, `software/public.py` and the booking queries of
  `bench_bookings/public.py`. None imports it. `software_rules` uses it through its `public.py`. `commands`
  announces the end of a command with the `command_finished` signal and does not know who listens.
- **Why a queue table and not a chain of tasks:** a Celery message can be lost and cannot be shown or cancelled. The
  rows are the truth. The signal only makes the next job start at once; the schedule finds it within a minute anyway.
- **Why a job is not a command:** a command is signed, expires within 30 minutes and holds the computer's only open
  slot. A job may wait for days, and what it needs is checked when its turn comes.

## Races

| Race | Guard |
|---|---|
| Two workers start the next job | Agent row lock, then `agent_command_one_open_per_agent` |
| A job is put back while another worker starts it again | The job row is locked together with the condition that its command was never collected |
| Cancel against start | The job row lock: it is cancelled or started, never both (`software_job_started_iff_command`) |
| Same request sent twice | `Idempotency-Key` |
| A command expires or ends for a booking during the cancel | The commands are locked before any job is put back, so each job is either waiting or has an open command |
| Cancelling a batch against `reconcile_commands` | The batch update skips locked commands, so it never waits while holding others |
| Two operators retry the same batch | The batch row lock; the second one finds that everything was asked for again |
| Lock order | `start_next_job`: agent, then jobs. Cancelling: jobs, by one query in running order, then commands; it never locks an agent |

## Which computers a run looks at

`start_waiting` takes at most 200 computers a minute that are online, have a waiting job and no open command, in random
order: with more of them than one run takes, computers in use must not keep the others out.

## Rollout

Migration `agents/0002` only adds two empty tables. Rolling back: stop the workers, deploy the earlier version, and
migrate `agents` to `0001`; waiting jobs are lost, commands stay.
