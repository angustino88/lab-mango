"""Stable procurement business errors."""


from core.common.domain.errors import Conflict, Forbidden, NotFound, ValidationFailed, VersionConflict


class PurchaseAllocationConflict(Conflict):
    """Raised when a purchase item's quantity or allocated amount is exceeded."""

    code = "purchase_allocation_conflict"


class PurchaseDraftConflict(Conflict):
    """Raised when a purchase or line cannot be changed in its current state."""

    code = "purchase_draft_conflict"


class PurchaseNotFound(NotFound):
    """A purchase or child line is missing or outside the addressed aggregate."""

    code = "not_found"


class PurchaseETagRequired(Conflict):
    """A draft mutation did not include its required If-Match condition."""

    code = "precondition_required"
    status_code = 428


class PurchasePreconditionFailed(VersionConflict):
    """The supplied strong ETag does not match the current version."""

    code = "precondition_failed"
    status_code = 412


class PurchaseMachineWriteForbidden(Forbidden):
    """Machine credentials cannot mutate drafts without auditable scoped identity."""

    code = "permission_denied"


class PurchaseDraftValidationFailed(ValidationFailed):
    """A draft mutation violates purchase-specific validation rules."""

    code = "validation_failed"


class PurchaseTransitionNotAllowed(Conflict):
    """The requested status change is not an allowed lifecycle transition or its preconditions are unmet."""

    code = "purchase_transition_not_allowed"


class PurchaseLocked(Conflict):
    """The purchase is no longer editable in its current status (ordered, received or cancelled)."""

    code = "purchase_locked"


class PurchaseReceiptConflict(Conflict):
    """A goods receipt cannot be recorded or voided without breaking quantity or evidence consistency."""

    code = "purchase_receipt_conflict"


class PurchaseEvidenceRequired(ValidationFailed):
    """A goods receipt or correction lacks the required supporting document or reason."""

    code = "purchase_evidence_required"


class PurchaseDocumentRejected(ValidationFailed):
    """An uploaded document is too large, of a disallowed type, or its bytes do not match its extension."""

    code = "purchase_document_rejected"


class PurchaseDocumentConflict(Conflict):
    """The document is a duplicate, already voided, or still the only evidence of an active receipt."""

    code = "purchase_document_conflict"


class PurchaseDocumentIntegrityFailed(Conflict):
    """The stored binary is missing or no longer matches the SHA-256 recorded at upload."""

    code = "purchase_document_integrity_failed"


__all__ = [
    "PurchaseDocumentConflict",
    "PurchaseDocumentIntegrityFailed",
    "PurchaseDocumentRejected",
    "PurchaseEvidenceRequired",
    "PurchaseLocked",
    "PurchaseReceiptConflict",
    "PurchaseTransitionNotAllowed",
    "PurchaseAllocationConflict",
    "PurchaseDraftConflict",
    "PurchaseDraftValidationFailed",
    "PurchaseETagRequired",
    "PurchaseMachineWriteForbidden",
    "PurchaseNotFound",
    "PurchasePreconditionFailed",
]
