"""Stable business errors of the software feature."""

from core.common.domain.errors import Conflict, DomainError, NotFound


class SoftwareUnavailable(DomainError):
    code = "feature_unavailable"
    status_code = 503
    default_message = "Software installation is not configured on this server."


class SoftwarePackageNotFound(NotFound):
    code = "not_found"
    default_message = "No such software package."


class SoftwareNotReady(Conflict):
    """The computer cannot install or remove software now; the message says why."""

    code = "software_not_ready"
    default_message = "This computer has not reported that it can install software."


__all__ = ["SoftwareNotReady", "SoftwarePackageNotFound", "SoftwareUnavailable"]
