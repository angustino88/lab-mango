"""Domain exceptions for DCIM facility topology operations."""

from core.common.domain.errors import Conflict, NotFound, ValidationFailed


class DcimTopologyNotFound(NotFound):
    code = "dcim_topology_not_found"
    default_message = "The requested DCIM topology resource was not found."


class DcimTopologyConflict(Conflict):
    code = "dcim_topology_conflict"
    default_message = "This DCIM topology change conflicts with an existing facility item."


class DcimTopologyValidationError(ValidationFailed):
    code = "dcim_topology_invalid"
    default_message = "One or more DCIM topology fields are invalid."


__all__ = (
    "DcimTopologyConflict",
    "DcimTopologyNotFound",
    "DcimTopologyValidationError",
)
