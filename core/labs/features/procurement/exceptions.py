"""Stable procurement business errors."""

from core.common.domain.errors import Conflict, Forbidden, NotFound, ValidationFailed, VersionConflict


class RequisitionAllocationConflict(Conflict):
    """Raised when a requisition item's quantity or allocated amount is exceeded."""

    code = "requisition_allocation_conflict"


class RequisitionDraftConflict(Conflict):
    """Raised when a requisition or line cannot be changed in its current state."""

    code = "requisition_draft_conflict"


class RequisitionNotFound(NotFound):
    """A requisition or child line is missing or outside the addressed aggregate."""

    code = "not_found"


class RequisitionETagRequired(Conflict):
    """A draft mutation did not include its required If-Match condition."""

    code = "precondition_required"
    status_code = 428


class RequisitionPreconditionFailed(VersionConflict):
    """The supplied strong ETag does not match the current version."""

    code = "precondition_failed"
    status_code = 412


class RequisitionMachineWriteForbidden(Forbidden):
    """Machine credentials cannot mutate drafts without auditable scoped identity."""

    code = "permission_denied"


class RequisitionDraftAccessDenied(Forbidden):
    """The actor is neither the draft's creator nor an invited editor, or may not manage its collaborators."""

    code = "requisition_draft_access_denied"


class RequisitionChannelForbidden(Forbidden):
    """The actor may raise only internal transfers (a storekeeper without the right to request purchases)."""

    code = "requisition_channel_forbidden"


class RequisitionCollaboratorRejected(ValidationFailed):
    """The invited person cannot collaborate (not an active coordinator or administrator, the creator, or limit)."""

    code = "requisition_collaborator_rejected"


class RequisitionDraftValidationFailed(ValidationFailed):
    """A draft mutation violates requisition-specific validation rules."""

    code = "validation_failed"


class RequisitionTransitionNotAllowed(Conflict):
    """The requested status change is not an allowed lifecycle transition or its preconditions are unmet."""

    code = "requisition_transition_not_allowed"


class RequisitionLocked(Conflict):
    """The requisition is no longer editable in its current status (ordered, received or cancelled)."""

    code = "requisition_locked"


class GoodsReceiptConflict(Conflict):
    """A goods receipt cannot be recorded or voided without breaking quantity or evidence consistency."""

    code = "goods_receipt_conflict"


class RequisitionEvidenceRequired(ValidationFailed):
    """A goods receipt or correction lacks the required supporting document or reason."""

    code = "requisition_evidence_required"


class RequisitionDocumentRejected(ValidationFailed):
    """An uploaded document is too large, of a disallowed type, or its bytes do not match its extension."""

    code = "requisition_document_rejected"


class RequisitionDocumentConflict(Conflict):
    """The document is a duplicate, already voided, or still the only evidence of an active receipt."""

    code = "requisition_document_conflict"


class RequisitionDocumentIntegrityFailed(Conflict):
    """The stored binary is missing or no longer matches the SHA-256 recorded at upload."""

    code = "requisition_document_integrity_failed"


class RequisitionApprovalConflict(Conflict):
    """Approval cannot be requested or decided in the requisition's current state."""

    code = "requisition_approval_conflict"


class RequisitionApproverRejected(ValidationFailed):
    """A chosen approver may not approve this requisition (no approval permission, owns or edits it)."""

    code = "requisition_approver_rejected"


class RequisitionApprovalDenied(Forbidden):
    """The actor may not decide this approval (no approval permission, or owns, edits or requested it)."""

    code = "requisition_approval_denied"


__all__ = [
    "RequisitionApprovalConflict",
    "RequisitionApprovalDenied",
    "RequisitionApproverRejected",
    "RequisitionDocumentConflict",
    "RequisitionDocumentIntegrityFailed",
    "RequisitionDocumentRejected",
    "RequisitionEvidenceRequired",
    "RequisitionLocked",
    "GoodsReceiptConflict",
    "RequisitionTransitionNotAllowed",
    "RequisitionAllocationConflict",
    "RequisitionChannelForbidden",
    "RequisitionCollaboratorRejected",
    "RequisitionDraftAccessDenied",
    "RequisitionDraftConflict",
    "RequisitionDraftValidationFailed",
    "RequisitionETagRequired",
    "RequisitionMachineWriteForbidden",
    "RequisitionNotFound",
    "RequisitionPreconditionFailed",
]
