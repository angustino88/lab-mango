"""Copy the package list of the repository into the catalog.

The whole list is read before anything is written, and outside the transaction. A failed or empty answer changes
nothing but the state row. Race guard: the state row is locked while writing, so two workers write one after the
other; the second finds nothing left to change.
"""

from __future__ import annotations

import logging
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

from django.db import transaction
from django.utils import timezone
from django.utils.dateparse import parse_datetime

from core.agents.models import SoftwareCatalogState, SoftwarePackage, SoftwareRelease
from core.infrastructure.nuget import FeedEntry, FeedError, FeedErrorCode

from ..versions import NuGetVersion, is_package_name, is_version
from . import adapters

logger = logging.getLogger(__name__)

EMPTY_CATALOG = "empty_catalog"
NOT_CONFIGURED = "not_configured"
_BATCH = 500
_PACKAGE_FIELDS = ("name", "title", "summary", "latest_version", "is_listed")
_RELEASE_FIELDS = (
    "version",
    "sha512",
    "size_bytes",
    "dependencies",
    "download_url",
    "published_at",
    "is_prerelease",
    "is_listed",
)


@dataclass(frozen=True, slots=True)
class SyncResult:
    error_code: str = ""
    packages: int = 0
    releases: int = 0
    skipped: int = 0


def sync_catalog(*, read_entries: Callable[[], Iterable[FeedEntry]] | None = None) -> SyncResult:
    """Read the repository and store it. Safe to run twice; ``read_entries`` replaces the network in tests."""
    if read_entries is None:
        if not adapters.is_configured():
            return SyncResult(error_code=NOT_CONFIGURED)
        read_entries = _read_repository
    now = timezone.now()
    try:
        entries = list(read_entries())
    except FeedError as error:
        return _record_failure(error.code.value, now)
    usable = [entry for entry in entries if is_package_name(entry.name) and is_version(entry.version)]
    if not usable:
        return _record_failure(EMPTY_CATALOG, now)
    if not any(entry.download_url for entry in usable):
        # Artifactory names another address for its files than the one configured here: nothing could be installed.
        return _record_failure(FeedErrorCode.BAD_RESPONSE.value, now)
    with transaction.atomic():
        state = _lock_state()
        if state.synced_at is not None and state.synced_at > now:
            return SyncResult()  # a read that began later is stored already
        packages, releases = _store(usable)
        state.synced_at = state.attempted_at = now
        state.error_code = ""
        state.save()
    result = SyncResult(packages=packages, releases=releases, skipped=len(entries) - len(usable))
    logger.info(
        "software_catalog.synced",
        extra={"packages": result.packages, "releases": result.releases, "skipped": result.skipped},
    )
    return result


def _read_repository() -> Iterable[FeedEntry]:
    return adapters.server_feed().list_entries()


def _record_failure(code: str, now: datetime) -> SyncResult:
    with transaction.atomic():
        state = _lock_state()
        state.attempted_at = now
        state.error_code = code
        state.save()
    logger.warning("software_catalog.sync_failed", extra={"error_code": code})
    return SyncResult(error_code=code)


def _lock_state() -> SoftwareCatalogState:
    SoftwareCatalogState.objects.get_or_create(pk=SoftwareCatalogState.SINGLETON_ID)
    return SoftwareCatalogState.objects.select_for_update().get(pk=SoftwareCatalogState.SINGLETON_ID)


def _store(entries: list[FeedEntry]) -> tuple[int, int]:
    by_package: dict[str, list[FeedEntry]] = {}
    for entry in entries:
        by_package.setdefault(entry.name.lower(), []).append(entry)

    packages = {package.name.lower(): package for package in SoftwarePackage.objects.all()}
    wanted = {key: _package_values(found) for key, found in by_package.items()}
    gone = {key: {"is_listed": False} for key in packages.keys() - wanted.keys()}
    _write(SoftwarePackage, packages, {**wanted, **gone}, _PACKAGE_FIELDS, create=lambda key: SoftwarePackage())

    packages = {package.name.lower(): package for package in SoftwarePackage.objects.all()}
    releases = {(item.package_id, item.version.lower()): item for item in SoftwareRelease.objects.all()}
    wanted_releases = {
        (packages[key].pk, entry.version.lower()): _release_values(entry)
        for key, found in by_package.items()
        for entry in found
    }
    gone_releases = {key: {"is_listed": False} for key in releases.keys() - wanted_releases.keys()}
    _write(
        SoftwareRelease,
        releases,
        {**wanted_releases, **gone_releases},
        _RELEASE_FIELDS,
        create=lambda key: SoftwareRelease(package_id=key[0]),
    )
    return len(wanted), len(wanted_releases)


def _write(model: Any, existing: dict, wanted: dict, fields: tuple[str, ...], *, create: Callable[[Any], Any]) -> None:
    """Create what is new and update only the rows that differ."""
    now = timezone.now()
    new, changed = [], []
    for key, values in wanted.items():
        row = existing.get(key)
        if row is None:
            row = create(key)
            new.append(row)
        elif all(getattr(row, field) == value for field, value in values.items()):
            continue
        else:
            row.modified = now
            changed.append(row)
        for field, value in values.items():
            setattr(row, field, value)
    model.objects.bulk_create(new, batch_size=_BATCH)
    model.objects.bulk_update(changed, [*fields, "modified"], batch_size=_BATCH)


def _package_values(entries: list[FeedEntry]) -> dict[str, Any]:
    parsed = [(NuGetVersion.parse(entry.version), entry) for entry in entries]
    stable = [item for item in parsed if not item[0].is_prerelease] or parsed
    # One that cannot be installed (see ``installable_releases``) would make every computer out of date for good.
    installable = [item for item in stable if item[1].sha512 and 0 < len(item[1].download_url) <= 1000]
    _, latest = max(installable or stable, key=lambda item: item[0])
    return {
        "name": latest.name,
        "title": _text(latest.title, 200),
        "summary": _text(latest.summary, 500),
        "latest_version": latest.version,
        "is_listed": True,
    }


def _release_values(entry: FeedEntry) -> dict[str, Any]:
    return {
        "version": entry.version,
        "sha512": entry.sha512,
        "size_bytes": entry.size_bytes,
        "dependencies": [{"name": name[:200], "range": wanted[:200]} for name, wanted in entry.dependencies],
        "download_url": entry.download_url if len(entry.download_url) <= 1000 else "",
        "published_at": _published(entry.published_at),
        "is_prerelease": NuGetVersion.parse(entry.version).is_prerelease,
        "is_listed": True,
    }


def _text(value: str, length: int) -> str:
    return " ".join(value.replace("\x00", "").split())[:length]


def _published(value: str) -> datetime | None:
    try:
        parsed = parse_datetime(value)
    except ValueError:
        return None
    # A feed writes UTC and may leave that out. The year 1900 means "not published"; a year near 9999 cannot be read
    # back in another time zone.
    if parsed is None or not 1900 < parsed.year < 9000:
        return None
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=UTC)


__all__ = ["EMPTY_CATALOG", "NOT_CONFIGURED", "SyncResult", "sync_catalog"]
