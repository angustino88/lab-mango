"""Stable key locker business errors (codes are API-visible)."""

from core.common.domain.errors import BadRequest, Conflict, Forbidden, ValidationFailed


class KeyPermissionDenied(Forbidden):
    """The actor neither owns the reservation nor operates the lab."""

    code = "permission_denied"


class KeyBookingRejected(ValidationFailed):
    """The reservation breaks a booking rule. The ``reason`` detail's ``code`` is stable:

    ``key_disabled``, ``starts_in_past``, ``too_short``, ``too_long``, ``beyond_horizon``, ``too_many_active``,
    ``key_checked_out``.
    """

    code = "key_booking_rejected"


class KeyBookingOverlap(Conflict):
    """Another active reservation of the key overlaps the requested time."""

    code = "key_booking_overlap"
    default_message = "The key is already reserved during this time."


class KeyBookingNotCancellable(Conflict):
    """The reservation has ended or the key was already collected."""

    code = "key_booking_not_cancellable"


class KeyCustodyConflict(Conflict):
    """The key's custody changed: it is already out, the loan is closed, or the reservation cannot be collected."""

    code = "key_custody_conflict"


class KeyCheckoutRejected(ValidationFailed):
    """A walk-in checkout breaks a custody rule. The ``reason`` detail's ``code``: ``key_disabled``, ``due_in_past``,
    ``too_long``, ``overlaps_booking``, ``holder_missing``.
    """

    code = "key_checkout_rejected"


class KeyInventoryConflict(Conflict):
    """A locker name, key code or slot is already taken."""

    code = "key_inventory_conflict"


class KeyDisableBlocked(Conflict):
    """The key has upcoming reservations; pass ``cancel_bookings`` to cancel them while disabling."""

    code = "key_has_upcoming_bookings"


class KeyIdempotencyKeyReuse(ValidationFailed):
    """The Idempotency-Key was already used for another request."""

    code = "idempotency_key_reuse"


class KeyDeviceRejected(Forbidden):
    """A device report was refused: unknown device, no secret configured, vendor without push, or a bad signature.
    One code for all, so the endpoint does not reveal which devices exist."""

    code = "key_device_rejected"
    default_message = "The device report was refused."


class KeyDeviceDisabled(Conflict):
    """The device is set to ``disabled`` in Lab Mango; its reports are refused until an operator re-enables it."""

    code = "key_device_disabled"
    default_message = "This locker device is disabled in Lab Mango."


class KeyDevicePayloadInvalid(BadRequest):
    """The signed body could not be read as device events."""

    code = "key_device_payload_invalid"


class KeyObservationNotInReview(Conflict):
    """Only a report waiting for review can be resolved."""

    code = "key_observation_not_in_review"
    default_message = "This report does not need review."


__all__ = [
    "KeyDeviceDisabled",
    "KeyDevicePayloadInvalid",
    "KeyDeviceRejected",
    "KeyObservationNotInReview",
    "KeyBookingNotCancellable",
    "KeyBookingOverlap",
    "KeyBookingRejected",
    "KeyCheckoutRejected",
    "KeyCustodyConflict",
    "KeyDisableBlocked",
    "KeyIdempotencyKeyReuse",
    "KeyInventoryConflict",
    "KeyPermissionDenied",
]
