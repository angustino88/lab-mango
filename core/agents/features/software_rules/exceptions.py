"""Stable business errors of software rules."""

from core.common.domain.errors import Conflict, NotFound


class SoftwareRuleNotFound(NotFound):
    code = "not_found"
    default_message = "No such software rule."


class SoftwareRuleEnded(Conflict):
    code = "rule_ended"
    default_message = "This rule was changed or ended meanwhile. Load it again."


class SoftwareRuleNotInForce(Conflict):
    code = "invalid_state_transition"
    default_message = "This rule has ended."


class SoftwareRuleOverlap(Conflict):
    code = "rule_overlap"
    default_message = "Another rule already covers this package on these computers."


__all__ = ["SoftwareRuleEnded", "SoftwareRuleNotFound", "SoftwareRuleNotInForce", "SoftwareRuleOverlap"]
