"""Domain exceptions for the resource audit feature."""

from core.common.domain.errors import (
    BadRequest,
    Conflict,
    DomainError,
    Forbidden,
    InvalidQuery,
    NotFound,
    ValidationFailed,
)


class ResourceAuditError(DomainError):
    """Base exception for all resource audit domain errors."""


class ResourceNotFoundError(NotFound, ResourceAuditError):
    """Raised when the target resource to be audited does not exist."""

    code = "not_found"


class ResourceAuditNotFoundError(NotFound, ResourceAuditError):
    """Raised when an audit record cannot be located."""

    code = "not_found"


class AuditSessionNotFoundError(NotFound, ResourceAuditError):
    """Raised when an audit session cannot be located."""

    code = "not_found"


class AuditSessionClosedError(Conflict, ResourceAuditError):
    """Raised when attempting to modify or scan into a completed or cancelled audit session."""

    code = "audit_session_closed"
    default_message = "This audit session is already closed and cannot be modified."


class InvalidAuditSessionTransitionError(Conflict, ResourceAuditError):
    """Raised when a session transition is disallowed by its state machine."""

    code = "invalid_status_transition"
    default_message = "Invalid audit session status transition."


class AuditScopeTooLargeError(ValidationFailed, ResourceAuditError):
    """Raised when a session scope resolves more resources than the maximum snapshot limit."""

    code = "scope_too_large"
    default_message = "Audit scope exceeds the maximum allowed items per session. Narrow your filters."


class InvalidAuditScopeError(ValidationFailed, ResourceAuditError):
    """Raised when an audit session scope definition is invalid or resolves no resources."""

    code = "invalid_audit_scope"
    default_message = "The specified audit scope is invalid."


class InvalidAuditResultError(ValidationFailed, ResourceAuditError):
    """Raised when an invalid audit result is provided or disallowed for the finding."""

    code = "invalid_result"
    default_message = "Select a supported audit result."


class InvalidIdempotencyKeyError(BadRequest, ResourceAuditError):
    """Raised when the Idempotency-Key header is empty or too long."""

    code = "invalid_idempotency_key"


class IdempotencyKeyReuseError(ValidationFailed, ResourceAuditError):
    """Raised when an Idempotency-Key is reused with a different request body (RW-6)."""

    code = "idempotency_key_reuse"


class InvalidCatalogCursorError(InvalidQuery, ResourceAuditError):
    """Raised when an audit catalog cursor is tampered, expired or malformed (QRY-8)."""

    code = "invalid_cursor"


class AuditPermissionDeniedError(Forbidden, ResourceAuditError):
    """Raised when the actor lacks permission to audit the specified resource."""

    code = "permission_denied"


__all__ = (
    "AuditPermissionDeniedError",
    "AuditScopeTooLargeError",
    "AuditSessionClosedError",
    "AuditSessionNotFoundError",
    "IdempotencyKeyReuseError",
    "InvalidAuditResultError",
    "InvalidAuditScopeError",
    "InvalidAuditSessionTransitionError",
    "InvalidCatalogCursorError",
    "InvalidIdempotencyKeyError",
    "ResourceAuditError",
    "ResourceAuditNotFoundError",
    "ResourceNotFoundError",
)
