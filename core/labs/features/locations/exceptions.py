"""Stable location business errors."""


from core.common.domain.errors import Conflict


class LocationConflict(Conflict):
    """Raised when a location command conflicts with current domain state."""

    code = "location_conflict"


class RoomConflict(LocationConflict):
    """Raised when a room layout or room lifecycle command conflicts."""

    code = "room_conflict"


class InvalidLocationTransition(LocationConflict):
    """A lifecycle change the transition table does not allow (409 ``invalid_state_transition``, ACT-3)."""

    code = "invalid_state_transition"
    default_message = "The lifecycle status cannot change this way."


__all__ = ["InvalidLocationTransition", "LocationConflict", "RoomConflict"]
