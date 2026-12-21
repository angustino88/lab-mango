"""Business errors of the 5S audit feature. Each ``code`` is stable on the wire (ERR-2)."""

from core.common.domain.errors import BadRequest, Conflict, DomainError, Forbidden, NotFound, ValidationFailed


class FiveSAuditError(DomainError):
    """Base for every 5S audit error."""


class FiveSAuditNotFoundError(NotFound, FiveSAuditError):
    code = "not_found"
    default_message = "The 5S audit was not found."


class FiveSTemplateNotFoundError(NotFound, FiveSAuditError):
    code = "not_found"
    default_message = "The 5S template was not found."


class FiveSTargetNotFoundError(NotFound, FiveSAuditError):
    code = "not_found"
    default_message = "The room, station or bench was not found."


class FiveSAnswerNotFoundError(NotFound, FiveSAuditError):
    code = "not_found"
    default_message = "The answer was not found on this audit."


class FiveSPhotoNotFoundError(NotFound, FiveSAuditError):
    code = "not_found"
    default_message = "The photo was not found."


class FiveSPermissionDeniedError(Forbidden, FiveSAuditError):
    code = "permission_denied"


class FiveSAuditOpenError(Conflict, FiveSAuditError):
    """I1: the target already has a scheduled or in-progress audit (``details.open_audit_uid``)."""

    code = "five_s_audit_open"
    default_message = "This target already has an open 5S audit."


class FiveSAuditClosedError(Conflict, FiveSAuditError):
    """I2: answers and photos change only while the audit is in progress."""

    code = "five_s_audit_closed"
    default_message = "This 5S audit is not in progress, so it cannot be changed."


class FiveSAuditReturnLimitError(Conflict, FiveSAuditError):
    """I4: an audit can be sent back once."""

    code = "five_s_audit_return_limit"
    default_message = "This 5S audit was already sent back once."


class InvalidFiveSAuditTransitionError(Conflict, FiveSAuditError):
    code = "invalid_status_transition"
    default_message = "The 5S audit cannot move to that status from its current status."


class AnswersMissingError(ValidationFailed, FiveSAuditError):
    """I3: every check needs a score or N/A (``details.answer_ids``)."""

    code = "answers_missing"
    default_message = "Score every check or mark it not applicable before submitting."


class PhotoRequiredError(ValidationFailed, FiveSAuditError):
    """D4: answers lacking a required photo (``details.answer_ids``) or a missing overview photo."""

    code = "photo_required"
    default_message = "Some answers need a photo before the audit can be submitted."


class ReviewerIsAuditorError(ValidationFailed, FiveSAuditError):
    """I5: the auditor does not review their own audit."""

    code = "reviewer_is_auditor"
    default_message = "Someone other than the auditor reviews this audit."


class TemplateNotPublishedError(ValidationFailed, FiveSAuditError):
    code = "template_not_published"
    default_message = "The template has no published version or is inactive."


class TargetKindNotAllowedError(ValidationFailed, FiveSAuditError):
    code = "target_kind_not_allowed"
    default_message = "The template does not audit this kind of target."


class ConductedOnRequiredError(ValidationFailed, FiveSAuditError):
    """I12: the walk date is needed to submit."""

    code = "conducted_date_required"
    default_message = "Enter the date the audit was walked."


class ConductedOnInvalidError(ValidationFailed, FiveSAuditError):
    code = "conducted_date_invalid"
    default_message = "The walk date cannot be in the future or more than a day before the audit started."


class InvalidAnswerError(ValidationFailed, FiveSAuditError):
    code = "validation_failed"


class InvalidMarkupError(ValidationFailed, FiveSAuditError):
    code = "validation_failed"


class IdempotencyKeyReuseError(ValidationFailed, FiveSAuditError):
    """RW-6: the same Idempotency-Key was sent with a different body."""

    code = "idempotency_key_reuse"
    default_message = "This Idempotency-Key was already used with a different request."


class InvalidIdempotencyKeyError(BadRequest, FiveSAuditError):
    code = "invalid_idempotency_key"
    default_message = "Idempotency-Key must be 1 to 128 characters."


class PhotoTooLargeError(FiveSAuditError):
    status_code = 413
    code = "payload_too_large"
    default_message = "The photo is larger than the allowed size."


class UnsupportedPhotoTypeError(FiveSAuditError):
    status_code = 415
    code = "unsupported_media_type"
    default_message = "Use a JPEG, PNG, WebP or HEIC photo."


class InvalidPhotoError(ValidationFailed, FiveSAuditError):
    code = "invalid_file"
    default_message = "The file could not be read as a photo."


class FiveSFixNotFoundError(NotFound, FiveSAuditError):
    code = "not_found"
    default_message = "The fix was not found."


