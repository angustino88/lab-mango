"""Find station types stored as "Other / unspecified" whose name says what they are, and optionally repair them.

Types created by name alone (the reference-data API, the workbook import) used to keep the generic kind, so a
"42U Test Rack" was not a rack: no rack units, and its benches did not use the rack model's compartments. New
types now read the kind from the name (``StationType.normalize``); this repairs the ones stored before.

It runs by itself, once per database, with the startup reference-data provisioning
(``provision_station_type_kinds``); ``classify_station_types`` lists or repairs by hand.
"""

from dataclasses import dataclass, field

from django.core.exceptions import ValidationError
from django.db import DEFAULT_DB_ALIAS, transaction

from core.labs.models.resource.location.station import Station, StationKind, StationType
from core.reference_data.models import SeededReferenceList

from .services import update_station, update_station_type
from .station_kind import classify_station_type

STATION_TYPE_KINDS_KEY = "labs.station_type_kind_from_name"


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
        if fix:
            _repair(row, actor)
    return rows


def _repair(row: TypeKindRow, actor) -> None:
    """Set the type's kind, then each station's rack height; a station that cannot take it is skipped."""
    units = row.default_rack_units
    try:
        update_station_type(type_id=row.type_id, actor=actor, kind=row.kind, default_rack_units=units)
    except ValidationError as error:
        row.fixes.append(f"skipped type: {'; '.join(error.messages)}")
        return
    row.fixes.append(f"kind set to {row.kind}" + (f", {units} U" if units else ""))
    if not units:
        return
    for station_id in Station.objects.filter(type_id=row.type_id, rack_units__isnull=True).values_list(
        "pk", flat=True
    ):
        try:
            update_station(station_id=station_id, actor=actor, rack_units=units)
        except ValidationError as error:
            row.fixes.append(f"skipped station #{station_id}: {'; '.join(error.messages)}")
            continue
        row.fixes.append(f"station #{station_id} rack_units set to {units}")


def provision_station_type_kinds(*, using: str) -> None:
    """Startup provisioning step: repair the stored types once per database, so nobody runs a command.

    Once only (a ``SeededReferenceList`` marker), so a kind someone sets by hand later is never replaced; new
    types are read from their name as they are created. The commands write through the default database.
    """
    if using != DEFAULT_DB_ALIAS:
        return
    with transaction.atomic():
        _marker, created = SeededReferenceList.objects.select_for_update().get_or_create(
            key=STATION_TYPE_KINDS_KEY, defaults={"model_label": "labs.stationtype", "identity_field": "name"}
        )
        if created:
            audit_station_type_kinds(fix=True)
