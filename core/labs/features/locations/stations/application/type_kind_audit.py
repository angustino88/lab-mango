"""Repair station types stored as "Other / unspecified" whose name says what they are, once, at startup.

Types created by name alone (the reference-data API, the workbook import) used to keep the generic kind, so a
"42U Test Rack" was not a rack: no rack units, and its benches did not use the rack model's compartments. New
types now read the kind from the name (``StationType.normalize``), and anyone can change a type's kind in the
station form; this repairs the types stored before, with the startup reference-data provisioning.
"""

import logging

from django.core.exceptions import ValidationError
from django.db import DEFAULT_DB_ALIAS, transaction

from core.labs.models.resource.location.station import StationKind, StationType
from core.reference_data.models import SeededReferenceList

from .services import update_station_type
from .station_kind import classify_station_type

STATION_TYPE_KINDS_KEY = "labs.station_type_kind_from_name"
logger = logging.getLogger(__name__)


def provision_station_type_kinds(*, using: str) -> None:
    """Give each generic type with no rack height the kind its name says (and a rack's height, which its
    stations with none then take), through ``update_station_type`` so every rule applies.

    Once per database (a ``SeededReferenceList`` marker), so a kind someone sets later is never replaced. A type
    that cannot take the change is skipped and logged; startup never fails on it.
    """
    if using != DEFAULT_DB_ALIAS:
        return
    with transaction.atomic():
        _marker, created = SeededReferenceList.objects.select_for_update().get_or_create(
            key=STATION_TYPE_KINDS_KEY, defaults={"model_label": "labs.stationtype", "identity_field": "name"}
        )
        if not created:
            return
        generic = StationType.objects.filter(kind=StationKind.GENERIC, default_rack_units__isnull=True)
        for type_id, name in generic.order_by("pk").values_list("pk", "name"):
            kind, units = classify_station_type(name)
            if kind == StationKind.GENERIC:
                continue
            try:
                update_station_type(type_id=type_id, actor=None, kind=kind, default_rack_units=units)
            except ValidationError as error:
                logger.warning("Station type #%s kept as generic: %s", type_id, "; ".join(error.messages))
