"""Stable business errors for license workflows."""

from collections.abc import Mapping
from typing import Any

from core.common.domain.errors import Conflict


class LicenseAlreadyAssigned(Conflict):
    """Raised when an active license assignment already exists."""

    code = "license_already_assigned"
    default_message = "The license already has an active assignment."


class InvalidLicenseStatus(Conflict):
    """Raised when a requested license status is not supported."""

    code = "invalid_state_transition"
    default_message = "The requested license status is not allowed."


class LicenseNotAssigned(Conflict):
    """Raised when a release names equipment the license is not assigned to (ACT-3)."""

    code = "invalid_state_transition"
    default_message = "The license is not assigned to this equipment."


class LicenseConflict(Conflict):
    """Raised when a license write collides with existing data or live use."""

    code = "license_conflict"
    default_message = "The license write conflicts with an existing license or its current use."

    def __init__(
        self,
        message: str | None = None,
        *,
        code: str | None = None,
        details: Mapping[str, Any] | None = None,
        field: str | None = None,
        reason: str | None = None,
    ) -> None:
        super().__init__(message, code=code, details=details)
        self.field = field
        self.reason = reason or self.code


__all__ = ["InvalidLicenseStatus", "LicenseAlreadyAssigned", "LicenseConflict"]
