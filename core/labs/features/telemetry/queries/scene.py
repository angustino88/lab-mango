"""One bounded read for the 3D room view: current values and levels of a room and its stations (§7.5).

Layout (slots, positions, sizes) stays on `/api/labs/rooms/{id}/mapping`; the scene adds what telemetry knows,
keyed by station id. A fixed number of queries whatever the room size; at most `MAX_STATIONS` stations.
"""

from collections import defaultdict
from decimal import Decimal
from typing import Any

from django.utils import timezone

from core.labs.features.telemetry.exceptions import HistoryTooLarge, TargetNotFound
from core.labs.models import Room, Station
from core.labs.models.telemetry import (
    MetricDefinition,
    TelemetryDeviceRole,
    TelemetryLevel,
    TelemetryTarget,
    TelemetryTargetType,
)

from .devices import list_devices
from .health import connectivity
from .levels import fresh_readings, load_thresholds, metric_states, target_levels, thresholds_version, worst

MAX_STATIONS = 200


def _capacity(value) -> Decimal | None:
    return Decimal(value) if value else None


def room_scene(*, room_id: int, include_devices: bool = True) -> dict[str, Any]:
    """The room scene; without `include_devices` (dashboard readers) `devices` is empty and `gateway` null."""
    room = Room.objects.filter(pk=room_id).first()
    if room is None:
        raise TargetNotFound()
    stations = list(Station.objects.filter(room_id=room_id).order_by("pk")[: MAX_STATIONS + 1])
    if len(stations) > MAX_STATIONS:
        raise HistoryTooLarge(f"This room has more than {MAX_STATIONS} stations.")
    now = timezone.now()
    metrics = {metric.key: metric for metric in MetricDefinition.objects.all()}
    thresholds = load_thresholds()
    readings = [reading for reading in fresh_readings(now=now) if reading.room_id == room_id]
    room_target = TelemetryTarget.objects.filter(room_id=room_id).values_list("pk", flat=True).first()

    room_metrics = metric_states(
        readings,
        metrics=metrics,
        thresholds=thresholds,
        target_id=room_target,
        station_id=None,
        room_id=room_id,
        capacity=_capacity(room.power_capacity_w),
    )
    per_station = defaultdict(list)
    for reading in readings:
        if reading.station_id is not None:
            per_station[reading.station_id].append(reading)
    station_targets = dict(
        TelemetryTarget.objects.filter(station_id__in=[station.pk for station in stations]).values_list(
            "station_id", "pk"
        )
    )
    levels = target_levels(readings, metrics=metrics, thresholds=thresholds)
    child_types = dict(TelemetryTarget.objects.filter(pk__in=levels.keys()).values_list("pk", "target_type"))

    station_rows = []
    for station in stations:
        items = per_station.get(station.pk, [])
        states = metric_states(
            items,
            metrics=metrics,
            thresholds=thresholds,
            target_id=station_targets.get(station.pk),
            station_id=station.pk,
            room_id=room_id,
            capacity=_capacity(station.power_capacity_w),
        )
        children = {reading.target_id for reading in items} - {station_targets.get(station.pk)}
        station_rows.append(
            {
                "id": station.pk,
                "name": station.name or station.sku,
                "metrics": states,
                "level": worst(state.level for state in states.values()),
                "children": {
                    "benches_with_telemetry": sum(
                        1 for pk in children if child_types.get(pk) == TelemetryTargetType.BENCH
                    ),
                    "equipment_with_telemetry": sum(
                        1 for pk in children if child_types.get(pk) == TelemetryTargetType.EQUIPMENT
                    ),
                    "worst_level": worst(levels.get(pk, TelemetryLevel.UNKNOWN) for pk in children),
                },
            }
        )

    devices = list(list_devices(room_id=room_id)) if include_devices else []
    for device in devices:
        device.live_connectivity = connectivity(device, now=now)
    gateway = next((device for device in devices if device.role == TelemetryDeviceRole.GATEWAY), None)
    return {
        "room": {
            "id": room.pk,
            "name": room.name or room.sku,
            "metrics": room_metrics,
            "level": worst(state.level for state in room_metrics.values()),
        },
        "stations": station_rows,
        "devices": [device for device in devices if device.role == TelemetryDeviceRole.SOURCE],
        "gateway": gateway,
        "thresholds_version": thresholds_version(),
    }


__all__ = ["MAX_STATIONS", "room_scene"]
