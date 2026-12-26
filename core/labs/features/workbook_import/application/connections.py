"""Connection rows: what is connected to what (equipment public commands only; docs/spec.md section 9)."""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass

from django.db.models import Q

from core.labs.features.equipment.public import (
    ConnectEquipmentInput,
    EquipmentConnectionReversed,
    connect_equipment,
    lock_units,
    lock_units_for_connections,
    update_connection,
)
from core.labs.models import Equipment
from core.labs.models.resource.equipment.connection import EquipmentConnection, EquipmentConnectionType

from .context import ImportRun, Row

# (source id, target id, type): one or more connections, told apart by their ports.
Link = tuple[int, int, str]
Ports = tuple[str, str]
_LABELS = ("source_port", "target_port", "cable_label", "note")


@dataclass(frozen=True, slots=True)
class _Stored:
    pk: int
    source_port: str
    target_port: str
    cable_label: str
    note: str

    @property
    def ports(self) -> Ports:
        return self.source_port, self.target_port


def _row_ports(row: Row) -> Ports:
    return row.get("source_port", ""), row.get("target_port", "")


def _identity(row: Row) -> tuple[str, ...] | None:
    ends = [row.get(key) for key in ("source", "target", "connection_type")]
    # A row with an unreadable cell already has its own error; what is left of it may look like another row.
    if row.failed or None in ends:
        return None
    return ends[0].casefold(), ends[1].casefold(), ends[2], *_row_ports(row)


def _filled(ports: Ports, stored: _Stored) -> Ports | None:
    """The ports after the row fills the blanks of ``stored``, or ``None`` when both name a port and they differ."""
    pairs = list(zip(ports, stored.ports, strict=True))
    if any(ours and theirs and ours != theirs for ours, theirs in pairs):
        return None
    source_port, target_port = (ours or theirs for ours, theirs in pairs)
    return source_port, target_port


@dataclass(slots=True)
class _LinkPlan:
    """Which stored connection each row means, for one pair of units and one type. Row order plays no part.

    ``matches``: by the row's ports. ``unclear``: ports of rows that fit no single connection. ``left``: stored
    connections that no row means.
    """

    matches: dict[Ports, _Stored]
    unclear: set[Ports]
    left: list[_Stored]


def _plan(rows: set[Ports], stored: list[_Stored]) -> _LinkPlan:
    """Equal ports first; then a blank port may stand for any, if exactly one row and one connection fit each other.

    A fit that would give a connection the ports of another row or of another connection is none: those are two.
    """
    by_ports = {item.ports: item for item in stored}
    matches = {ports: by_ports[ports] for ports in rows if ports in by_ports}
    open_rows = rows - matches.keys()
    open_stored = [item for item in stored if item.ports not in rows]

    def fits(ports: Ports, item: _Stored) -> bool:
        filled = _filled(ports, item)
        return filled is not None and filled not in rows - {ports} and filled not in by_ports.keys() - {item.ports}

    options = {ports: [item for item in open_stored if fits(ports, item)] for ports in open_rows}
    wanted = Counter(item.pk for items in options.values() for item in items)
    unclear = {ports for ports, items in options.items() if len(items) > 1 or any(wanted[i.pk] > 1 for i in items)}
    matches.update({ports: items[0] for ports, items in options.items() if items and ports not in unclear})
    meant = {item.pk for item in matches.values()}
    return _LinkPlan(matches, unclear, [item for item in stored if item.pk not in meant])


def _ports_text(stored: _Stored) -> str:
    if not any(stored.ports):
        return "no ports named"
    return " to ".join(port or "port not named" for port in stored.ports)


class ConnectionCounter:
    """Says on a placement row that moving the unit ends its connections, as the app does before a move."""

    def __init__(self, run: ImportRun) -> None:
        self.run = run
        self._connected: set[int] | None = None

    def active(self, equipment_id: int) -> int:
        """Active connections of a unit that had one when the import began to place units, else 0 without a query."""
        if self._connected is None:
            ends = EquipmentConnection.objects.filter(disconnected_at__isnull=True).values_list(
                "source_id", "target_id"
            )
            self._connected = {pk for pair in ends for pk in pair}
        if equipment_id not in self._connected:
            return 0
        return EquipmentConnection.objects.filter(
            Q(source_id=equipment_id) | Q(target_id=equipment_id), disconnected_at__isnull=True
        ).count()

    def warn_if_ended(self, row: Row, equipment_id: int, before: int, *, key: str) -> None:
        ended = before - self.active(equipment_id) if before else 0
        if ended:
            connections = "1 connection" if ended == 1 else f"{ended} connections"
            self.run.row_warning(
                row,
                f"Moving this unit ends {connections}. A row in the Connections sheet connects it again at its new "
                "place; leave the row out if the cable was unplugged.",
                key=key,
                code="connections_ended",
            )


