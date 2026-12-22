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


class CannedResponseTitleConflictError(Conflict, ServiceDeskError):
    """Raised when an active canned response title is already used in the same team scope (409)."""

    code = "conflict"


class InvalidConfigurationError(ValidationFailed, ServiceDeskError):
    """Raised when admin configuration input breaks a cross-field rule (VAL-5)."""

    code = "validation_failed"

    def __init__(self, field: str, message: str, *, detail_code: str = "invalid") -> None:
        super().__init__(message, details={field: DetailMessage(message, detail_code)})


class ApprovalRequiredError(Conflict, ServiceDeskError):
    """Raised when work would start or finish on a ticket whose approval is not granted."""

    code = "approval_required"


class RequestLockedByApprovalError(Conflict, ServiceDeskError):
    """Raised when a requester would change the text an approver decides, or decided, on."""

    code = "request_locked_by_approval"


class ApprovalAlreadyDecidedError(Conflict, ServiceDeskError):
    """Raised when a decided approval would be decided differently."""

    code = "invalid_state_transition"


class InvalidOutageTransitionError(Conflict, ServiceDeskError):
    """Raised when a repair step does not fit the outage's current state."""

    code = "invalid_state_transition"


class ResourceAlreadyOutOfServiceError(Conflict, ServiceDeskError):
    """Raised when the resource already has an open outage."""

    code = "resource_already_out_of_service"


class RepairVerificationRequiredError(Conflict, ServiceDeskError):
    """Raised when a ticket would be resolved while a linked resource is still out of service."""

    code = "repair_verification_required"


class SavedViewNameConflictError(Conflict, ServiceDeskError):
    """Raised when the user already has a saved view with this name."""

    code = "conflict"


class InvalidFormAnswersError(ValidationFailed, ServiceDeskError):
    """Raised when answers to a request template's questions are missing or invalid (one detail per question)."""

    code = "validation_failed"

    def __init__(self, problems: dict[str, DetailMessage]) -> None:
        super().__init__("Check the answers to the questions.", details={"form_answers": problems})
