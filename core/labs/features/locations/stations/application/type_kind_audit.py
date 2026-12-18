"""Find station types stored as "Other / unspecified" whose name says what they are, and optionally repair them.

Types created by name alone (the reference-data API, the workbook import) used to keep the generic kind, so a
"42U Test Rack" was not a rack: no rack units, and its benches did not use the rack model's compartments. New
types now read the kind from the name (``StationType.normalize``); this repairs the ones stored before.
"""

from dataclasses import dataclass, field

from core.labs.models.resource.location.station import Station, StationKind, StationType

from .services import update_station, update_station_type
from .station_kind import classify_station_type


@dataclass
class TypeKindRow:
    type_id: int
    name: str
    kind: str
    default_rack_units: int | None
    fixes: list[str] = field(default_factory=list)


def audit_station_type_kinds(*, fix: bool = False, type_ids: tuple[int, ...] = (), actor=None) -> list[TypeKindRow]:
    """List generic types whose name reads as another kind. With ``fix``: set that kind (and a rack's height),
    and give each station of a repaired rack type that has no rack height the type's height.

    Only generic types with no height are touched, so a kind someone chose is never replaced. Each change goes
    through ``update_station_type`` / ``update_station``, which lock the row and keep every rule."""
    types = StationType.objects.filter(kind=StationKind.GENERIC, default_rack_units__isnull=True).order_by("pk")
    if type_ids:
        types = types.filter(pk__in=type_ids)
    rows = []
    for station_type in types:
        kind, units = classify_station_type(station_type.name)
        if kind == StationKind.GENERIC:
            continue
        row = TypeKindRow(station_type.pk, station_type.name, kind, units)
        rows.append(row)
        if not fix:
            continue
        update_station_type(type_id=station_type.pk, actor=actor, kind=kind, default_rack_units=units)
        row.fixes.append(f"kind set to {kind}" + (f", {units} U" if units else ""))
        if not units:
            continue
        for station_id in Station.objects.filter(type_id=station_type.pk, rack_units__isnull=True).values_list(
            "pk", flat=True
        ):
            update_station(station_id=station_id, actor=actor, rack_units=units)
            row.fixes.append(f"station #{station_id} rack_units set to {units}")
    return rows
