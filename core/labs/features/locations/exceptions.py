"""Stable location business errors."""


from core.common.domain.errors import Conflict, DetailMessage


class LocationConflict(Conflict):
    """Raised when a location command conflicts with current domain state."""

    code = "location_conflict"


class RoomConflict(LocationConflict):
    """Raised when a room layout or room lifecycle command conflicts."""

    code = "room_conflict"


class LocationAlreadyExists(LocationConflict):
    """A unique value (SKU, slot, slot code, position, type name) is already taken (409 ``already_exists``).

    ``field`` names the request field that holds the taken value, in ``details`` with code ``already_exists``.
    """

    code = "already_exists"
    default_message = "A resource with this value already exists."

    def __init__(self, message: str | None = None, *, field: str) -> None:
        text = message or self.default_message
        super().__init__(text, details={field: DetailMessage(text, "already_exists")})
        self.field = field


class InvalidLocationTransition(LocationConflict):
    """A lifecycle change the transition table does not allow (409 ``invalid_state_transition``, ACT-3)."""

    code = "invalid_state_transition"
    default_message = "The lifecycle status cannot change this way."


__all__ = ["InvalidLocationTransition", "LocationAlreadyExists", "LocationConflict", "RoomConflict"]
