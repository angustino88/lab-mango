"""Public surface of the 5S audit feature for other features (leaf facade, no logic)."""

from core.labs.features.five_s_audit.contracts import FiveSTargetScore
from core.labs.features.five_s_audit.exceptions import FiveSAuditError, FiveSAuditNotFoundError
from core.labs.features.five_s_audit.queries.scores import latest_score_for_target

__all__ = [
    "FiveSAuditError",
    "FiveSAuditNotFoundError",
    "FiveSTargetScore",
    "latest_score_for_target",
]
