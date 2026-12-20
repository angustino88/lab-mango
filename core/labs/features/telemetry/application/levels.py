"""Evaluate and store each target's level; publish and alert on changes (proposal §7.4, §7.5, §12).

Runs from the beat task `labs.telemetry.sweep` (every minute, so a target whose data stops goes `unknown`) and
soon after ingest (nudged, deduplicated). Levels of rooms and stations combine everything placed inside them
(as the scene shows them); other targets use their own channels. Race guard: all stored levels are locked
(`select_for_update`) for the comparison and write, so two concurrent evaluations cannot both report the same
change; a rerun with unchanged data changes nothing.
"""

from collections import defaultdict
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal

from django.db import transaction
from django.utils import timezone

from core.labs.features.telemetry.contracts import Placement, TargetRef
from core.labs.models import Room, Station
from core.labs.models.telemetry import MetricDefinition, TelemetryLevel, TelemetryTarget, TelemetryTargetLevel

from ..queries.levels import fresh_readings, load_thresholds, metric_states, target_levels, worst
from ..queries.placement import resolve_placement
from .alerts import notify_operators
from .live import publish_level_change
from .targets import ensure_target


@dataclass(frozen=True, slots=True)
class LevelChange:
    target_id: int
    previous: str
    level: str


def _desired_levels(now: datetime) -> dict[int, str]:
    metrics = {metric.key: metric for metric in MetricDefinition.objects.all()}
    thresholds = load_thresholds()
    readings = fresh_readings(now=now)
    desired = dict(target_levels(readings, metrics=metrics, thresholds=thresholds))
    per_room, per_station = defaultdict(list), defaultdict(list)
    for reading in readings:
        per_room[reading.room_id].append(reading)
        if reading.station_id is not None:
            per_station[reading.station_id].append(reading)
    capacities = {
        ("room", pk): capacity
        for pk, capacity in Room.objects.filter(pk__in=per_room).values_list("pk", "power_capacity_w")
    } | {
        ("station", pk): capacity
        for pk, capacity in Station.objects.filter(pk__in=per_station).values_list("pk", "power_capacity_w")
    }
    for kind, groups in (("room", per_room), ("station", per_station)):
        for resource_id, items in groups.items():
            target = ensure_target(TargetRef(type=kind, id=resource_id))
            capacity = capacities.get((kind, resource_id))
            states = metric_states(
                items,
                metrics=metrics,
                thresholds=thresholds,
                target_id=target.pk,
                station_id=resource_id if kind == "station" else None,
                room_id=items[0].room_id,
                capacity=Decimal(capacity) if capacity else None,
            )
            desired[target.pk] = worst(state.level for state in states.values())
    return desired


@transaction.atomic
def evaluate_levels(*, now: datetime | None = None) -> list[LevelChange]:
    now = now or timezone.now()
    desired = _desired_levels(now)
    stored = {row.target_id: row for row in TelemetryTargetLevel.objects.select_for_update()}
    changes: list[LevelChange] = []
    for target_id in set(desired) | set(stored):
        level = desired.get(target_id, TelemetryLevel.UNKNOWN)
        row = stored.get(target_id)
        previous = row.level if row is not None else TelemetryLevel.UNKNOWN
        if row is None:
            if level == TelemetryLevel.UNKNOWN:
                continue
            TelemetryTargetLevel.objects.create(target_id=target_id, level=level, changed_at=now, evaluated_at=now)
        elif level != previous:
            row.level, row.changed_at, row.evaluated_at = level, now, now
            row.save(update_fields=["level", "changed_at", "evaluated_at"])
        if level != previous:
            changes.append(LevelChange(target_id=target_id, previous=previous, level=level))
    if changes:
        _announce(changes)
    return changes


def _announce(changes: list[LevelChange]) -> None:
    targets = {
        target.pk: target
        for target in TelemetryTarget.objects.filter(pk__in=[change.target_id for change in changes]).select_related(
            "room", "station", "bench", "equipment"
        )
    }
    placements: dict[int, Placement] = resolve_placement(target_ids=targets.keys())
    for change in changes:
        target = targets.get(change.target_id)
        if target is None:
            continue
        publish_level_change(
            target_type=target.target_type,
            target_id=target.resource_id,
            placement=placements.get(target.pk),
            level=change.level,
            previous=change.previous,
        )
        if change.level == TelemetryLevel.CRITICAL:
            resource = getattr(target, target.target_type, None)
            name = (getattr(resource, "name", "") or getattr(resource, "sku", "")) if resource else str(target)
            placement = placements.get(target.pk)
            path = f"/dashboard/3d?room={placement.room_id}" if placement else "/telemetry/devices"
            notify_operators(
                message=f"{name}: telemetry critical",
                details=f"Level changed from {change.previous} to critical. Check its temperature, humidity or power.",
                action_path=path,
                teams={
                    "event_type": "telemetry.critical",
                    "title": f"{name}: telemetry critical",
                    "summary": "Check its temperature, humidity or power.",
                    "tone": "danger",
                    "facts": [
                        ("Resource", name),
                        ("Type", target.target_type.replace("_", " ").capitalize()),
                        ("Level", f"{change.previous} → critical"),
                    ],
                    "action": ("Open dashboard", path),
                    "data": {
                        "resource": name,
                        "resource_type": target.target_type,
                        "previous_level": change.previous,
                        "level": change.level,
                    },
                },
            )


__all__ = ["LevelChange", "evaluate_levels"]
