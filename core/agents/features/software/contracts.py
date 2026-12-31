"""Frozen types of the software feature."""

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime
from typing import Any
from uuid import UUID

MAX_FILES = 50  # one installation: the package and its dependencies
MAX_COMPARED_COMPUTERS = 50  # computers whose software one page of the package list is compared with
MAX_COMPARED_PACKAGES = 20  # as many as one batch can change
MAX_REPORTED_PACKAGES = 1000  # with the longest names this still fits the 256 KiB an agent may send

# Never installed or removed through Lab Mango: both would stop the agent in the middle of the work. The agent
# refuses them too.
PROTECTED_PACKAGES = frozenset({"labmango", "chocolatey"})


@dataclass(frozen=True, slots=True)
class PackageFile:
    """One package file an installation needs, as it is signed into the command."""

    name: str
    version: str
    sha512: str

    def as_params(self) -> dict[str, str]:
        return {"name": self.name, "version": self.version, "sha512": self.sha512}


@dataclass(frozen=True, slots=True)
class DownloadAccess:
    """How one computer may fetch the files of one installation. Holds a credential: never store or log it."""

    feed_url: str
    authorization: str
    files: tuple[dict[str, str], ...]  # name, version, url


@dataclass(frozen=True, slots=True)
class ReportedPackage:
    name: str
    version: str


@dataclass(frozen=True, slots=True)
class RecordAgentSoftwareInput:
    packages: tuple[ReportedPackage, ...]
    chocolatey_version: str = ""
    not_ready_reason: str = ""


@dataclass(frozen=True, slots=True)
class CatalogStatus:
    is_configured: bool
    synced_at: datetime | None
    error_code: str


@dataclass(frozen=True, slots=True)
class InstalledPackage:
    package_id: int | None  # to read its versions; None when the repository does not offer it
    name: str
    title: str
    version: str
    latest_version: str | None  # None: not in the repository
    has_update: bool
    is_protected: bool


@dataclass(frozen=True, slots=True)
class PackageRule:
    """A rule in force for a package (``software_rules``), as the package list names it."""

    id: UUID
    version: str  # empty: always the newest
    scope: str
    is_paused: bool


@dataclass(frozen=True, slots=True)
class LabSoftware:
    """What all computers with an active agent have, compared with what they should have."""

    package_count: int
    installed_package_count: int
    outdated_package_count: int
    installation_count: int
    outdated_installation_count: int
    outdated_computer_count: int
    most_outdated: tuple[tuple[Any, int], ...]  # package and on how many computers


@dataclass(frozen=True, slots=True)
class PackageOnComputer:
    agent_id: int
    version: str
    has_update: bool


@dataclass(frozen=True, slots=True)
class AgentSoftwareOverview:
    reported_at: datetime | None
    chocolatey_version: str
    not_ready_reason: str | None
    packages: tuple[InstalledPackage, ...]
    catalog: CatalogStatus


@dataclass(frozen=True, slots=True)
class OfferedPackage:
    """A package of the repository as the repository spells it, and its newest stable release if it has one."""

    name: str
    title: str
    newest_version: str = ""
    offered_since: datetime | None = None  # when this catalog first had that release


@dataclass(frozen=True, slots=True)
class SoftwareReport:
    """What an agent last said about some packages: lowercase name to version, only those that are installed."""

    reported_at: datetime
    is_ready: bool
    versions: Mapping[str, str]


__all__ = [
    "MAX_COMPARED_COMPUTERS",
    "MAX_COMPARED_PACKAGES",
    "MAX_FILES",
    "MAX_REPORTED_PACKAGES",
    "PROTECTED_PACKAGES",
    "AgentSoftwareOverview",
    "CatalogStatus",
    "DownloadAccess",
    "InstalledPackage",
    "LabSoftware",
    "OfferedPackage",
    "PackageFile",
    "PackageOnComputer",
    "PackageRule",
    "RecordAgentSoftwareInput",
    "ReportedPackage",
    "SoftwareReport",
]
