"""Read-side selectors of the software feature."""

from __future__ import annotations

import json
from collections.abc import Collection, Sequence
from datetime import datetime
from typing import Any

from django.conf import settings
from django.db import models
from django.db.models import Prefetch, Q, QuerySet
from django.db.models.functions import Lower
from django.utils import timezone

from core.agents.models import (
    AgentIdentity,
    AgentSoftware,
    SoftwareCatalogState,
    SoftwarePackage,
    SoftwareRelease,
)
from core.agents.queries import online_since
from core.common.domain.errors import NotFound
from core.labs.features.bench_bookings.public import bookings_in_progress

from .contracts import (
    PROTECTED_PACKAGES,
    AgentSoftwareOverview,
    CatalogStatus,
    InstalledPackage,
    LabSoftware,
    OfferedPackage,
    PackageOnComputer,
    SoftwareReport,
)
from .exceptions import SoftwarePackageNotFound
from .lab import LabReports, PackageNumbers, lab_software
from .versions import NuGetVersion, is_older, is_package_name


class PackagePresence(models.TextChoices):
    """Which packages to list, compared with the chosen computers or with all; never persisted."""

    INSTALLED = "installed", "Installed"  # on at least one of them
    NOT_INSTALLED = "not_installed", "Not installed"  # missing on at least one; without chosen ones: on every one
    UPDATE_AVAILABLE = "update_available", "Update available"  # older on at least one


def list_software_packages(*, search: str = "") -> QuerySet[SoftwarePackage]:
    """Packages of the repository that can be installed, by name."""
    packages = SoftwarePackage.objects.filter(is_listed=True).annotate(name_key=Lower("name"))
    packages = packages.exclude(name_key__in=PROTECTED_PACKAGES)
    if search:
        packages = packages.filter(Q(name__icontains=search) | Q(title__icontains=search))
    return packages.order_by("name_key", "pk")


class SoftwareAvailability(models.TextChoices):
    """Whether a computer can be given software now; never persisted."""

    READY = "ready", "Ready"
    OFFLINE = "offline", "Offline"  # its service was not seen lately; it gets the software when it is back
    NOT_READY = "not_ready", "Not ready"


class ComparedPackages:
    """A list of packages for the paginator. Each package it gives out carries ``computers`` (which of the chosen
    ones have it), and for the whole lab ``installed_count``, ``outdated_count`` and ``rules``."""

    ordered = True

    def __init__(
        self,
        packages: QuerySet[SoftwarePackage],
        versions: dict[int, dict[str, str]],
        reports: LabReports | None = None,
    ) -> None:
        self._packages = packages
        self._versions = versions
        self._reports = reports

    def count(self) -> int:
        return self._packages.count()

    def __getitem__(self, page: slice) -> list[SoftwarePackage]:
        packages = list(self._packages[page])
        reports = self._reports or LabReports({item.name.lower(): item.latest_version for item in packages})
        for package in packages:
            name = package.name.lower()
            numbers = reports.by_package[name]
            package.installed_count, package.outdated_count = numbers.installed, numbers.outdated  # type: ignore[attr-defined]
            package.rules = reports.rules.get(name, [])  # type: ignore[attr-defined]
            package.computers = [  # type: ignore[attr-defined]
                PackageOnComputer(agent_id, found[name], is_older(found[name], package.latest_version))
                for agent_id, found in self._versions.items()
                if name in found
            ]
        return packages


def compare_software_packages(
    *, agent_ids: Sequence[int] = (), presence: str = "", search: str = ""
) -> ComparedPackages:
    """The package list compared with what the chosen computers have, optionally narrowed by it.

    A fixed number of queries, whatever the page: the reports, bounded by the number of computers, and the rules.
    """
    packages = list_software_packages(search=search)
    if presence and not agent_ids:
        return _compare_with_lab(packages, presence)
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
                if any(name in found and is_older(found[name], version) for found in versions.values())
            ]
        )
    return ComparedPackages(packages, versions)


