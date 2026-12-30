# Software installation: Lab Mango installs approved software on lab computers

- Tier: T2 · Status: **Draft, needs owner approval** · Date: 2026-12-30
- Repositories: `lab-mango` (backend), `agent` (runs the installs), `beauty` (screens)

Replaces **Pacman**, the separate desktop tool that installs Chocolatey packages from Artifactory. A lab operator
picks a computer, a package and a version in Lab Mango. The Lab Mango agent on that computer runs the install as a
Windows Service and reports the result.

## Owner decisions (2026-12-30)

| # | Decision |
|---|---|
| S1 | Lab operators may install software |
| S2 | No installs started from the computer itself. Pacman is removed |
| S3 | Artifactory access is read-only |

Open decisions are in [section 13](#13-decisions-needed).

## 1. Problem and acceptance criteria

Pacman works only for someone who sits at the computer (or in its remote session) with administrator rights. Nobody
sees which computer has which version, who installed it, or whether it failed. The service desk's "Software
installation" request ends in the same manual work.

1. A lab operator installs, changes the version of, or removes an approved package on one computer from the web app,
   without administrator rights on that computer and without a UAC prompt.
2. A person who is not a lab operator, and any API key, cannot.
3. Only approved packages, and only versions that exist in the configured Artifactory repository, can be requested.
4. Nothing is installed while the computer's bench is in use, or due to be used before the install would end.
5. Every request keeps who asked, when, the outcome, and the reason when it failed.
6. Lab Mango shows the software installed on each computer and when that was last reported.
7. The computer stays "online" during a long install.
8. No Artifactory credential passes through Lab Mango, a log or a command line.

**Not in scope:** Linux and macOS, automatic reboots, updating the agent itself, building or publishing packages,
license seat checks, installs requested by lab members, tools that are not Chocolatey packages.

## 2. Current state (verified by reading the source)

| Fact | Evidence |
|---|---|
| The agent can run as a Windows Service. It is created without `obj=`, so Windows runs it as LocalSystem | `agent/src/core/runtime/service.py:328-342` |
| The package installs the agent in `Desktop` mode by default; `Service` and `Both` are options | `agent/prj/config/nuget/tools/chocolateyinstall.ps1` |
| The tray application gets administrator rights only when the person signed in is an administrator (`HighestAvailable`) | `agent/prj/config/builder/extension/setup.bat`, `:install_desktop` |
| Each request of the agent is signed with the computer's own key; the backend derives the computer from it | `core/agents/api/authentication.py` |
| "Configured in the web app, fetched and run by the agent, reported back" already exists | `core/labs/features/license_checks`, `core/agents/api/license_checks.py` |
| Lab operators are the holders of `lab_operations.manage` (Lab Coordinator, Lab Administrator) | `core/users/permissions.py` |
| The service desk has a "Software installation" template with free-text software and computer | `core/service_desk/features/tickets/defaults.py:183` |

### Problems in the agent that must be fixed first

These exist today. They matter little while the service only reads and reports, and a lot once it installs software
as LocalSystem.

| # | Problem | Evidence | Consequence |
|---|---|---|---|
| P1 | The key goes to the Credential Manager of the Windows user who enrolls. The service runs as another account | `identity.py:144-154`, `docs/agent-backend-integration.md:33` (agent) | The service probably cannot sign requests. **Not verified on Windows** |
| P2 | `identity.json` holds the backend URL and the TLS choice, and its Windows permissions are not restricted. Every user can create files below `%PROGRAMDATA%` | `identity.py:191-193`, `:224-233`; `docs/configuration.md:63` (agent) | A local user could point the LocalSystem service at a server of their own |
| P3 | The service reports the activity `free` every 5 minutes, also while the tray application reports the real activity | `runner.py:466-476`, `activity_ctrl.py:69` (agent) | In `Both` mode a computer in use is shown as free |
| P4 | In `Both` mode the tray application and the service share the same outbox and observation files; the runner lock is taken only by the runner | `paths.py:88`, `runner.py`, `_lock`; `docs/architecture.md` "Persisted data" (agent) | Lost or duplicate reports |
| P5 | The runner does one task at a time | `runner.py`, `run_forever` (agent) | A long install stops the heartbeat: "delayed" after 180 s, "offline" after 900 s |

## 3. Proposed behavior

```mermaid
sequenceDiagram
    actor O as Lab operator
    participant W as Web app
    participant B as Backend
    participant A as Agent service (LocalSystem)
    participant R as Artifactory (read-only)
    B->>R: Read versions of approved packages (scheduled)
    O->>W: Install package X 2.1 on PC-014
    W->>B: POST /api/labs/software-jobs
    B-->>W: 202, job queued
    loop about every minute
        A->>B: Claim the next job (signed)
    end
    Note over B: Checks bench in use, approval, agent ready
    B-->>A: Package id, version, action, claim token
    A->>R: choco install, from this source only
    A->>B: Progress, then the outcome
    A->>B: Snapshot of the installed software
    B-->>O: Notification: succeeded or failed
```

The backend sends **data, never a command**: an action from a closed list, a package id and a version. The agent
builds the `choco` arguments itself and has its own rules, which the backend cannot override (section 8).

### Job states

Values follow the response standard (ASY-3).

```mermaid
stateDiagram-v2
    [*] --> queued: operator requests
    queued --> running: agent claims
    queued --> canceled: operator cancels
    queued --> failed: not claimed before expires_at
    running --> succeeded
    running --> failed
```

- `succeeded`, `failed` and `canceled` are final. "Try again" creates a new job that names the earlier one.
- A running job cannot be canceled: stopping an installer halfway can leave a computer broken.
- `requires_reboot` is a flag on a succeeded job. Lab Mango shows it; nobody is logged off and nothing is rebooted.
- A job whose agent stops reporting becomes `failed` with `agent_lost`. It is **never repeated automatically**, because
  the install may have finished. A late report changes nothing on the job; the next software snapshot shows the truth.

This state is separate from equipment lifecycle, booking, assignment and live activity (AGENTS.md rule 2).

### When a job may start

The backend decides when the agent claims. It gives out no job while the computer's bench has a booking in progress, or
a reserved booking that starts within the package's time limit. The job stays queued and the web app says why it waits
(`bench_in_use`, `bench_booked_soon`, `agent_offline`, `agent_not_ready`).

A booking made after the start is not blocked: the tray application tells the person that software is being installed.
An operator who needs certainty schedules a downtime window first. Installing during downtime is allowed.

## 4. Ownership

| Piece | Owner | Uses |
|---|---|---|
| Packages, jobs, installed software | new feature `core/labs/features/software` with models in `core/labs/models/software` | `equipment.public` (computer, bench), a **new** `bench_bookings.public` query "is this bench free until", notifications |
| Signed agent routes | `core/agents/api/software.py` | `software.public` only, as `license_checks.py` does |
| Reading versions from Artifactory | adapter behind a port in `software/contracts.py`, resolved by `config` | Artifactory NuGet API, read-only |
| Running Chocolatey | `agent/src/core/software/` (no Qt) | |
| Screens | `beauty/src/features/lab-equipment/software` | |

`software` does not import `core.agents`; the agents app calls `software.public`, so there is no cycle.

## 5. Data model

| Model | Main fields | Rules in PostgreSQL |
|---|---|---|
| `SoftwarePackage` | `package_id`, `name`, `description`, `is_enabled`, `install_parameters`, `timeout_minutes` (default 45), `version` (row version) | Unique `lower(package_id)`; format check; `timeout_minutes` 1 to 240 |
| `SoftwareRelease` | `package`, `version`, `is_listed`, `first_seen_at`, `last_seen_at` | Unique (`package`, `version`) |
| `SoftwareJob` | `computing`, `package`, `action` (`install`, `uninstall`), `version`, `status`, `requested_by`, `retry_of`, `expires_at`, `claim_token`, `lease_until`, `claimed_at`, `finished_at`, `progress`, `exit_code`, `requires_reboot`, `error_code`, `error_message`, `log_tail` | One open job per (`computing`, `package`); one running job per `computing`; `install` has a version; final states have `finished_at`; running has a claim token |
| `InstalledSoftware` | `computing`, `package_id`, `version`, `package` (nullable), `first_seen_at`, `last_seen_at` | Unique (`computing`, `lower(package_id)`) |
| `ComputingSoftwareState` | `computing`, `sequence`, `reported_at`, `is_ready`, `not_ready_reason` | One row per computer |

- One action `install` covers install, upgrade and downgrade: the operator picks the version the computer should have.
  The web app compares it with the installed version and asks for confirmation of a downgrade.
- `InstalledSoftware` lists Chocolatey packages, also unapproved ones. It is not a list of every Windows program.
- `log_tail` keeps the last 64 KiB with credentials removed, for 30 days. The job itself is kept (decision Q4).
- Versions are compared by NuGet rules, never as text.
- Migration: tables only, no existing data touched. While the database is blank they are folded into
  `labs.0001_initial`, as the owner asked before (ADR 005); once a database is deployed they need their own migration.

### Write paths

| Write path | Race | Guard | Runs twice |
|---|---|---|---|
| Request a job | Two operators, same computer and package | Conditional unique constraint `software_job_one_open_per_package`, mapped to `409` | Same `Idempotency-Key` returns the first job |
| Claim | Two claims; booking created at the same moment | Lock the bench (`lock_benches`, as every booking writer does), then the job with `skip_locked`; `software_job_one_running` | A claim repeated by the same agent returns its running job |
| Report progress or outcome | Late report after `agent_lost` | Row lock; claim token must match and status must be `running` | Same outcome again is acknowledged, no change |
| Cancel | Cancel against claim | Row lock, allowed only from `queued`, else `409` | Already canceled is `409` (ASY-5) |
| Expire and mark lost (scheduled) | Two workers | Conditional update on status and time | No effect |
| Software snapshot | Older snapshot arrives late | Lock `ComputingSoftwareState`, apply only a higher `sequence` | Same sequence is acknowledged, no change |
| Version sync | Two workers | `update_or_create` on the unique key | No effect |

Lock order: bench, then job, then software state. The existing `claim_leased_record` is not used for jobs: it hands an
expired lease to the next worker, and an install must not run again by itself.

## 6. API contract

All routes are new, so nothing breaks.

### Web app (`/api/labs`)

| Route | Meaning | Who |
|---|---|---|
| `GET /software-packages`, `GET /software-packages/{id}` | Approved packages with their newest version | Lab operator |
| `GET /software-packages/{id}/releases` | Versions that can be installed | Lab operator |
| `POST /software-packages`, `PATCH /software-packages/{id}` | Approve a package, change or disable it | Decision Q1 |
| `GET /installed-software?computing_id=` | What is installed, and when it was reported | Lab operator |
| `GET /software-jobs`, `GET /software-jobs/{id}` | Requests and their outcome | Lab operator |
| `POST /software-jobs` | Request one action on one computer; `202` with `Location` | Lab operator |
| `POST /software-jobs/{id}/actions/cancel` | Cancel a queued job | Lab operator |

### Agent (`/agent`, signed; capability `software_jobs`)

| Route | Meaning |
|---|---|
| `POST /agent/software-jobs/actions/claim` | The next job for this computer, or `null` |
| `POST /agent/software-jobs/{id}/actions/report` | Progress (extends the lease) or outcome, with the claim token |
| `POST /agent/software-inventory/actions/report` | Complete snapshot: packages, versions, whether installs are possible |

### Standards preflight: what blocks the work

`docs/api/mechanisms.md` says a **missing** shared mechanism is built first, never inside a feature.

| Rule | Needed for | Status |
|---|---|---|
| RW-6, WRT-8 `Idempotency-Key` | `POST /software-jobs` | missing |
| VAL-6 relation ids that match nothing | `computing_id`, `package_id` | missing |
| RW-5, WRT-9 `If-Match` | `PATCH /software-packages/{id}` | missing |
| COL-9 cursor pagination | `GET /software-jobs` above about 10,000 rows | missing; page numbers suffice at first |

The first two are needed for phase 3. Each is its own change in `core/common`, or a gap the owner accepts (Q6). The full
rule table per operation belongs in the implementation brief.

## 7. Authorization

- Requesting and canceling: `lab_operations.manage`, which is exactly "lab operators" (S1). The permission registry asks
  to reuse a permission when the same people need the action, so no new one is added for this.
- The policy admits **users only**. The usual `LAB_OPERATIONS_ACCESS` also admits the shared API key
  (`core/labs/features/base/access.py`), and an API key must never be able to install software.
- Agents see and report only jobs of their own computer, taken from the signature and never from the body. A job of
  another computer is `404`.

## 8. Security

Whoever controls the package repository, or this feature, controls every lab computer with administrator rights:
Chocolatey packages run their own scripts as LocalSystem. The limits below are the point of this design.

| Risk | Guard |
|---|---|
| Harmful package in the repository | Publishing is limited to a few named people; released versions cannot be overwritten or deleted. **To be confirmed in Artifactory (Q3)** |
| Package from the public Chocolatey site | The agent always passes the one configured source; package dependencies must be in that repository too |
| A stolen or misused Lab Mango account | Approved packages only, users only, notification and permanent record per job |
| A tampered or replaced backend | Source, allowed actions and argument format are fixed on the agent. The source comes from the administrator's `settings.toml`, never from the backend |
| Argument injection | Package id `^[A-Za-z0-9][A-Za-z0-9._-]{0,99}$` and a strict version format, checked by backend **and** agent; fixed argument list; no shell |
| Install parameters used to run something | Set only on the approved package, never per job; limited characters and length; logged |
| Someone listening in between | No installs unless TLS is verified for the backend **and** Artifactory uses HTTPS (`not_ready_reason: tls_not_verified`) |
| A local user takes over the service | P1 and P2 fixed; the agent folder, its state and `settings.toml` writable by administrators only, checked at every start, otherwise installs stay off |
| Credential leak | Anonymous read inside the network, or a read-only token that an administrator stores once in Chocolatey's own source configuration. Installs name the source, so the token is on no command line and never in Lab Mango |

The agent also refuses the packages `labmango` and `chocolatey`: replacing the agent stops the service that is doing
the install. Agent updates keep their existing path.

## 9. Agent behavior

- **Only the service installs.** The tray application shows "software is being installed" and nothing else.
- **A separate worker** runs `choco`, so heartbeats continue (P5). One job at a time.
- **Journal before start.** The claim is written to disk first. After a crash or restart the agent reports `interrupted`
  and a fresh snapshot. It does not run the job again.
- **Stopping the service** during an install waits for it as long as Windows allows and never kills the installer.
- **Outcome from exit codes:** `0` succeeded; `1641` and `3010` succeeded and reboot required; `350` failed with
  `reboot_pending`; anything else failed. Text in the output never decides the outcome.
- **Time limit** from the package, passed to `choco` as well. Afterwards the job is `failed` with `timeout`.
- **Snapshot** after each job, at start and every 6 hours.
- **Not ready** instead of failing later: `chocolatey_missing`, `source_missing`, `tls_not_verified`,
  `unsafe_permissions`, `not_a_service`. The web app shows the reason and disables Install.

### What is reused from Pacman

| Pacman file | Use |
|---|---|
| `choco_service.py` | Finding `choco.exe`, running it without a window, streaming, reading `--limit-output`. With the fixes below |
| `package_installer_thread.py` | Reading the download percentage. Qt removed |
| `package_loader_thread.py` | The rule "installed but no longer in the repository: uninstall only" |
| `choco_ctrl.py`, `repo_setup_thread.py` | Replaced by the web app and by configuration |
| `choco_install_thread.py` | Not reused: it runs the newest matching script in `%TEMP%` as administrator. Chocolatey is part of the computer's setup |

Not carried over: sorting versions as text (`9.0.0` above `10.0.0`), treating `3010` as a failure, `choco source set`
(not a documented command), listing packages from every source after a refresh, and the password as a `choco` argument.

## 10. Web app

| Where | What |
|---|---|
| Computing equipment → computer → **Software** | Installed packages, newer version available, Install, Change version, Remove, job in progress, last report |
| Computing equipment → **Software jobs** | All jobs with status, reason for waiting, who, when, output; cancel, try again |
| **Software packages** | Approved packages, versions, enable or disable |
| Service desk ticket of type "Software installation" | Later: open the install form from the ticket |

The backend sends the allowed actions and waiting reasons; the browser does not work them out.

## 11. Delivery

| Phase | Content | Done when |
|---|---|---|
| 0. Prove it | On one real lab computer: the service as LocalSystem reads its key, installs, upgrades and removes one test package from Artifactory, and a package that needs a reboot. No product code | Written result per step. **If this fails, the design changes** |
| 1. Make the agent safe | P1 to P5; roll out service mode | Tray application and service run side by side with correct activity; a standard user cannot change the service's files |
| 2. See | Models, snapshot route, Software tab, read-only | Installed software is shown for every computer that has the service |
| 3. Install | Approved packages, version sync, jobs, agent worker, notifications; one computer at a time | All criteria of section 1 pass on two pilot benches |
| 4. Remove Pacman | See below | No Pacman left, its account revoked |
| 5. Later | Tool profiles, several computers at once, service desk link | Separate approval |

**Switching off:** a setting stops giving out jobs at once; running installs finish. The agent has its own setting in
the administrator's file, off by default, so each computer is switched on deliberately. Older agents do not know the
capability and keep working; an older backend does not advertise it.

### Removing Pacman

Only after phase 3 has run on the pilot benches, so nobody is left without a way to install software.

1. Export Pacman's tool profiles from the service gateway; they are the starting list of approved packages.
2. Approve the packages still in use and compare with the installed software from phase 2.
3. Uninstall Pacman on every computer. The snapshot shows where it is left, if Pacman is itself a Chocolatey package.
4. Remove the source and password that Pacman stored in Chocolatey, and **revoke that Artifactory account**.
5. Remove the tool-profile endpoint from the gateway when nothing else uses it.

Removing Pacman does not stop a local administrator from running `choco` by hand. Such changes appear in the next
snapshot, without a job.

## 12. Tests and monitoring

| Criterion | Test |
|---|---|
| 1 | API test for request to outcome; agent test with a fake `choco`; manual run on Windows in phases 0 and 3 |
| 2 | Permission tests per role; API key refused for read and write; another computer's agent gets `404` |
| 3 | Disabled package, unknown version, malformed id and version, on backend and agent |
| 4 | Claim against booking in progress, starting soon, and created at the same moment (two transactions) |
| 5 | Every final state; late report after `agent_lost`; two claims at once; cancel against claim |
| 6 | Older, repeated and empty snapshots |
| 7 | Heartbeats continue during a long fake install |
| 8 | Search for the token in arguments, logs, `log_tail` and API responses |

Query budgets: the job list and the installed-software list each stay constant in queries for any page size, at most
100 rows per page. Watch: jobs queued longer than a day, failure rate per package, `agent_lost`, computers not ready by
reason, age of the last version sync.

## 13. Decisions needed

| # | Question | Recommendation |
|---|---|---|
| Q1 | Who approves packages? | Lab Administrators, with a new permission `software_package.manage`. Lab operators then install anything approved. A coordinator then cannot approve a package and install it alone; an administrator still can. License checks are split the same way |
| Q2 | Do the backend, Artifactory and the lab computers use HTTPS with a certificate the computers trust? | Required before phase 3. The agent's documentation says the gateway has no certificate yet; the backend and Artifactory are not verified |
| Q3 | Who can publish to the Artifactory repository, and can a released version be overwritten? | A few named people; no overwrite and no delete |
| Q4 | How long are jobs kept? | Without limit; the output for 30 days |
| Q5 | May the backend server reach Artifactory? | Yes, read-only. Otherwise an agent has to report the available versions, which is more work and less reliable |
| Q6 | Missing API mechanisms (section 6) | Build `Idempotency-Key` and relation-id checks first, as separate changes |

## 14. Alternatives considered

| Alternative | Why not |
|---|---|
| Copy Pacman into the tray application | Has administrator rights only when an administrator is signed in, and contradicts S2 |
| Backend connects to computers (WinRM, PowerShell remoting) | Needs administrator credentials for every computer on the server and an open inbound port |
| Backend sends a command line to run | Any flaw in the backend becomes full control of every computer |
| Chocolatey for Business, Intune or SCCM | Fits if the company already runs one; licenses and a second system without benches and bookings. Not evaluated further |
| A separate installer service next to the agent | Smaller privileged part, but a second enrollment, update and health path. Reconsider if phase 0 shows that the agent cannot be made safe |
