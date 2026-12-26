"""Stable business errors for equipment commands."""


from core.common.domain.errors import BadRequest, Conflict, ValidationFailed


class EquipmentAlreadyAssigned(Conflict):
    """Raised when equipment already has a different active bench assignment."""

    code = "equipment_already_assigned"
    default_message = "The equipment is already assigned to a bench."


class InvalidEquipmentStatus(Conflict):
    """Raised when a requested equipment status or transition is invalid."""

    code = "invalid_state_transition"
    default_message = "The requested equipment status is not allowed."


class EquipmentAlreadyPlaced(Conflict):
    """Raised when a unit on a bench is asked to move somewhere else without leaving the bench first."""

    code = "equipment_already_placed"
    default_message = "The equipment is on a bench. Remove it from the bench first."


class EquipmentInUse(Conflict):
    """Raised when equipment cannot be deleted because live records still point at it."""

    code = "equipment_in_use"
    default_message = "The equipment is still assigned, licensed, or booked."


class EquipmentNotAvailable(Conflict):
    """Raised when a hand-over needs an available unit; ``details.reasons`` says why it is not."""

    code = "equipment_not_available"
    default_message = "The equipment is not available."


class EquipmentOnLoan(Conflict):
    """Raised when an action needs the unit back first (placement, transfer, retirement, second loan)."""

    code = "equipment_on_loan"
    default_message = "The equipment is on loan."


class EquipmentNotOnLoan(Conflict):
    """Raised when a return or extension finds no active loan."""

    code = "equipment_not_on_loan"
    default_message = "The equipment is not on loan."


class EquipmentDowntimeBookingConflict(Conflict):
    """Reserving bookings overlap the window a condition change would open; ``details`` names each one
    (field ``equipment_bookings.<id>``, code ``booking_overlaps_downtime``), as the downtime API does.

    Resend with ``cancel_conflicting_bookings: true`` to cancel them in the same transaction.
    """

    code = "downtime_booking_conflict"
    default_message = "Bookings overlap this downtime. Cancel them or set an earlier expected end."


class ReservationConflict(Conflict):
    """Raised when items cannot be reserved for a window; ``details`` names each item and why."""

    code = "booking_conflict"
    default_message = "One or more items cannot be reserved for that period."


class ReservationNotOpen(Conflict):
    """Raised when a reservation change finds no reserved line to act on."""

    code = "reservation_not_open"
    default_message = "This reservation has no open (reserved) lines."


class LoanIdempotencyKeyReuse(ValidationFailed):
    """Raised when an Idempotency-Key is replayed with a different request body."""

    code = "idempotency_key_reuse"
    default_message = "This Idempotency-Key was already used with a different request."


class LoanIdempotencyKeyRequired(BadRequest):
    code = "idempotency_key_required"
    default_message = "Send an Idempotency-Key header with this request."


class InvalidIdempotencyKey(BadRequest):
    """Raised when the Idempotency-Key header is not a UUID (request standard WRT-8)."""

    code = "invalid_idempotency_key"
    default_message = "Idempotency-Key must be a UUID."


class EquipmentNotConnectable(Conflict):
    """Raised when a unit has no known place, or neither unit is on a bench."""

    code = "equipment_not_connectable"
    default_message = "These units cannot be connected where they are."


class EquipmentAlreadyConnected(Conflict):
    """Raised when an active connection already joins these units, type and ports with other labels."""

    code = "equipment_already_connected"
    default_message = "These units are already connected this way. Change that connection, or use other ports."


class EquipmentConnectionReversed(Conflict):
    """Raised when the units are already connected the other way round with the same type."""

    code = "equipment_connection_reversed"
    default_message = "These units are already connected in the other direction. Disconnect that connection first."


class EquipmentConnectionEnded(Conflict):
    """Raised when a change targets a connection that has ended."""

    code = "equipment_connection_ended"
    default_message = "This connection has ended and cannot be changed."


class SkuAlreadyExists(Conflict):
    """Raised when an active equipment record already uses the requested SKU."""

    code = "sku_already_exists"
    default_message = "SKU already exists."


__all__ = [
    "EquipmentAlreadyAssigned",
    "EquipmentAlreadyConnected",
    "EquipmentAlreadyPlaced",
    "EquipmentConnectionEnded",
    "EquipmentConnectionReversed",
    "EquipmentDowntimeBookingConflict",
    "EquipmentInUse",
    "EquipmentNotAvailable",
    "EquipmentNotConnectable",
    "EquipmentNotOnLoan",
    "EquipmentOnLoan",
    "InvalidEquipmentStatus",
    "InvalidIdempotencyKey",
    "LoanIdempotencyKeyRequired",
    "LoanIdempotencyKeyReuse",
    "ReservationConflict",
    "ReservationNotOpen",
    "SkuAlreadyExists",
]
