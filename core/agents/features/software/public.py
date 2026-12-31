"""Supported entry points of the software feature for the rest of ``core.agents``."""

from .application import download_access, ensure_ready, offered_releases, resolve_install
from .contracts import (
    MAX_FILES,
    PROTECTED_PACKAGES,
    DownloadAccess,
    OfferedPackage,
    PackageFile,
    SoftwareReport,
)
from .exceptions import SoftwareNotReady, SoftwareUnavailable
from .queries import offered_packages, software_reports
from .versions import NuGetVersion, is_package_name, is_version

__all__ = [
    "MAX_FILES",
    "PROTECTED_PACKAGES",
    "DownloadAccess",
    "NuGetVersion",
    "OfferedPackage",
    "PackageFile",
    "SoftwareNotReady",
    "SoftwareReport",
    "SoftwareUnavailable",
    "download_access",
    "ensure_ready",
    "is_package_name",
    "is_version",
    "offered_packages",
    "offered_releases",
    "resolve_install",
    "software_reports",
]
