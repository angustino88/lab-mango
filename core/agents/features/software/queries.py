"""Read-side selectors of the software feature."""

from __future__ import annotations

from django.conf import settings
from django.db.models import Prefetch, Q, QuerySet
from django.db.models.functions import Lower

from core.agents.models import (
    AgentIdentity,
    AgentSoftware,
    SoftwareCatalogState,
    SoftwarePackage,
    SoftwareRelease,
)
from core.common.domain.errors import NotFound

from .contracts import PROTECTED_PACKAGES, AgentSoftwareOverview, CatalogStatus, InstalledPackage
from .exceptions import SoftwarePackageNotFound
from .versions import NuGetVersion


def list_software_packages(*, search: str = "") -> QuerySet[SoftwarePackage]:
    """Packages of the repository that can be installed, by name."""
    packages = SoftwarePackage.objects.filter(is_listed=True).annotate(name_key=Lower("name"))
    packages = packages.exclude(name_key__in=PROTECTED_PACKAGES)
    if search:
        packages = packages.filter(Q(name__icontains=search) | Q(title__icontains=search))
    return packages.order_by("name_key", "pk")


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


__all__ = ["catalog_status", "get_agent_software", "get_software_package", "list_software_packages"]
