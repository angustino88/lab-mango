"""Read-side selectors of the software feature."""

from __future__ import annotations

from collections.abc import Sequence

from django.conf import settings
from django.db import models
from django.db.models import Prefetch, Q, QuerySet
from django.db.models.functions import Lower

from core.agents.models import (
    AgentIdentity,
    AgentSoftware,
    SoftwareCatalogState,
    SoftwarePackage,
    SoftwareRelease,
)
from core.common.domain.errors import InvalidQuery, NotFound

from .contracts import (
    PROTECTED_PACKAGES,
    AgentSoftwareOverview,
    CatalogStatus,
    InstalledPackage,
    PackageOnComputer,
)
from .exceptions import SoftwarePackageNotFound
from .versions import NuGetVersion


class PackagePresence(models.TextChoices):
    """Which packages to list, compared with the chosen computers; never persisted."""

    INSTALLED = "installed", "Installed"  # on at least one of them
    NOT_INSTALLED = "not_installed", "Not installed"  # missing on at least one
    UPDATE_AVAILABLE = "update_available", "Update available"  # older on at least one


def list_software_packages(*, search: str = "") -> QuerySet[SoftwarePackage]:
    """Packages of the repository that can be installed, by name."""
    packages = SoftwarePackage.objects.filter(is_listed=True).annotate(name_key=Lower("name"))
    packages = packages.exclude(name_key__in=PROTECTED_PACKAGES)
    if search:
        packages = packages.filter(Q(name__icontains=search) | Q(title__icontains=search))
    return packages.order_by("name_key", "pk")


class ComparedPackages:
    """A list of packages for the paginator. Each package it gives out carries ``computers``: who has it."""

    ordered = True

    def __init__(self, packages: QuerySet[SoftwarePackage], versions: dict[int, dict[str, str]]) -> None:
        self._packages = packages
        self._versions = versions

    def count(self) -> int:
        return self._packages.count()

    def __getitem__(self, page: slice) -> list[SoftwarePackage]:
        packages = list(self._packages[page])
        for package in packages:
            name = package.name.lower()
            package.computers = [  # type: ignore[attr-defined]
                PackageOnComputer(agent_id, found[name], _is_older(found[name], package.latest_version))
                for agent_id, found in self._versions.items()
                if name in found
            ]
        return packages


def compare_software_packages(
    *, agent_ids: Sequence[int] = (), presence: str = "", search: str = ""
) -> ComparedPackages:
    """The package list compared with what the chosen computers have, optionally narrowed by it.

    One query for the reports and one to find updates, whatever the page; both bounded by the reports.
    """
    if presence and not agent_ids:
        raise InvalidQuery(details={"presence": "Needs agent_ids."})
    packages = list_software_packages(search=search)
    versions = _versions_by_agent(agent_ids) if agent_ids else {}
    names = {name for found in versions.values() for name in found}
    if presence == PackagePresence.INSTALLED:
        packages = packages.filter(name_key__in=names)
    elif presence == PackagePresence.NOT_INSTALLED:
        everywhere = set.intersection(*(set(versions.get(agent_id, {})) for agent_id in agent_ids))
        packages = packages.exclude(name_key__in=everywhere)
    elif presence == PackagePresence.UPDATE_AVAILABLE:
        latest = packages.filter(name_key__in=names).order_by().values_list("pk", "name_key", "latest_version")
        packages = packages.filter(
            pk__in=[
                pk
                for pk, name, version in latest
                if any(name in found and _is_older(found[name], version) for found in versions.values())
            ]
        )
    return ComparedPackages(packages, versions)


def _versions_by_agent(agent_ids: Sequence[int]) -> dict[int, dict[str, str]]:
    reports = AgentSoftware.objects.filter(agent_id__in=agent_ids).order_by("agent_id")
    return {report.agent_id: {item["name"].lower(): item["version"] for item in report.packages} for report in reports}


def list_software_computers(*, agent_ids: Sequence[int] = (), search: str = "") -> QuerySet[AgentIdentity]:
    """Computers with an active agent, by name, each with its last software report (without the packages)."""
    agents = AgentIdentity.objects.filter(state=AgentIdentity.State.ACTIVE)
    if agent_ids:
        agents = agents.filter(pk__in=agent_ids)
    if search:
        agents = agents.filter(Q(equipment__name__icontains=search) | Q(equipment__sku__icontains=search))
    return agents.select_related("equipment", "software").defer("software__packages").order_by("equipment__name", "pk")


def get_software_package(package_id: int) -> SoftwarePackage:
    """One package with its listed ``versions``, newest first."""
    listed = Prefetch("releases", queryset=SoftwareRelease.objects.filter(is_listed=True), to_attr="listed_releases")
    package = list_software_packages().filter(pk=package_id).prefetch_related(listed).first()
    if package is None:
        raise SoftwarePackageNotFound()
    package.versions = sorted(  # type: ignore[attr-defined]
        package.listed_releases, key=lambda release: NuGetVersion.parse(release.version), reverse=True
    )
    return package


def catalog_status() -> CatalogStatus:
    state = SoftwareCatalogState.objects.filter(pk=SoftwareCatalogState.SINGLETON_ID).first()
    return CatalogStatus(
        is_configured=bool(settings.SOFTWARE_ARTIFACTORY_URL and settings.SOFTWARE_ARTIFACTORY_TOKEN),
        synced_at=state.synced_at if state else None,
        error_code=state.error_code if state else "",
    )


def get_agent_software(agent_id: int) -> AgentSoftwareOverview:
    """What is installed on one computer, compared with the repository. Four queries, whatever the list size."""
    if not AgentIdentity.objects.filter(pk=agent_id).exists():
        raise NotFound("No such agent.")
    report = AgentSoftware.objects.filter(agent_id=agent_id).first()
    installed = report.packages if report else []
    names = {item["name"].lower() for item in installed}
    offered = {
        package.name.lower(): package
        for package in SoftwarePackage.objects.filter(is_listed=True)
        .annotate(name_key=Lower("name"))
        .filter(name_key__in=names)
    }
    return AgentSoftwareOverview(
        reported_at=report.reported_at if report else None,
        chocolatey_version=report.chocolatey_version if report else "",
        not_ready_reason=(report.not_ready_reason or None) if report else None,
        packages=tuple(_installed(item, offered.get(item["name"].lower())) for item in installed),
        catalog=catalog_status(),
    )


def _installed(item: dict[str, str], offered: SoftwarePackage | None) -> InstalledPackage:
    latest = offered.latest_version if offered else ""
    is_protected = item["name"].lower() in PROTECTED_PACKAGES
    return InstalledPackage(
        package_id=offered.pk if offered and not is_protected else None,
        name=item["name"],
        title=offered.title if offered else "",
        version=item["version"],
        latest_version=latest or None,
        has_update=bool(latest) and _is_older(item["version"], latest),
        is_protected=is_protected,
    )


def _is_older(installed: str, latest: str) -> bool:
    try:
        return NuGetVersion.parse(installed) < NuGetVersion.parse(latest)
    except ValueError:
        return False


__all__ = [
    "ComparedPackages",
    "PackagePresence",
    "catalog_status",
    "compare_software_packages",
    "get_agent_software",
    "get_software_package",
    "list_software_computers",
    "list_software_packages",
]