def _compare_with_lab(packages: QuerySet[SoftwarePackage], presence: str) -> ComparedPackages:
    reports = LabReports(dict(packages.order_by().values_list("name_key", "latest_version")))
    installed = {name for name, numbers in reports.by_package.items() if numbers.installed}
    if presence == PackagePresence.INSTALLED:
        packages = packages.filter(name_key__in=installed)
    elif presence == PackagePresence.NOT_INSTALLED:
        packages = packages.exclude(name_key__in=installed)
    else:
        outdated = [name for name, numbers in reports.by_package.items() if numbers.outdated]
        packages = packages.filter(name_key__in=outdated)
    return ComparedPackages(packages, {}, reports)


def software_of_lab() -> LabSoftware:
    """The numbers of the overview."""
    return lab_software(list(list_software_packages()))


def _versions_by_agent(agent_ids: Sequence[int]) -> dict[int, dict[str, str]]:
    reports = AgentSoftware.objects.filter(agent_id__in=agent_ids).order_by("agent_id")
    return {report.agent_id: {item["name"].lower(): item["version"] for item in report.packages} for report in reports}


def _availability(now: datetime) -> models.Case:
    return models.Case(
        models.When(
            Q(software__isnull=True) | ~Q(software__not_ready_reason=""),
            then=models.Value(SoftwareAvailability.NOT_READY.value),
        ),
        models.When(service_last_seen_at__gte=online_since(now), then=models.Value(SoftwareAvailability.READY.value)),
        default=models.Value(SoftwareAvailability.OFFLINE.value),
        output_field=models.CharField(),
    )


def list_software_computers(
    *, agent_ids: Sequence[int] = (), search: str = "", availability: str = ""
) -> QuerySet[AgentIdentity]:
    """Computers with an active agent, by name, each with its last software report (without the packages) and its
    ``availability``."""
    agents = AgentIdentity.objects.filter(state=AgentIdentity.State.ACTIVE)
    agents = agents.annotate(availability=_availability(timezone.now()))
    if agent_ids:
        agents = agents.filter(pk__in=agent_ids)
    if availability:
        agents = agents.filter(availability=availability)
    if search:
        agents = agents.filter(Q(equipment__name__icontains=search) | Q(equipment__sku__icontains=search))
    return agents.select_related("equipment", "software").defer("software__packages").order_by("equipment__name", "pk")


class ComputerPages:
    """A list of computers for the paginator. Each one it gives out carries ``installed_count`` and
    ``outdated_count``, ``booking_ends_at``, and ``versions`` of the packages asked for. Five more queries."""

    ordered = True

    def __init__(self, agents: QuerySet[AgentIdentity], packages: Sequence[SoftwarePackage] = ()) -> None:
        self._agents = agents
        self._packages = packages

    def count(self) -> int:
        return self._agents.count()

    def __getitem__(self, page: slice) -> list[Any]:
        agents: list[Any] = list(self._agents[page])
        if not agents:
            return []
        latest = dict(list_software_packages().order_by().values_list("name_key", "latest_version"))
        reports = LabReports(latest, agent_ids=[agent.pk for agent in agents])
        bookings = bookings_in_progress(computing_ids={agent.equipment_id for agent in agents})
        for agent in agents:
            numbers = reports.by_agent.get(agent.pk) or PackageNumbers()
            agent.installed_count, agent.outdated_count = numbers.installed, numbers.outdated
            booking = bookings.get(agent.equipment_id)
            agent.booking_ends_at = booking.ends_at if booking else None
            versions = reports.versions.get(agent.pk, {})
            agent.versions = [
                {"package_id": package.pk, "version": versions[package.name.lower()]}
                for package in self._packages
                if package.name.lower() in versions
            ]
        return agents


