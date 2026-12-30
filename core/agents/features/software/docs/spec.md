# Software: what lab computers can install and what they have

**Status:** implemented; not yet tried on a real Windows computer. Design, owner decisions S1 to S7 and risks:
`docs/proposals/software-installation.md`. Installing and removing are agent commands; their status machine, signature
and rules are in [the command spec](../../commands/docs/spec.md).

A lab operator opens a computer's **Software** panel, picks a package and a version from Artifactory, and the agent on
that computer installs it with Chocolatey as the Windows service. Nothing can be requested from the computer itself.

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
| An installation carries the package and its dependencies, each with its SHA-512. Dependencies: the newest listed version that every range allows; one the repository lacks is accepted only if the computer already has a fitting version | `application/resolve_install.py` |
| A release without a SHA-512 cannot be installed (`is_installable: false`) | same |
| `labmango` and `chocolatey` cannot be installed or removed: that would stop the agent in the middle of the work | `contracts.PROTECTED_PACKAGES`, also in the agent |
| A computer that never reported, or reported why it is not ready, gets no software command (`409 software_not_ready`) | `application/resolve_install.py` |
| Without `SOFTWARE_ARTIFACTORY_URL` and `SOFTWARE_ARTIFACTORY_TOKEN` installing is `503 feature_unavailable`; removing still works | same |
| The computers' token is given only to the agent that has acknowledged an unfinished installation; never stored, logged or shown to an operator | `commands.application.authorize_package_download` |

## API

| Route | Who | Meaning |
|---|---|---|
| `GET /api/software-packages?q=` | `agent.manage` | Packages that can be installed, by name |
| `GET /api/software-packages/{id}` | `agent.manage` | One package with its versions, newest first |
| `GET /api/agents/{agent_id}/software` | `agent.manage` | Installed packages compared with the repository, readiness, state of the catalog |
| `POST /api/agents/{agent_id}/commands` | `agent.manage` | `install_software` `{package_name, version}` (also upgrades and downgrades), `remove_software` `{package_name}` |
| `GET /api/agent-commands?action=&status=&agent_id=` | `agent.manage` | Commands of all computers |
| `PUT /agent/software` | enrolled agent key | Complete report; replaces the last one |
| `POST /agent/commands/{command_id}/actions/authorize-download` | enrolled agent key | Feed address, file addresses and `Authorization` value for an acknowledged installation; `no-store` |

`agent.manage` is held by Lab Coordinators and Lab Administrators, the lab operators of decision S1. An API key never
passes.

## Background work

`agents.software.sync_catalog`, every 15 minutes. `error_code` of the last attempt: `not_https`, `access_denied`,
`not_found`, `unreachable`, `bad_response`, `too_large`, `empty_catalog`.

## Known limits

- The feed is read page by page, ordered by package name. A package published while it is read can be missed until the
  next sync.
- The download address comes from the feed. If Artifactory answers with another host name than the configured one, the
  agent does not send it the token and the download fails.
- The approved tool list (S6) and messages about finished jobs are not built.
