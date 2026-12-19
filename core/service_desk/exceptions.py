"""Domain exceptions for the Service Desk application.

Every class is a ``core.common.domain.errors`` category, so the global API exception handler maps it
to the standard error envelope. Views never catch these errors.
"""

from core.common.domain.errors import (
    Conflict,
    DetailMessage,
    DomainError,
    Forbidden,
    NotFound,
    ValidationFailed,
    VersionConflict,
)


class ServiceDeskError(DomainError):
    """Base exception for all Service Desk domain errors. Unclassified errors map to 422."""


class TicketNotFoundError(NotFound, ServiceDeskError):
    """Raised when a ticket cannot be located."""

    code = "not_found"


class ResourceNotFoundError(NotFound, ServiceDeskError):
    """Raised when a requested resource is not found."""

    code = "not_found"


class RecordNotFoundError(NotFound, ServiceDeskError):
    """Raised when a comment, attachment, or configuration record cannot be located."""

    code = "not_found"


class InvalidStatusTransitionError(Conflict, ServiceDeskError):
    """Raised when a status transition is not permitted by the configured workflow (ACT-3: 409)."""

    code = "invalid_state_transition"


class MissingTransitionReasonError(ServiceDeskError):
    """Raised when a transition requires a reason that was not supplied."""


class MissingResolutionSummaryError(ServiceDeskError):
    """Raised when resolving a ticket without providing a resolution summary."""


class ReopenWindowExpiredError(ServiceDeskError):
    """Raised when a requester attempts to reopen a ticket past the allowed window."""


class PermissionDeniedError(Forbidden, ServiceDeskError):
    """Raised when an actor lacks the required role or ownership for an action."""

    code = "permission_denied"


class DuplicateResourceLinkError(Conflict, ServiceDeskError):
    """Raised when linking a resource that is already actively linked to the ticket."""


class ResourceAccessDeniedError(Forbidden, ServiceDeskError):
    """Raised when an actor attempts to link a resource they cannot access."""

    code = "permission_denied"


class ConcurrencyConflictError(VersionConflict, ServiceDeskError):
    """Raised when optimistic lock verification fails due to concurrent modifications."""


class TicketPreconditionRequiredError(Conflict, ServiceDeskError):
    """Raised when a ticket write carries neither ``If-Match`` nor a body ``version`` (WRT-9)."""

    code = "precondition_required"
    status_code = 428


class TicketPreconditionFailedError(Conflict, ServiceDeskError):
    """Raised when ``If-Match`` does not name the ticket's current ``ETag`` (WRT-9)."""

    code = "precondition_failed"
    status_code = 412


class CommentEditWindowExpiredError(ServiceDeskError):
    """Raised when attempting to edit or delete a comment after its edit window closed."""


class CommentAuthorMismatchError(ServiceDeskError):
    """Raised when a user attempts to edit or delete another author's comment."""


class CommentImmutableVisibilityError(ServiceDeskError):
    """Raised when attempting to change the visibility of an existing comment."""


class TicketCreationDisabledError(ServiceDeskError):
    """Raised when ticket creation is attempted before categories and priorities are defined."""


class AttachmentSizeLimitExceededError(ServiceDeskError):
    """Raised when an uploaded file exceeds the configured size limit."""


class AttachmentTypeNotAllowedError(ServiceDeskError):
    """Raised when an uploaded file's extension or type is disallowed."""


class AttachmentCountLimitExceededError(ServiceDeskError):
    """Raised when adding an attachment exceeds the per-ticket limit."""


class AttachmentRestrictedError(Forbidden, ServiceDeskError):
    """Raised when an unauthorized user attempts to access a restricted attachment."""

    code = "permission_denied"


class AttachmentScanPendingError(Conflict, ServiceDeskError):
    """Raised when downloading an attachment whose malware scan has not finished."""


class AttachmentInfectedError(ServiceDeskError):
    """Raised when attempting to access a file identified as infected."""


class ImmutableActivityError(ServiceDeskError):
    """Raised when an update or delete operation is attempted on ticket activity logs."""


class ConfigurationInUseError(Conflict, ServiceDeskError):
    """Raised when attempting to delete a category, priority, or status currently in use."""


class InvalidTicketLinkError(ServiceDeskError):
    """Raised when a ticket link is invalid (self reference, unknown ticket, unsupported type)."""


class DuplicateTicketLinkError(Conflict, ServiceDeskError):
    """Raised when the same link already exists between two tickets."""


class InvalidParentTicketError(ServiceDeskError):
    """Raised when a parent assignment would create a cycle or more than one level of nesting."""


class CsatNotAllowedError(ServiceDeskError):
    """Raised when a satisfaction rating cannot be submitted (disabled, not resolved, or window expired)."""


class InvalidFieldValueError(ServiceDeskError):
    """Raised when a supplied field value is not one of the allowed choices."""


class DuplicateConfigurationError(Conflict, ServiceDeskError):
    """Raised when a catalog or configuration record would repeat a value that must be unique."""

    code = "already_exists"

    @classmethod
    def on_field(cls, field: str, message: str) -> "DuplicateConfigurationError":
        """The 409 with ``details[].field`` naming the clashing input (VAL-7)."""
        return cls(message, details={field: DetailMessage(message, "already_exists")})


class RelatedRecordNotFoundError(ValidationFailed, ServiceDeskError):
    """Raised when a relation id in the request points to nothing the caller can use (REL-10, VAL-6).

    The response is ``422 validation_failed`` with ``does_not_exist`` on the named field, the same
    whether the record is missing, inactive, or not visible to the caller.
    """

    code = "validation_failed"

    def __init__(self, field: str, message: str) -> None:
        super().__init__(message, details={field: DetailMessage(message, "does_not_exist")})


class InactiveCatalogChoiceError(RelatedRecordNotFoundError, TicketCreationDisabledError):
    """Raised when a ticket names a category or priority that is missing or inactive."""

    code = "validation_failed"


class InvalidConfigurationError(ValidationFailed, ServiceDeskError):
    """Raised when admin configuration input breaks a cross-field rule (VAL-5)."""

    code = "validation_failed"

    def __init__(self, field: str, message: str, *, detail_code: str = "invalid") -> None:
        super().__init__(message, details={field: DetailMessage(message, detail_code)})
