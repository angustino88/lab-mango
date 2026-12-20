"""Types other apps use with ``core.websocket.public``."""

from enum import Enum


class TeamsAudience(str, Enum):
    USER = "user"  # one person's private chat (verified Microsoft Entra identity)
    CHANNEL = "channel"  # a team channel the flow maps from the channel name


class TeamsChannel(str, Enum):
    """Team channels a message can go to; the Power Automate flow maps each name to a Teams channel."""

    LAB_OPERATIONS = "lab_operations"  # telemetry alerts and other lab-operations events
    LAB_MANAGEMENT = "lab_management"  # reports for lab management (e.g. storage quota)


__all__ = ["TeamsAudience", "TeamsChannel"]
