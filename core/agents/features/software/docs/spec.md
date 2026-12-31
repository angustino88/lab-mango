# Software: what lab computers can install and what they have

**Status:** implemented; not yet tried on a real Windows computer. Design, owner decisions S1 to S7 and risks:
`docs/proposals/software-installation.md`. Installing and removing are agent commands; their status machine, signature
and rules are in [the command spec](../../commands/docs/spec.md).

A lab operator opens a computer's **Software** panel, picks a package and a version from Artifactory, and the agent on
that computer installs it with Chocolatey as the Windows service. Nothing can be requested from the computer itself.
Several packages or computers at once: [software jobs](../../software_jobs/docs/spec.md). Automatic updates:
[software rules](../../software_rules/docs/spec.md).

## Models (`core/agents/models/software.py`)

| Model | Meaning |
|---|---|
| `SoftwarePackage`, `SoftwareRelease` | Copy of the repository, written only by the sync. What disappears stays, `is_listed=False` |
| `SoftwareCatalogState` | One row: last complete sync, last attempt, why it failed. Its lock serializes syncs |
| `AgentSoftware` | Latest report of one agent: installed Chocolatey packages, Chocolatey version, why it cannot install |

## Rules

| Rule | Where |
|---|---|
| The list is read with a read-only token over HTTPS; a redirect is refused; a failed or empty read keeps the last list | `core/infrastructure/nuget`, `application/sync_catalog.py` |
| Names and versions that could be an option, a path or a command are skipped by the sync, refused by the API (422) and refused again by the agent | `versions.py` |
| Versions are compared by NuGet rules | `versions.py` |
| An installation carries the package and its dependencies, each with its SHA-512. Dependencies: the newest listed version that every range allows; one the repository lacks, or has only in an older version, is left out if the computer already has a fitting version | `application/resolve_install.py` |
| A release without a SHA-512 or a usable address cannot be installed (`is_installable: false`) | same |
| A file address must be below `SOFTWARE_ARTIFACTORY_URL`: the address is not signed, so this keeps a changed database row from leading a computer to another server. Checked when the list is read, when an address is handed out, and by the agent | `core.infrastructure.nuget.is_inside` |
| `labmango` and `chocolatey` cannot be installed or removed: that would stop the agent in the middle of the work | `contracts.PROTECTED_PACKAGES`, also in the agent |
| A computer that never reported, or reported why it is not ready, gets no software command (`409 software_not_ready`) | `application/resolve_install.py` |
| Without `SOFTWARE_ARTIFACTORY_URL` and `SOFTWARE_ARTIFACTORY_TOKEN` installing is `503 feature_unavailable`; removing still works | same |
| The computers' token is given only to the agent that has acknowledged an unfinished installation; never stored, logged or shown to an operator | `commands.application.authorize_package_download` |

## API

| Route | Who | Meaning |
|---|---|---|
| `GET /api/software-packages?q=&agent_ids=&presence=` | `agent.manage` | Packages that can be installed, by name. With `agent_ids` (at most 50) each says on which of these computers it is; `presence` keeps `installed`, `not_installed` or `update_available`, compared with these computers or, without `agent_ids`, with all. Each also says on how many computers of the lab it is, on how many it is older than it should be, and which rules it has |
| `GET /api/software-computers?q=&agent_ids=&availability=&package_ids=&is_outdated=` | `agent.manage` | Computers with an active agent, their last report, whether they can be changed now (`ready`, `offline`, `not_ready`), the end of a booking in progress, how much of their software is out of date, and which version of `package_ids` (at most 20) they have |
| `GET /api/software-catalog` | `agent.manage` | How fresh the package list is, and why the last read failed |
| `GET /api/software-packages/{id}` | `agent.manage` | One package with its versions, newest first |
| `GET /api/agents/{agent_id}/software` | `agent.manage` | Installed packages compared with the repository, readiness, state of the catalog |
| `POST /api/agents/{agent_id}/commands` | `agent.manage` | `install_software` `{package_name, version}` (also upgrades and downgrades), `remove_software` `{package_name}` |
| `GET /api/agent-commands?action=&status=&agent_id=` | `agent.manage` | Commands of all computers |
| `PUT /agent/software` | enrolled agent key | Complete report; replaces the last one |
| `POST /agent/commands/{command_id}/actions/authorize-download` | enrolled agent key | Feed address, file addresses and `Authorization` value for an acknowledged installation; `no-store` |

`agent.manage` is held by Lab Coordinators and Lab Administrators, the lab operators of decision S1. An API key never
passes.

## Out of date

A package on a computer is out of date when it is older than the newest version that can be installed. When a rule keeps the
package at another version there, that version counts instead: first the rule that names the computer, then the rule for
all (`lab.py`). Software that is not in the repository is never out of date. The numbers count computers with an active
agent, also when they are offline, by their last report.

## Background work

`agents.software.sync_catalog`, every 15 minutes. `error_code` of the last attempt: `not_https`, `access_denied`,
`not_found`, `unreachable`, `bad_response`, `too_large`, `empty_catalog`.

## Known limits

- The feed is read page by page, ordered by package name. A package published while it is read can be missed until the
  next sync.
- The download address comes from the feed. If Artifactory names its files under another host or path than
  `SOFTWARE_ARTIFACTORY_URL`, the sync fails with `bad_response`; set the address Artifactory itself uses.
- The SHA-512 values are signed when an installation is requested. Whoever can write to the database before that can
  still choose another file, but only one that is in the repository.
- Without `SOFTWARE_ARTIFACTORY_COMPUTER_TOKEN` the computers get the server's own token. Use a separate one, so that
  it can be replaced alone. An administrator of a lab computer can read it while an installation runs.
- Some packages install into folders users can write, such as `C:\tools`. Their uninstaller then runs a file users can
  change; do not publish such packages.
- A user who creates `C:\ProgramData\chocolatey` before Chocolatey is installed blocks installations there
  (`unsafe_permissions`) until an administrator deletes the folder.
- The approved tool list (S6) and messages about finished jobs are not built.
