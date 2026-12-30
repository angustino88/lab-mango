"""Decide which package files one installation needs: the package and everything it depends on.

The result is signed into the command, so the agent installs exactly the files that were in the catalog when the
operator asked. Dependencies come from the same repository; nothing is ever fetched from the public Chocolatey site.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping

from django.db.models import QuerySet
from django.db.models.functions import Lower

from core.agents.models import AgentSoftware, SoftwareNotReadyReason, SoftwarePackage, SoftwareRelease
from core.common.domain.errors import ValidationFailed

from ..contracts import MAX_FILES, PROTECTED_PACKAGES, PackageFile
from ..exceptions import SoftwareNotReady, SoftwareUnavailable
from ..versions import NuGetVersion, VersionRange
from . import adapters

_MAX_ROUNDS = 30


def resolve_install(*, agent_id: int, name: str, version: str) -> tuple[PackageFile, ...]:
    """The files to install, the requested package first. Raises a domain error when it cannot work."""
    if not adapters.is_configured():
        raise SoftwareUnavailable()
    installed = _installed(agent_id)
    package = SoftwarePackage.objects.filter(name__iexact=name).first()
    if package is None or not package.is_listed:
        raise _invalid("package_name", "This package is not in the repository.")
    release = package.releases.filter(version__iexact=version, is_listed=True).first()
    if release is None:
        raise _invalid("version", "This version is not in the repository.")
    chosen = _close(package.name, release, installed)
    return tuple(_file(*item) for item in chosen.values())


def offered_releases(wanted: Iterable[tuple[str, str]]) -> dict[tuple[str, str], tuple[str, str]]:
    """Which of these names and versions can be installed: lowercase to the repository's own spelling. One query."""
    keys = {(name.lower(), version.lower()) for name, version in wanted}
    releases = _installable().filter(name_key__in={name for name, _ in keys})
    found = {(item.package.name.lower(), item.version.lower()): (item.package.name, item.version) for item in releases}
    return {key: value for key, value in found.items() if key in keys}


def ensure_ready(agent_id: int) -> None:
    """Raise ``SoftwareNotReady`` unless the agent's last report says it can install and remove software."""
    _installed(agent_id)


def _installed(agent_id: int) -> dict[str, NuGetVersion]:
    report = AgentSoftware.objects.filter(agent_id=agent_id).first()
    if report is None:
        raise SoftwareNotReady("This computer has not reported its software yet. Its agent may need an update.")
    if report.not_ready_reason:
        raise SoftwareNotReady(f"{SoftwareNotReadyReason(report.not_ready_reason).label}.")
    found = {}
    for item in report.packages:
        try:
            found[item["name"].lower()] = NuGetVersion.parse(item["version"])
        except ValueError:
            continue
    return found


_Choice = tuple[str, SoftwareRelease]


def _close(name: str, release: SoftwareRelease, installed: Mapping[str, NuGetVersion]) -> dict[str, _Choice]:
    """Repeat "collect every range, take the newest version all of them allow" until nothing changes.

    A problem counts only then: before that it can come from a version that gives way to another one.
    """
    root = name.lower()
    chosen: dict[str, _Choice] = {root: (name, release)}
    known: dict[str, list[tuple[NuGetVersion, _Choice]]] = {}
    for _ in range(_MAX_ROUNDS):
        ranges, problem = _ranges(chosen, root)
        _load(known, ranges.keys())
        following: dict[str, _Choice] = {root: chosen[root]}
        for key, (label, wanted) in ranges.items():
            if key == root:
                if not all(item.contains(NuGetVersion.parse(release.version)) for item in wanted):
                    problem = problem or f"A dependency needs another version of {name}."
                continue
            present = installed.get(key)
            is_enough = present is not None and all(allowed.contains(present) for allowed in wanted)
            fitting = [item for item in known[key] if all(allowed.contains(item[0]) for allowed in wanted)]
            stable = [item for item in fitting if not item[0].is_prerelease]
            newest = max(stable or fitting, key=lambda item: item[0], default=None)
            if newest is not None and not (is_enough and present > newest[0]):  # never an older one than there is
                following[key] = newest[1]
            elif not is_enough:
                problem = problem or f"It needs {label}, and the repository has no fitting version."
        if {key: item[1].pk for key, item in following.items()} == {key: item[1].pk for key, item in chosen.items()}:
            if len(following) > MAX_FILES:
                problem = problem or f"It needs more than {MAX_FILES} packages."
            if problem:
                raise _invalid("version", problem)
            return following
        chosen = following
    raise _invalid("version", "Its dependencies contradict each other.")


def _ranges(chosen: Mapping[str, _Choice], root: str) -> tuple[dict[str, tuple[str, list[VersionRange]]], str]:
    """The version ranges asked for by everything reachable from the requested package, and what is wrong with one."""
    problem = ""
    ranges: dict[str, tuple[str, list[VersionRange]]] = {}
    waiting, seen = [root], {root}
    while waiting:
        label, release = chosen[waiting.pop()]
        for dependency in release.dependencies:
            key = dependency["name"].lower()
            if key in PROTECTED_PACKAGES:
                continue  # Chocolatey itself is on the computer already
            try:
                wanted = VersionRange.parse(dependency["range"])
            except ValueError:
                problem = problem or f"{label} has a dependency that cannot be read."
                continue
            ranges.setdefault(key, (dependency["name"], []))[1].append(wanted)
            if key in chosen and key not in seen:
                seen.add(key)
                waiting.append(key)
    return ranges, problem


def _load(known: dict[str, list[tuple[NuGetVersion, _Choice]]], names) -> None:
    missing = [name for name in names if name not in known]
    if not missing:
        return
    for name in missing:
        known[name] = []
    for release in _installable().filter(name_key__in=missing):
        known[release.package.name.lower()].append(
            (NuGetVersion.parse(release.version), (release.package.name, release))
        )


def _installable() -> QuerySet[SoftwareRelease]:
    return (
        SoftwareRelease.objects.select_related("package")
        .annotate(name_key=Lower("package__name"))
        .filter(is_listed=True, package__is_listed=True)
        .exclude(sha512="")
        .exclude(download_url="")
    )


def _file(name: str, release: SoftwareRelease) -> PackageFile:
    if not release.sha512 or not release.download_url:
        raise _invalid(
            "version", f"The repository gives no SHA-512 or no usable address for {name} {release.version}."
        )
    return PackageFile(name=name, version=release.version, sha512=release.sha512)


def _invalid(field: str, message: str) -> ValidationFailed:
    return ValidationFailed("One or more fields are invalid.", details={field: message})


__all__ = ["ensure_ready", "offered_releases", "resolve_install"]
