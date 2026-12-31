"""Supported entry points of the software feature for the rest of ``core.agents``."""

from .application import download_access, ensure_ready, offered_releases, resolve_install
from .contracts import (
    MAX_FILES,
    PROTECTED_PACKAGES,
    DownloadAccess,
    LabSoftware,
    OfferedPackage,
    PackageFile,
    SoftwareReport,
)
from .exceptions import SoftwareNotReady, SoftwareUnavailable
from .queries import (
    SoftwareAvailability,
    count_computers,
    list_software_computers,
    offered_packages,
    package_titles,
    software_of_lab,
    software_reports,
)
from .versions import NuGetVersion, is_package_name, is_same_version, is_version

__all__ = [
    "MAX_FILES",
    "PROTECTED_PACKAGES",
    "DownloadAccess",
    "LabSoftware",
    "NuGetVersion",
    "OfferedPackage",
    "PackageFile",
    "SoftwareAvailability",
    "SoftwareNotReady",
    "SoftwareReport",
    "SoftwareUnavailable",
    "count_computers",
    "download_access",
    "ensure_ready",
    "is_package_name",
    "is_same_version",
    "is_version",
    "list_software_computers",
    "offered_packages",
    "offered_releases",
    "package_titles",
    "resolve_install",
    "software_of_lab",
    "software_reports",
]
