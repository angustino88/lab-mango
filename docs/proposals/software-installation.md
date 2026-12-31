# Software installation: Lab Mango installs software from Artifactory on lab computers

- Tier: T2 · Status: **Approved by the owner 2026-12-30, built; review, Windows test and merge approval open** · Date: 2026-12-30
- Repositories: `lab-mango` (backend), `agent` (runs the installs), `beauty` (screens)

Replaces **Pacman**, the separate desktop tool that installs Chocolatey packages from Artifactory. A lab operator
picks a computer, a package and a version in Lab Mango. The Lab Mango agent on that computer runs the install as a
Windows Service and reports the result.

## What was built, and where it differs from this design

The remote command work (lab-mango #164, agent #16, beauty #143) already had signed commands, one open command per
computer, `Idempotency-Key`, and the fixes for P1 to P5. Installing is therefore two more **typed commands**, not a
second job system next to it. Current behavior: `core/agents/features/software/docs/spec.md`. The sections below keep
the reasoning; where they differ from this table, the table is right.

| Topic | Design below | Built |
|---|---|---|
| Request and state | Own `SoftwareJob` and routes `/api/labs/software-jobs` | `AgentCommand` with `install_software` and `remove_software`; list over all computers `GET /api/agent-commands` |
| Place | `core/labs/features/software` | `core/agents/features/software` |
| Permission | `lab_operations.manage` | `agent.manage`: the same roles, users only |
| Bench in use | The job waits until the bench is free | Refused with the booking shown; an operator can go ahead with a reason. A booking that starts soon does not stop it |
| Computer switched off | The job waits up to a day | The command ends as `expired` after at most 30 minutes, and nothing runs later |
| Artifactory address on the computer | From the administrator's `settings.toml` | From Lab Mango with the token. The files' SHA-512 are signed, so another address cannot bring in another package. No setting on each computer |
| Which files | Agent asks the feed | Lab Mango works out the dependencies and signs name, version and SHA-512 of every file |
| Installed software | One row per package | One list per computer, replaced by each report |
| Lost agent | `agent_lost` after the lease | `timed_out` 60 minutes after the start |
| "Try again" | New job that names the earlier one | Request it again |
| Several computers or packages | Later | Built after the first version at the owner's request: `core/agents/features/software_jobs/docs/spec.md`. Such a job waits up to 7 days for a computer that is offline or in use |
| Automatic updates | Not planned | Built at the owner's request: `core/agents/features/software_rules/docs/spec.md` |
| Not built | | Approved tool list (S6), notification when a job ends, bench downtime link |

## Owner decisions (2026-12-30)

| # | Decision |
|---|---|
| S1 | Lab operators may install software |
| S2 | No installs started from the computer itself. Pacman is removed |
| S3 | Artifactory access is read-only. Lab Mango reads the package list with a read-only token |
| S4 | The package list is read from Artifactory. By default every package in the configured repository can be installed, without an approval step |
| S5 | Who publishes to that repository is managed in Artifactory and is out of scope here |
| S6 | An approved tool list can be switched on when it is needed ([below](#optional-approved-tool-list)) |
| S7 | Lab Mango delivers the Artifactory token to the computers. All computers use one read-only token |

Open decisions are in [section 13](#13-decisions-needed).

## 1. Problem and acceptance criteria

Pacman works only for someone who sits at the computer (or in its remote session) with administrator rights. Nobody
sees which computer has which version, who installed it, or whether it failed. The service desk's "Software
installation" request ends in the same manual work.

1. A lab operator installs, changes the version of, or removes a package on one computer from the web app,
   without administrator rights on that computer and without a UAC prompt.
2. A person who is not a lab operator, and any API key, cannot.
3. The package list and the versions come from the configured Artifactory repository; nothing else can be requested.
4. Nothing is installed while the computer's bench is in use, or due to be used before the install would end.
5. Every request keeps who asked, when, the outcome, and the reason when it failed.
6. Lab Mango shows the software installed on each computer and when that was last reported.
7. The computer stays "online" during a long install.
8. A computer gets the Artifactory token only together with a job it is about to run. The token is never sent to a browser,
   written to a computer's disk, logged or put on a command line.

**Not in scope:** who may publish to Artifactory (S5), Linux and macOS, automatic reboots, updating the agent itself, building or publishing packages,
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
    B->>R: Read packages and versions (scheduled)
    O->>W: Install package X 2.1 on PC-014
    W->>B: POST /api/labs/software-jobs
    B-->>W: 202, job queued
    loop about every minute
        A->>B: Claim the next job (signed)
    end
    Note over B: Checks bench in use, version still listed, agent ready
    B-->>A: Package id, version, action, claim token, Artifactory token
    A->>R: Download the package and its dependencies
    Note over A: choco install from the downloaded folder only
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
a reserved booking that starts within the time limit of an install. The job stays queued and the web app says why it waits
(`bench_in_use`, `bench_booked_soon`, `agent_offline`, `agent_not_ready`).

A booking made after the start is not blocked: the tray application tells the person that software is being installed.
An operator who needs certainty schedules a downtime window first. Installing during downtime is allowed.

### Optional: approved tool list

Off by default, and not needed for the first release. One backend setting, `SOFTWARE_APPROVED_LIST_ENABLED`, switches it on:

| Setting | Lab operators can install |
|---|---|
| Off (default) | Every package in the repository |
| On | Only packages marked as approved |

- The list is a mark on the packages read from Artifactory, not a second list to keep up to date. A new package starts as
  not approved. Approval covers the package, with all its versions.
- The backend checks it when a job is requested and again when the agent claims it. A queued job whose package is no
  longer approved becomes `failed` with `package_not_approved`.
- Removing software is always allowed, and nothing is uninstalled because a package is not approved.
- Mark the tools in use **before** switching it on. With an empty list nothing can be installed.
- It adds `is_approved`, `approved_by` and `approved_at` to `SoftwarePackage`, and the routes
  `POST /software-packages/{id}/actions/approve` and `.../actions/withdraw-approval`. Both set a target state, so
  repeating them changes nothing. The Software packages screen gets the matching switch and filter.
- Who may change the list is decision Q4.

## 4. Ownership

| Piece | Owner | Uses |
|---|---|---|
| Packages, jobs, installed software | new feature `core/labs/features/software` with models in `core/labs/models/software` | `equipment.public` (computer, bench), a **new** `bench_bookings.public` query "is this bench free until", notifications |
| Signed agent routes | `core/agents/api/software.py` | `software.public` only, as `license_checks.py` does |
| Reading packages and versions from Artifactory | adapter behind a port in `software/contracts.py`, resolved by `config` | Artifactory NuGet API, read-only |
| Address and token of the repository | `SOFTWARE_ARTIFACTORY_URL`, `SOFTWARE_ARTIFACTORY_TOKEN` (server) and `SOFTWARE_ARTIFACTORY_COMPUTER_TOKEN` (all computers; it may be the same token). Without them the sync is off and the Software packages screen says so. An expired or refused token keeps the last list, shows its age and alerts the lab administrators | |
| Running Chocolatey | `agent/src/core/software/` (no Qt) | |
| Screens | `beauty/src/features/lab-equipment/software` | |

`software` does not import `core.agents`; the agents app calls `software.public`, so there is no cycle.

## 5. Data model

| Model | Main fields | Rules in PostgreSQL |
|---|---|---|
| `SoftwarePackage` | `package_id`, `name`, `description`, `is_listed`, `first_seen_at`, `last_seen_at` | Unique `lower(package_id)`; format check |
| `SoftwareRelease` | `package`, `version`, `sha512`, `dependencies`, `is_listed`, `first_seen_at`, `last_seen_at` | Unique (`package`, `version`) |
| `SoftwareJob` | `computing`, `package`, `action` (`install`, `uninstall`), `version`, `status`, `requested_by`, `retry_of`, `expires_at`, `claim_token`, `lease_until`, `claimed_at`, `finished_at`, `progress`, `exit_code`, `requires_reboot`, `error_code`, `error_message`, `log_tail` | One open job per (`computing`, `package`); one running job per `computing`; `install` has a version; final states have `finished_at`; running has a claim token |
| `InstalledSoftware` | `computing`, `package_id`, `version`, `package` (nullable), `first_seen_at`, `last_seen_at` | Unique (`computing`, `lower(package_id)`) |
| `ComputingSoftwareState` | `computing`, `sequence`, `reported_at`, `is_ready`, `not_ready_reason` | One row per computer |

- One action `install` covers install, upgrade and downgrade: the operator picks the version the computer should have.
  The web app compares it with the installed version and asks for confirmation of a downgrade.
- `SoftwarePackage` and `SoftwareRelease` are a copy of the repository, written only by the sync. A package or version that
  disappears is marked not listed and can then only be uninstalled. A failed or empty answer changes nothing.
- `InstalledSoftware` lists Chocolatey packages, also those from elsewhere. It is not a list of every Windows program.
- `log_tail` keeps the last 64 KiB with credentials removed, for 30 days. The job itself is kept (decision Q2).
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
| Package sync | Two workers | `update_or_create` on the unique key | No effect |

Lock order: bench, then job, then software state. The existing `claim_leased_record` is not used for jobs: it hands an
expired lease to the next worker, and an install must not run again by itself.

## 6. API contract

All routes are new, so nothing breaks.

### Web app (`/api/labs`)

| Route | Meaning | Who |
|---|---|---|
| `GET /software-packages`, `GET /software-packages/{id}` | Packages in the repository with their newest version | Lab operator |
| `GET /software-packages/{id}/releases` | Versions that can be installed | Lab operator |
| `GET /installed-software?computing_id=` | What is installed, and when it was reported | Lab operator |
| `GET /software-jobs`, `GET /software-jobs/{id}` | Requests and their outcome | Lab operator |
| `POST /software-jobs` | Request one action on one computer; `202` with `Location` | Lab operator |
| `POST /software-jobs/{id}/actions/cancel` | Cancel a queued job | Lab operator |

### Agent (`/agent`, signed; capability `software_jobs`)

| Route | Meaning |
|---|---|
| `POST /agent/software-jobs/actions/claim` | The next job for this computer, or `null`. An install includes the packages to download (id, version, SHA-512) and the Artifactory token; sent with `Cache-Control: no-store` |
| `POST /agent/software-jobs/{id}/actions/report` | Progress (extends the lease) or outcome, with the claim token |
| `POST /agent/software-inventory/actions/report` | Complete snapshot: packages, versions, whether installs are possible |

### Standards preflight: what blocks the work

`docs/api/mechanisms.md` says a **missing** shared mechanism is built first, never inside a feature.

| Rule | Needed for | Status |
|---|---|---|
| RW-6, WRT-8 `Idempotency-Key` | `POST /software-jobs` | missing |
| VAL-6 relation ids that match nothing | `computing_id`, `package_id` | missing |
| COL-9 cursor pagination | `GET /software-jobs` above about 10,000 rows | missing; page numbers suffice at first |

The first two are needed for phase 3. Each is its own change in `core/common`, or a gap the owner accepts (Q3). The full
rule table per operation belongs in the implementation brief.

## 7. Authorization

- Requesting and canceling: `lab_operations.manage`, which is exactly "lab operators" (S1). The permission registry asks
  to reuse a permission when the same people need the action, so no new one is added for this.
- The policy admits **users only**. The usual `LAB_OPERATIONS_ACCESS` also admits the shared API key
  (`core/labs/features/base/access.py`), and an API key must never be able to install software.
- Agents see and report only jobs of their own computer, taken from the signature and never from the body. A job of
  another computer is `404`.

## 8. Security

Chocolatey packages run their own scripts as LocalSystem, so a package in the repository has full control of the computer
it is installed on. Lab Mango trusts the repository as it is (S4, S5: accepted by the owner). The guards below protect
the way from the operator to the computer.

| Risk | Guard |
|---|---|
| Package from the public Chocolatey site | `choco` gets one source only: the folder with the files downloaded for this job. Package dependencies must be in the repository too |
| A stolen or misused Lab Mango account | Users only, only packages from the repository, notification and permanent record per job |
| A tampered or replaced backend | Source, allowed actions and argument format are fixed on the agent. The Artifactory address comes from the administrator's `settings.toml`, never from the backend, and the token is sent to that address only |
| Argument injection | Package id `^[A-Za-z0-9][A-Za-z0-9._-]{0,99}$` and a strict version format, checked by backend **and** agent; fixed argument list; no shell |
| Install parameters used to run something | None in the job. Install folder and log file, which Pacman passed to every package, come from the administrator's `settings.toml` |
| Someone listening in between | No installs unless TLS is verified for the backend **and** Artifactory uses HTTPS (`not_ready_reason: tls_not_verified`) |
| A local user takes over the service | P1 and P2 fixed; the agent folder, its state and `settings.toml` writable by administrators only, checked at every start, otherwise installs stay off |
| Leak of the server's token | `SOFTWARE_ARTIFACTORY_TOKEN` is an environment secret like `URS_ACCESS_TOKEN`: read-only, limited to the one repository, sent only to `SOFTWARE_ARTIFACTORY_URL` over verified HTTPS and not on redirects, never stored in the database, shown or logged |
| Leak of the computers' token | Delivered only in the answer to a signed claim, over verified TLS, to an active agent with a job to install. Kept in memory and dropped when the download ends. Read-only and limited to the one repository. **Remaining risk:** an administrator of any one computer could still capture it, and it is the same for all. Then it is replaced once, on the server |

The agent also refuses the packages `labmango` and `chocolatey`: replacing the agent stops the service that is doing
the install. Agent updates keep their existing path.

## 9. Agent behavior

- **Only the service installs.** The tray application shows "software is being installed" and nothing else.
- **A separate worker** runs `choco`, so heartbeats continue (P5). One job at a time.
- **The agent downloads, `choco` installs.** The agent downloads the package and its dependencies with the token, checks
  each SHA-512, and runs `choco` with that folder as the only source. The folder is writable by administrators only and is
  deleted afterwards. The token is not stored with `choco source add`: that puts it on a command line and leaves it on
  every computer.
- **A new token needs no visit to the computers.** Change it on the server; the next job uses it. If Artifactory refuses
  it, the job is `failed` with `repository_access_denied` and the lab administrators are alerted.
- **Packages that download their own installer** from Artifactory get no token and fail if a login is required. Such
  packages must contain the installer. Phase 0 checks the packages in use.
- **Journal before start.** The claim, without the token, is written to disk first. After a crash or restart the agent
  reports `interrupted` and a fresh snapshot. It does not run the job again.
- **Stopping the service** during an install waits for it as long as Windows allows and never kills the installer.
- **Outcome from exit codes:** `0` succeeded; `1641` and `3010` succeeded and reboot required; `350` failed with
  `reboot_pending`; anything else failed. Text in the output never decides the outcome.
- **Time limit** of 45 minutes (one setting for all packages), passed to `choco` as well. Afterwards the job is `failed` with `timeout`.
- **Snapshot** after each job, at start and every 6 hours.
- **Chocolatey is installed when it is missing**, as Pacman does today. The Chocolatey MSI is part of the agent's own
  package, so nothing is downloaded for it. When the service starts and finds no `choco.exe`, it checks the MSI's
  signature and SHA-256, runs `msiexec /i ... /qn /norestart` once and writes a log. `%TEMP%` for this step is a new
  folder that only administrators can write to, because the MSI may unpack `Install-Chocolatey.ps1` there and leave it
  to be run as a second step. If `choco.exe` is still missing, the computer reports `chocolatey_missing` and does not try
  again until the service restarts. An existing Chocolatey is left as it is. Not verified on Windows yet.
- **Not ready** instead of failing later: `chocolatey_missing`, `source_not_configured`, `tls_not_verified`,
  `unsafe_permissions`, `not_a_service`. The web app shows the reason and disables Install.

### What is reused from Pacman

| Pacman file | Use |
|---|---|
| `choco_service.py` | Finding `choco.exe`, running it without a window, streaming, reading `--limit-output`. With the fixes below |
| `package_installer_thread.py` | Reading the download percentage. Qt removed |
| `package_loader_thread.py` | The rule "installed but no longer in the repository: uninstall only" |
| `choco_ctrl.py`, `repo_setup_thread.py` | Replaced by the web app and by configuration |
| `choco_install_thread.py` | The two steps (MSI, then its script when needed) are reused. Not the way it finds the script: it runs the newest match in the shared `%TEMP%` as administrator |

Not carried over: sorting versions as text (`9.0.0` above `10.0.0`), treating `3010` as a failure, `choco source set`
(not a documented command), listing packages from every source after a refresh, and the password as a `choco` argument.

## 10. Web app

| Where | What |
|---|---|
| Computing equipment → computer → **Software** | Installed packages, newer version available, Install, Change version, Remove, job in progress, last report |
| Computing equipment → **Software jobs** | All jobs with status, reason for waiting, who, when, output; cancel, try again |
| **Software packages** | Packages and versions from Artifactory, read-only, with the time of the last sync |
| Service desk ticket of type "Software installation" | Later: open the install form from the ticket |

The backend sends the allowed actions and waiting reasons; the browser does not work them out.

## 11. Delivery

| Phase | Content | Done when |
|---|---|---|
| 0. Prove it | On one real lab computer: the service as LocalSystem reads its key, downloads one test package from Artifactory with a token, installs, upgrades and removes it, and a package that needs a reboot. Script: `scripts/software_install_check.ps1` in the agent repository. No product code | Written result per step. **If this fails, the design changes** |
| 1. Make the agent safe | P1 to P5; install Chocolatey when missing; roll out service mode | Tray application and service run side by side with correct activity; a standard user cannot change the service's files |
| 2. See | Models, snapshot route, Software tab, read-only | Installed software is shown for every computer that has the service |
| 3. Install | Package sync, jobs, agent worker, notifications; one computer at a time | All criteria of section 1 pass on two pilot benches |
| 4. Remove Pacman | See below | No Pacman left, its account revoked |
| 5. Later | Approved tool list when needed (S6), tool profiles, several computers at once, service desk link | Separate approval |

**Switching off:** a setting stops giving out jobs at once; running installs finish. The agent has its own setting in
the administrator's file, off by default, so each computer is switched on deliberately. Older agents do not know the
capability and keep working; an older backend does not advertise it.

### Removing Pacman

Only after phase 3 has run on the pilot benches, so nobody is left without a way to install software.

1. Point Lab Mango at the Artifactory repository that Pacman uses and compare both package lists.
2. Export Pacman's tool profiles from the service gateway if phase 5 will use them.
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
| 3 | Package or version not in the repository, one removed after the request, failed or empty sync, expired token, malformed id and version, on backend and agent |
| 4 | Claim against booking in progress, starting soon, and created at the same moment (two transactions) |
| 5 | Every final state; late report after `agent_lost`; two claims at once; cancel against claim |
| 6 | Older, repeated and empty snapshots |
| 7 | Heartbeats continue during a long fake install |
| 8 | No token without a job, for a removal, or for a revoked agent; search for the token in files, journal, arguments, logs, `log_tail` and API responses |

Query budgets: the job list and the installed-software list each stay constant in queries for any page size, at most
100 rows per page. Watch: jobs queued longer than a day, failure rate per package, `agent_lost`, computers not ready by
reason, age of the last package sync.

## 13. Decisions needed

| # | Question | Recommendation |
|---|---|---|
| Q1 | Do Lab Mango and Artifactory use HTTPS with a trusted certificate? | **Answered 2026-12-30:** yes, both open in the browser without a warning (checked by the owner). Phase 0 still checks the agent itself: it uses its own list of public CAs, not the one of Windows, so a company CA needs `tls.ca_bundle` or `enroll --ca-bundle`, and no computer may be enrolled with `--insecure` |
| Q2 | How long are jobs kept? | Without limit; the output for 30 days |
| Q3 | Missing API mechanisms (section 6) | Build `Idempotency-Key` and relation-id checks first, as separate changes |
| Q4 | Who may change the approved tool list, once it is used? | Lab Administrators, with a new permission `software_package.manage`. If lab operators can change it, it is a reminder and not a restriction |

## 14. Alternatives considered

| Alternative | Why not |
|---|---|
| Copy Pacman into the tray application | Has administrator rights only when an administrator is signed in, and contradicts S2 |
| Backend connects to computers (WinRM, PowerShell remoting) | Needs administrator credentials for every computer on the server and an open inbound port |
| Backend sends a command line to run | Any flaw in the backend becomes full control of every computer |
| Chocolatey for Business, Intune or SCCM | Fits if the company already runs one; licenses and a second system without benches and bookings. Not evaluated further |
| A separate installer service next to the agent | Smaller privileged part, but a second enrollment, update and health path. Reconsider if phase 0 shows that the agent cannot be made safe |