def compare_software_computers(
    *,
    agent_ids: Sequence[int] = (),
    search: str = "",
    availability: str = "",
    package_ids: Sequence[int] = (),
    is_outdated: bool | None = None,
) -> ComputerPages:
    """The computers with what they have. ``is_outdated``: whether one lacks the newest version of any package it has,
    or with ``package_ids`` of any of those, also when it does not have it."""
    agents = list_software_computers(agent_ids=agent_ids, search=search, availability=availability)
    packages = list(list_software_packages().filter(pk__in=package_ids)) if package_ids else []
    if is_outdated is not None and packages:
        reports = LabReports({package.name.lower(): package.latest_version for package in packages})
        current = reports.up_to_date_with(package.name.lower() for package in packages)
        agents = agents.exclude(pk__in=current) if is_outdated else agents.filter(pk__in=current)
    elif is_outdated is not None and not package_ids:
        reports = LabReports({package.name.lower(): package.latest_version for package in list_software_packages()})
        outdated = [agent_id for agent_id, numbers in reports.by_agent.items() if numbers.outdated]
        agents = agents.filter(pk__in=outdated) if is_outdated else agents.exclude(pk__in=outdated)
    elif is_outdated:  # none of these packages is in the repository, so none can be updated
        agents = agents.none()
    return ComputerPages(agents, packages)


def count_computers() -> dict[str, int]:
    """How many computers there are in each availability. One query."""
    rows = list_software_computers().order_by().values_list("availability")
    found = dict(rows.annotate(number=models.Count("pk")))
    return {value: found.get(value, 0) for value in SoftwareAvailability.values}


def package_titles(names: Collection[str]) -> dict[str, str]:
    """Titles of these packages by lowercase name, also of packages that have left the repository."""
    keys = {name.lower() for name in names}
    packages = SoftwarePackage.objects.annotate(name_key=Lower("name")).filter(name_key__in=keys)
    return dict(packages.values_list("name_key", "title"))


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


def installable_releases() -> QuerySet[SoftwareRelease]:
    """Releases with a checksum and an address, of packages the repository still has; ``name_key`` in lowercase."""
    return (
        SoftwareRelease.objects.select_related("package")
        .annotate(name_key=Lower("package__name"))
        .filter(is_listed=True, package__is_listed=True)
        .exclude(sha512="")
        .exclude(download_url="")
    )


def offered_packages(names: Collection[str]) -> dict[str, OfferedPackage]:
    """Which of these packages can be installed here, by lowercase name. Two queries."""
    packages = {
        package.pk: package
        for package in list_software_packages().filter(name_key__in={name.lower() for name in names})
    }
    newest: dict[int, tuple[NuGetVersion, str, datetime]] = {}
    releases = installable_releases().filter(package_id__in=packages, is_prerelease=False)
    for package_id, version, created in releases.values_list("package_id", "version", "created"):
        item = (NuGetVersion.parse(version), version, created)
        if package_id not in newest or newest[package_id][0] < item[0]:
            newest[package_id] = item
    return {
        package.name.lower(): OfferedPackage(package.name, package.title, *newest[pk][1:])
        if pk in newest
        else OfferedPackage(package.name, package.title)
        for pk, package in packages.items()
    }


class _JsonPath(models.Func):
    """The elements of a JSON list that match a path, as a list."""

    function = "jsonb_path_query_array"
    template = "%(function)s(%(expressions)s::jsonpath)"
    output_field = models.JSONField()


def software_reports(names: Collection[str]) -> dict[int, SoftwareReport]:
    """What each active agent last said about these packages. One query, which reads only these from the reports."""
    wanted = "|".join(sorted(name.replace(".", "\\.") for name in names if is_package_name(name)))
    path = f'$[*] ? (@.name like_regex {json.dumps(f"^({wanted})$")} flag "i")'
    reports = (
        AgentSoftware.objects.filter(agent__state=AgentIdentity.State.ACTIVE)
        .annotate(found=_JsonPath("packages", models.Value(path)))
        .values_list("agent_id", "reported_at", "not_ready_reason", "found")
    )
    return {
        agent_id: SoftwareReport(
            reported_at, not reason, {item["name"].lower(): item["version"] for item in found or ()}
        )
        for agent_id, reported_at, reason, found in reports
    }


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
        has_update=bool(latest) and is_older(item["version"], latest),
        is_protected=is_protected,
    )


__all__ = [
    "ComparedPackages",
    "ComputerPages",
    "PackagePresence",
    "SoftwareAvailability",
    "catalog_status",
    "compare_software_computers",
    "compare_software_packages",
    "count_computers",
    "get_agent_software",
    "get_software_package",
    "installable_releases",
    "list_software_computers",
    "list_software_packages",
    "offered_packages",
    "package_titles",
    "software_of_lab",
    "software_reports",
]
