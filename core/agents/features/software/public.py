"""Supported entry points of the software feature for the rest of ``core.agents``."""

from .application import download_access, ensure_ready, offered_releases, resolve_install
from .contracts import MAX_FILES, PROTECTED_PACKAGES, DownloadAccess, PackageFile
from .exceptions import SoftwareNotReady, SoftwareUnavailable
from .versions import is_package_name, is_version

__all__ = [
    "MAX_FILES",
    "PROTECTED_PACKAGES",
    "DownloadAccess",
    "PackageFile",
    "SoftwareNotReady",
    "SoftwareUnavailable",
    "download_access",
    "ensure_ready",
    "is_package_name",
    "is_version",
    "offered_releases",
    "resolve_install",
]
