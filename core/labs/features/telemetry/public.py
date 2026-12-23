"""Supported telemetry entry points for other features."""

from .application.gateway_link import DiscoveredDevice, DiscoveryResult, gateway_config, record_discoveries
from .application.ingest import IngestOperation, IngestReading, IngestResult, ingest_samples
from .contracts import Placement, TargetRef
from .queries import resolve_placement
from .queries.latest import CurrentConditions, current_conditions, room_feed_power
from .queries.levels import room_levels, worst

__all__ = (
    "CurrentConditions",
    "DiscoveredDevice",
    "DiscoveryResult",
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
    "room_feed_power",
    "room_levels",
    "worst",
)
