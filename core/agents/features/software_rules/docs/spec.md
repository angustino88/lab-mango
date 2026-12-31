# Software rules: updates without anyone asking for each one

**Status:** implemented; not yet tried on a real Windows computer. How one update runs:
[software jobs](../../software_jobs/docs/spec.md).

A rule says which version of a package lab computers should have. Every 5 minutes the server compares that with what
the computers report and queues an ordinary software job for those that differ and can take it now. The page
**Automatic updates** shows the rules and how every computer stands to them.

Programs that update themselves must not do so on lab computers: they would move away from the rule's version, and the
rule would move them back. Changing them is outside this feature.

## Models (`core/agents/models/software_rule.py`)

| Model | Meaning |
|---|---|
| `SoftwareRule` | One package, the version (empty: always the newest), for which computers, paused or not, who and when |
| `SoftwareRuleComputer` | A computer the rule names: a chosen one, a test computer, or both |

A rule never changes. Editing it makes a new one that ends the old one in the same step (`replaces_id`), so the history
stays, and two people who edit the same rule cannot overwrite each other (`409 rule_ended`).

## Rules

| Rule | Where |
|---|---|
| `installed`: every computer that has the package, and one that an update of this rule left without it. `selected`: the chosen computers, also when they do not have it yet | `queries._is_for` |
| A rule names the equipment, not its agent: a computer keeps its rule when its agent is enrolled anew | `SoftwareRuleComputer` |
| One rule for all per package, and one rule per package for a chosen or test computer (`409 rule_overlap`). A chosen computer follows its own rule and not the one for all; what that one had queued for it is cancelled | `software_jobs.cancel_jobs_for_new_rule`; constraints `software_rule_one_for_all_per_package`, `software_rule_one_per_computer_and_package` |
| Editing a rule keeps its computers that have no active agent at the moment, because nobody could choose them; the rule names them in `without_agent`. Not those of a rule that is `not_saved_here` | `application._carried_over` |
| Newest means the newest release that is not a prerelease and can be installed. A computer that is ahead stays as it is | `queries.has_wanted_version` |
| A fixed version is installed also when it is older than what the computer has | same |
| Test computers get a new version at once. The others get it once it has been in the catalog and on one test computer for 24 hours. A test computer where it was begun and that does not have it holds them back, also while it is tried again there or when the package has gone from it. Without test computers all get it at once | `queries._is_tested` |
| A job is queued only for a computer whose service is there, that is ready and not in use. One that is offline or in use gets it later, whenever that is | `queries._stand` |
| A rule never overrides a booking, also not one that begins after its job was queued | `software_jobs` |
| One rule changes at most 20 computers at the same time, also when many come back together | `application.apply_rule`, `software_jobs.start_next_job` |
| A version that failed on a computer is not tried there again until the rule is saved again or paused and resumed. A job that waited too long or found the computer not ready is no failure. One that the server gave up for another reason, for example because the version was gone for a moment, is tried again after 24 hours | `queries._stand` |
| When it was installed but the computer still reports another version, it is tried again after 24 hours | same |
| A computer with an open job for the package, whoever asked for it, gets no second one | same |
| The rule does nothing while its version is not in the repository, its author may no longer manage software, none of its test computers has the package, or its keyed hash is wrong (`problem`) | `queries.evaluate` |
| Pausing, ending or replacing a rule cancels its jobs that no computer has begun. Ending it changes nothing on the computers | `application` |
| `labmango` and `chocolatey` are refused | `application._validate` |
| A keyed hash (`request_mac`) covers what the rule asks for, by whom, and whether it is paused or ended. A row that the application did not write does nothing and is shown as `not_saved_here`; so is every rule after a change of `DJANGO_SECRET_KEY`, until it is saved again | `proof.py` |

## How a computer stands to a rule

Worked out when it is read, never stored.

| `state` | Meaning |
|---|---|
| `current` | It has the version |
| `updating` | A job is queued or running, or it has just ended and the computer has not reported yet |
| `waiting` | It needs the version; `waits_for` says what is missing: `computer_offline`, `service_stopped`, `computer_in_use`, `computer_not_ready`, `test_computers`, `rule_problem`, `rule_inactive`, or nothing (it starts within 5 minutes) |
| `failed` | `detail` says why |

## API (`agent.manage`, users only)

| Route | Meaning |
|---|---|
| `GET /api/software-rules` | Rules in force, with the number of computers per state |
| `POST /api/software-rules` | `{package_name, version?, scope, agent_ids?, test_agent_ids?, replaces_id?}`. `Idempotency-Key` required |
| `GET /api/software-rules/{rule_id}` | One rule with the computers it names, also after it has ended |
| `GET /api/software-rules/{rule_id}/computers?state=` | How each computer stands to it |
| `POST /api/software-rules/{rule_id}/actions/pause`, `resume`, `end` | Safe to repeat |

## Known limits

- With a new release every day the other computers never get one, because each has to be a day old. Use a rule without
  test computers for such a package.
- A package somebody removes from a chosen computer comes back. Take the computer out of the rule first.
- A file that somebody replaces in the repository under the same version is not a new version: computers that have the
  version keep the old file, and the others get the new one without a test period.
- Whoever can write to the database and has kept an earlier copy of a row can write that copy back, for example to bring
  an ended rule back. The keyed hash does not stop that.
- Nothing informs the operator when an update fails; the page shows it.
