"""Supported telemetry entry points for other features."""

from .application.discoveries import DiscoveredDevice, DiscoveryOutcome, record_discoveries
from .application.ingest import IngestOperation, IngestReading, IngestResult, ingest_samples
from .contracts import Placement, TargetRef
from .queries import resolve_placement
from .queries.gateway_config import gateway_config
from .queries.latest import CurrentConditions, current_conditions

__all__ = (
    "CurrentConditions",
    "DiscoveredDevice",
    "DiscoveryOutcome",
    "IngestOperation",
    "IngestReading",
    "IngestResult",
    "Placement",
    "TargetRef",
    "current_conditions",
    "gateway_config",
    "ingest_samples",
    "record_discoveries",
    "resolve_placement",
)