class FiveSUserNotFoundError(ValidationFailed, FiveSAuditError):
    code = "validation_failed"
    default_message = "Pick an active Lab Mango user as the fix owner."


class InvalidFiveSFixTransitionError(Conflict, FiveSAuditError):
    code = "invalid_status_transition"
    default_message = "The fix cannot move to that status from its current status."


class FiveSFixClosedError(Conflict, FiveSAuditError):
    """A fix changes only while it is open."""

    code = "five_s_fix_closed"
    default_message = "This fix is not open, so it cannot be changed."


class AfterPhotoRequiredError(ValidationFailed, FiveSAuditError):
    """I8: completing a fix needs at least one after photo."""

    code = "after_photo_required"
    default_message = "Add a photo of the fixed place before marking the fix done."


class RedTagDecisionRequiredError(ValidationFailed, FiveSAuditError):
    """I10: a red tag needs a decision (dispose, move, keep, return to owner) before it is done."""

    code = "red_tag_decision_required"
    default_message = "Choose what happens to the red-tagged item before marking it done."


class FixDueDateInvalidError(ValidationFailed, FiveSAuditError):
    code = "validation_failed"
    default_message = "The due date cannot be in the past."


class FixCommentRequiredError(ValidationFailed, FiveSAuditError):
    code = "validation_failed"
    default_message = "Say why, so the owner knows what to do."


class FiveSScheduleNotFoundError(NotFound, FiveSAuditError):
    code = "not_found"
    default_message = "The 5S schedule was not found."


class FiveSScheduleExistsError(Conflict, FiveSAuditError):
    """One active schedule per target and template."""

    code = "five_s_schedule_exists"
    default_message = "This target already has an active schedule with this checklist."


class InvalidScheduleError(ValidationFailed, FiveSAuditError):
    code = "validation_failed"
    default_message = "The schedule is not valid."


class FiveSTemplateVersionNotFoundError(NotFound, FiveSAuditError):
    code = "not_found"
    default_message = "The checklist version was not found."


class FiveSTemplateVersionLockedError(Conflict, FiveSAuditError):
    """A published or retired version and its checks never change (spec "Template versions")."""

    code = "five_s_template_version_locked"
    default_message = "Only a draft can be edited. Make a new draft from the published version."


class FiveSTemplateInUseError(Conflict, FiveSAuditError):
    code = "template_in_use"
    default_message = "An active schedule uses this checklist, so its published version cannot be retired."


class FiveSTemplateExistsError(Conflict, FiveSAuditError):
    code = "five_s_template_exists"
    default_message = "A checklist with this code already exists."


class FiveSDraftExistsError(Conflict, FiveSAuditError):
    code = "five_s_draft_exists"
    default_message = "This checklist already has a draft. Edit or publish it first."


class InvalidTemplateError(ValidationFailed, FiveSAuditError):
    code = "validation_failed"
    default_message = "The checklist is not valid."


class FiveSTicketError(Conflict, FiveSAuditError):
    code = "five_s_ticket_failed"
    default_message = "The Support Desk ticket could not be created."


__all__ = [
    "FiveSDraftExistsError",
    "FiveSTemplateExistsError",
    "FiveSTemplateInUseError",
    "FiveSTemplateVersionLockedError",
    "FiveSTemplateVersionNotFoundError",
    "FiveSTicketError",
    "InvalidTemplateError",
    "FiveSScheduleExistsError",
    "FiveSScheduleNotFoundError",
    "InvalidScheduleError",
    "AfterPhotoRequiredError",
    "FiveSFixClosedError",
    "FiveSFixNotFoundError",
    "FiveSUserNotFoundError",
    "FixCommentRequiredError",
    "FixDueDateInvalidError",
    "InvalidFiveSFixTransitionError",
    "RedTagDecisionRequiredError",
    "AnswersMissingError",
    "ConductedOnInvalidError",
    "ConductedOnRequiredError",
    "FiveSAnswerNotFoundError",
    "FiveSAuditClosedError",
    "FiveSAuditError",
    "FiveSAuditNotFoundError",
    "FiveSAuditOpenError",
    "FiveSAuditReturnLimitError",
    "FiveSPermissionDeniedError",
    "FiveSPhotoNotFoundError",
    "FiveSTargetNotFoundError",
    "FiveSTemplateNotFoundError",
    "IdempotencyKeyReuseError",
    "InvalidAnswerError",
    "InvalidFiveSAuditTransitionError",
    "InvalidIdempotencyKeyError",
    "InvalidMarkupError",
    "InvalidPhotoError",
    "PhotoRequiredError",
    "PhotoTooLargeError",
    "ReviewerIsAuditorError",
    "TargetKindNotAllowedError",
    "TemplateNotPublishedError",
    "UnsupportedPhotoTypeError",
]