def lock_named_units(run: ImportRun) -> None:
    """With a Connections sheet, lock every existing unit the workbook names before any space is written.

    Lock order of the equipment feature: units, then places, then placements. Without this, the import would hold a bench
    from an earlier sheet while it waits for a unit that someone is moving to that bench.
    """
    if not run.rows("connections"):
        return
    named = {
        ("equipment", "sku"),
        ("bench_placements", "equipment"),
        ("connections", "source"),
        ("connections", "target"),
    }
    found = {run.catalog.peek(Equipment, "sku", row.get(key)) for sheet, key in named for row in run.rows(sheet)}
    lock_units({pk for pk in found if pk is not None})


def import_connections(run: ImportRun) -> None:
    """Connect units, and in update mode change labels. It never disconnects: a missing row changes nothing.

    Race guard: every unit in the sheet and its placement are locked first, in primary-key order, so no connection of
    these units can be added, or ended by a move, before the import commits. ``connect_equipment`` keeps its own guards.
    """
    rows = run.rows("connections")
    if not rows:
        return
    catalog = run.catalog

    named: dict[Link, set[Ports]] = {}
    for row in rows:
        source, target = (catalog.peek(Equipment, "sku", row.get(key)) for key in ("source", "target"))
        connection_type = row.get("connection_type")
        if not row.failed and None not in (source, target, connection_type):
            named.setdefault((source, target, connection_type), set()).add(_row_ports(row))
    unit_ids = {pk for source, target, _ in named for pk in (source, target)}
    lock_units_for_connections(unit_ids)

    stored: dict[Link, list[_Stored]] = {}
    for source, target, connection_type, *values in (
        EquipmentConnection.objects.filter(
            source_id__in=unit_ids, target_id__in=unit_ids, disconnected_at__isnull=True
        )
        .order_by("pk")
        .values_list(
            "source_id", "target_id", "connection_type", "pk", "source_port", "target_port", "cable_label", "note"
        )
    ):
        stored.setdefault((source, target, connection_type), []).append(_Stored(*values))
    plans = {link: _plan(ports, stored.get(link, [])) for link, ports in named.items()}
    connected_in_row: dict[Link, int] = {}
    unplaced = {
        tag.casefold(): row.number
        for row in run.rows("bench_placements")
        if row.failed and (tag := row.get("equipment")) is not None
    }

    def update(row: Row, item: _Stored, label: str) -> str:
        changes = {
            key: value for key in _LABELS if (value := row.get(key)) is not None and value != getattr(item, key)
        }
        if not changes:
            return "existing"
        if not run.upsert:
            raise run.fail(
                row,
                f"These units already have this {label} connection with other details. "
                "Import with Update existing to change them.",
                key=next(iter(changes)),
                code="already_exists",
            )
        update_connection(item.pk, changes, actor=run.actor)
        return "updated"

    def connection(row: Row) -> str:
        source = catalog.one(row, "source", Equipment, "sku", row.get("source"))
        target = catalog.one(row, "target", Equipment, "sku", row.get("target"))
        if source == target:
            raise run.fail(row, "Choose two different units.", key="target", code="same_unit")
        connection_type = row.get("connection_type")
        label = str(EquipmentConnectionType(connection_type).label)
        link, ports = (source, target, connection_type), _row_ports(row)
        plan = plans[link]
        if ports in plan.unclear:
            raise run.fail(
                row,
                f"It is not clear which {label} connection of these units this row means. Fill From Port and To Port in "
                "the file and in the app, so that they match.",
                key="source_port",
                code="ambiguous_reference",
            )
        if (item := plan.matches.get(ports)) is not None:
            return update(row, item, label)
        for key in ("source", "target"):
            if (number := unplaced.get(row.get(key).casefold())) is not None:
                raise run.fail(
                    row,
                    f"'{row.get(key)}' is in Bench Placements row {number}, which has errors; fix that row first.",
                    key=key,
                    code="depends_on_failed_row",
                )
        if plan.left:
            run.row_warning(
                row,
                f"These units already have a {label} connection ({_ports_text(plan.left[0])}); this row adds another "
                "one. To change a port, edit the connection in the app instead.",
                key="source_port",
                code="adds_connection",
            )
        labels = {key: row.get(key, "") for key in _LABELS}
        try:
            connect_equipment(ConnectEquipmentInput(source, target, connection_type, **labels), actor=run.actor)
        except EquipmentConnectionReversed as error:
            number = connected_in_row.get((target, source, connection_type))
            message = (
                f"Row {number} connects these units the other way round. Keep one of them." if number else str(error)
            )
            raise run.fail(row, message, key="source", code=error.code) from error
        connected_in_row.setdefault(link, row.number)
        return "created"

    run.each("connections", connection, natural_key="source", identity_for=_identity)


__all__ = ["ConnectionCounter", "import_connections", "lock_named_units"]
