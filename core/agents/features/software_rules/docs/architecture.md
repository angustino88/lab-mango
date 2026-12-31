# Software rules architecture

Behavior and rules: [spec.md](spec.md).

```mermaid
flowchart LR
  post[POST /api/software-rules] --> create[create_software_rule] --> rules[(SoftwareRule)]
  create -->|on commit| one[agents.software_rules.apply_one]
  beat[Celery beat, every 5 minutes] --> all[agents.software_rules.apply_all]
  one --> apply[apply_rule]
  all --> apply
  apply --> evaluate[queries.evaluate]
  page[GET /api/software-rules] --> evaluate
  evaluate -->|software/public.py| catalog[(catalog and reports)]
  evaluate -->|software_jobs/public.py| jobs[(SoftwareJob)]
  apply -->|queue_rule_jobs| jobs
```

- **Direction:** this feature uses `software/public.py`, `software_jobs/public.py` and
  `bench_bookings/public.py`. Only `software_overview` imports it; the package list reads the rule tables themselves. `SoftwareBatch.rule` leads from a job to its rule.
- **Why state is worked out and not stored:** what a computer should have changes with the catalog, its report, bookings
  and time. One function decides it for the page and for the task, so they cannot disagree.
- **Cost:** `evaluate` makes a fixed number of queries plus one permission check per author. PostgreSQL picks the
  packages in question out of each report (`software_reports`), so the full lists are never loaded.

## Races

| Race | Guard |
|---|---|
| Two workers apply one rule | The rule row lock; the second one skips it |
| Pause, end or replace against apply | Same lock: jobs are queued before and then cancelled, or not at all |
| Two operators save rules for the same computers | The two unique constraints (`409 rule_overlap`) |
| Two operators edit the same rule | `replaces_id` must still be in force, under its row lock (`409 rule_ended`) |
| A rule changes while a job of it starts | `start_next_job` reads the rule again; a change that commits later finds the job started and cancels its command |
| Same request sent twice | `Idempotency-Key` |
| Lock order | The rule, then the equipment it names (`FOR KEY SHARE`, what its foreign keys would take later), then jobs, then commands. All jobs of a change are locked by one query in the order in which a computer works through them. Whoever holds a job or an agent never takes a rule or an equipment, and whoever holds a job never takes an agent |

## Rollout

Migration `agents/0003` adds two empty tables and a nullable column to `SoftwareBatch`. Nothing happens until an
operator saves a rule. To stop all of it at once, pause the rules. Rolling back: stop the workers, deploy the earlier
version, and migrate `agents` to `0002`; the rules are lost, jobs and commands stay.
