"""The Connections sheet: connect units, match what is already connected, change labels, export."""

from __future__ import annotations

import io
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from threading import Event
from time import monotonic, sleep
from typing import Any

import pytest
from django.db import connection, connections, transaction
from django.test.utils import CaptureQueriesContext
from openpyxl import load_workbook
from rest_framework.test import APIClient

from core.labs.features.equipment.public import (
    ConnectEquipmentInput,
    PlaceEquipmentInput,
    connect_equipment,
    place_equipment,
)
from core.labs.features.workbook_import.queries import export
from core.labs.models import Bench, Equipment
from core.labs.models.resource.equipment.assignment import EquipmentAssignment
from core.labs.models.resource.equipment.connection import EquipmentConnection, EquipmentConnectionType

from .conftest import APPLY_URL, CHECK_URL, TEMPLATE_URL, build_xlsx, upload

pytestmark = pytest.mark.django_db

EXPORT_URL = "/api/labs/workbook-imports/export"
HEADERS = ["From Asset Tag *", "To Asset Tag *", "Type *", "From Port", "To Port", "Cable Label", "Note"]
DC, AC, USB = "DC power", "AC power", "USB"


def _lab(connections: list[list[Any]], *, units: tuple[str, ...] = ("PSU", "ECU", "DBG")) -> dict[str, Any]:
    """Two benches; every unit on BN-1; PC-S in the store room; LOOSE without a place."""
    tags = [*units, "PC-S", "LOOSE"]
    return {
        "Rooms": (["Asset Tag"], [["RM-1"]]),
        "Benches": (["Asset Tag", "Name"], [["BN-1", "Bench 1"], ["BN-2", "Bench 2"]]),
        "Equipment Kinds": (["Category", "Name"], [["Power", "Supply"]]),
        "Equipment": (
            ["Asset Tag", "Category", "Kind", "Storage Room"],
            [[tag, "Power", "Supply", "RM-1" if tag == "PC-S" else None] for tag in tags],
        ),
        "Bench Placements": (["Bench Asset Tag", "Equipment Asset Tag"], [["BN-1", tag] for tag in units]),
        "Connections": _sheet(connections),
    }


def _sheet(rows: list[list[Any]]) -> tuple[list[str], list[list[Any]]]:
    return HEADERS, [row + [None] * (len(HEADERS) - len(row)) for row in rows]


def _post(client, sheets, *, apply=False, mode="create"):
    data = sheets if isinstance(sheets, bytes) else build_xlsx(sheets)
    return client.post(APPLY_URL if apply else CHECK_URL, {"file": upload(data), "mode": mode}, format="multipart")


def _report(response) -> dict[str, Any]:
    assert response.status_code == 200, response.json()
    return response.json()["data"]


def _counts(response, key="connections") -> tuple[int, int, int, int]:
    sheet = next(sheet for sheet in _report(response)["sheets"] if sheet["key"] == key)
    return sheet["created"], sheet["updated"], sheet["existing"], sheet["failed"]


def _problems(response, sheet="Connections") -> list[tuple[int, str | None, str]]:
    return [(p["row"], p["column"], p["code"]) for p in _report(response)["problems"] if p["sheet"] == sheet]


def _active() -> set[tuple[str, ...]]:
    return set(
        EquipmentConnection.objects.filter(disconnected_at__isnull=True).values_list(
            "source__sku", "target__sku", "connection_type", "source_port", "target_port", "cable_label", "note"
        )
    )


@pytest.fixture()
def lab(admin_client):
    """The lab with one supply line that names its ports, applied."""
    _report(_post(admin_client, _lab([["PSU", "ECU", DC, "CH1", "VBAT", "C-1", "red"]]), apply=True))
    return admin_client


def test_check_saves_nothing_and_apply_connects_units_of_the_same_file(admin_client, admin_user):
    rows = [
        ["PSU", "ECU", DC, "CH1", "+12V", "C-1", "red"],
        ["PSU", "ECU", DC, "CH2", 3],
        ["pc-s", "dbg", "usb"],
        ["DBG", "ECU", "debug"],
    ]
    assert _counts(_post(admin_client, _lab(rows))) == (4, 0, 0, 0)
    assert not EquipmentConnection.objects.exists()

    assert _counts(_post(admin_client, _lab(rows), apply=True)) == (4, 0, 0, 0)
    assert _active() == {
        ("PSU", "ECU", "power", "CH1", "+12V", "C-1", "red"),
        ("PSU", "ECU", "power", "CH2", "3", "", ""),
        ("PC-S", "DBG", "usb", "", "", "", ""),
        ("DBG", "ECU", "debug", "", "", "", ""),
    }
    assert set(EquipmentConnection.objects.values_list("creator", flat=True)) == {admin_user.pk}


def test_every_connection_type_label_is_accepted(admin_client):
    rows = [["PSU", "ECU", str(label)] for label in EquipmentConnectionType.labels]
    assert _counts(_post(admin_client, _lab(rows), apply=True)) == (len(rows), 0, 0, 0)
    assert {row[2] for row in _active()} == set(EquipmentConnectionType.values)


@pytest.mark.parametrize("mode", ["create", "upsert"])
def test_the_same_rows_again_change_nothing(lab, mode):
    before = _active()
    for rows in (
        [["PSU", "ECU", DC, "CH1", "VBAT", "C-1", "red"]],
        [["PSU", "ECU", DC, "CH1", "VBAT"]],  # a blank cell keeps the stored value
        [["PSU", "ECU", DC]],
    ):
        response = _post(lab, {"Connections": _sheet(rows)}, apply=True, mode=mode)
        assert _counts(response) == (0, 0, 1, 0)
        assert _report(response)["problems"] == []
    assert _active() == before


def test_other_labels_update_the_connection_in_update_mode_only(lab):
    changed = {"Connections": _sheet([["PSU", "ECU", DC, "CH1", "VBAT", "C-9"]])}
    assert _problems(_post(lab, changed)) == [(4, "Cable Label", "already_exists")]

    assert _counts(_post(lab, changed, apply=True, mode="upsert")) == (0, 1, 0, 0)
    assert _active() == {("PSU", "ECU", "power", "CH1", "VBAT", "C-9", "red")}
    assert EquipmentConnection.objects.count() == 1


# (ports stored, ports of the rows, ports stored after an import in update mode)
PORT_CASES = {
    "a row fills the ports of the only connection": ([("", "")], [("CH1", "VBAT")], [("CH1", "VBAT")]),
    "a row without ports means the only connection": ([("CH1", "VBAT")], [("", "")], [("CH1", "VBAT")]),
    "equal ports win over a blank one": (
        [("CH1", ""), ("CH1", "VBAT")], [("CH1", ""), ("CH1", "VBAT")], [("CH1", ""), ("CH1", "VBAT")],
    ),
    "a row does not take the ports another row names": (
        [("CH1", "")], [("", "VBAT"), ("CH1", "VBAT")], [("CH1", "VBAT"), ("", "VBAT")],
    ),
    "a row does not take the ports another connection has": (
        [("CH1", "A"), ("", "B")], [("CH1", "A"), ("CH1", "")], [("CH1", "A"), ("CH1", "B")],
    ),
    "a blank row port does not join two connections": (
        [("CH1", "VBAT"), ("", "VBAT")], [("CH1", "")], [("CH1", "VBAT"), ("", "VBAT")],
    ),
    "a new port next to a row without ports": (
        [("CH1", "VBAT")], [("CH2", "IGN"), ("", "")], [("CH1", "VBAT"), ("CH2", "IGN")],
    ),
}  # fmt: skip


@pytest.mark.parametrize("backwards", [False, True])
@pytest.mark.parametrize("case", PORT_CASES)
def test_ports_match_whatever_the_row_order_and_a_second_import_changes_nothing(
    admin_client, admin_user, case, backwards
):
    before, rows, after = PORT_CASES[case]
    _report(_post(admin_client, _lab([]), apply=True))
    units = dict(Equipment.objects.values_list("sku", "pk"))
    for ports in before:
        connect_equipment(ConnectEquipmentInput(units["PSU"], units["ECU"], "power", *ports), actor=admin_user)
    sheet = _sheet([["PSU", "ECU", DC, *ports] for ports in (rows[::-1] if backwards else rows)])

    first = _post(admin_client, {"Connections": sheet}, apply=True, mode="upsert")

    assert _report(first)["problems"] == []
    assert _counts(first)[0] == len(after) - len(before)
    assert sorted(row[3:5] for row in _active()) == sorted(after)
    assert _counts(_post(admin_client, {"Connections": sheet}, apply=True, mode="upsert")) == (0, 0, len(rows), 0)
    assert len(_active()) == len(after)


@pytest.mark.parametrize("backwards", [False, True])
@pytest.mark.parametrize(
    ("before", "rows"),
    [
        ([("CH1", ""), ("CH2", "")], [("", "")]),
        ([("", "")], [("CH1", "VBAT"), ("CH2", "IGN")]),
        ([("CH1", "A"), ("CH1", "B")], [("CH1", ""), ("", "B")]),
    ],
)
def test_a_row_that_could_mean_several_connections_is_an_error(admin_client, admin_user, before, rows, backwards):
    _report(_post(admin_client, _lab([]), apply=True))
    units = dict(Equipment.objects.values_list("sku", "pk"))
    for ports in before:
        connect_equipment(ConnectEquipmentInput(units["PSU"], units["ECU"], "power", *ports), actor=admin_user)
    sheet = _sheet([["PSU", "ECU", DC, *ports] for ports in (rows[::-1] if backwards else rows)])
    response = _post(admin_client, {"Connections": sheet}, mode="upsert")
    assert {code for _, _, code in _problems(response)} == {"ambiguous_reference"}
    assert len(_problems(response)) == len(rows)


def test_another_port_adds_a_connection_and_warns_unless_the_file_names_both(lab):
    only_new = _post(lab, {"Connections": _sheet([["PSU", "ECU", DC, "CH2", "VBAT"]])}, mode="upsert")
    assert _counts(only_new) == (1, 0, 0, 0)
    assert _problems(only_new) == [(4, "From Port", "adds_connection")]
    assert "CH1 to VBAT" in _report(only_new)["problems"][0]["message"]

    both = _sheet([["PSU", "ECU", DC, "CH2", "VBAT"], ["PSU", "ECU", DC, "CH1", "VBAT"]])
    response = _post(lab, {"Connections": both}, mode="upsert")
    assert _counts(response) == (1, 0, 1, 0)
    assert _report(response)["problems"] == []


def test_every_wrong_row_is_reported_at_its_cell_and_nothing_is_saved(admin_client):
    workbook = _lab(
        [
            ["PSU", "ECU", DC],
            ["PSU", "ECU", DC],
            ["ECU", "PSU", DC],
            ["PSU", "psu", USB],
            ["NOPE", "ECU", USB],
            ["PSU", "ECU", "Power"],
            ["PSU", None, USB],
            ["PSU", "LOOSE", USB],
            ["PSU", "BAD", USB],
            ["PSU", "ECU", USB, datetime(2026, 1, 2)],
            ["PSU", "ECU", USB, "x" * 65],
        ]
    )
    workbook["Equipment"][1].append(["BAD", "Power", "Supply", None])
    workbook["Bench Placements"][1].append(["BN-MISSING", "BAD"])

    response = _post(admin_client, workbook)

    assert _counts(response) == (1, 0, 0, 10)
    assert sorted(_problems(response)) == [
        (5, "From Asset Tag", "duplicate"),
        (6, "From Asset Tag", "equipment_connection_reversed"),
        (7, "To Asset Tag", "same_unit"),
        (8, "From Asset Tag", "unknown_reference"),
        (9, "Type", "invalid_value"),
        (10, "To Asset Tag", "required"),
        (11, None, "equipment_not_connectable"),
        (12, "To Asset Tag", "depends_on_failed_row"),
        (13, "From Port", "invalid_value"),
        (14, "From Port", "invalid_value"),
    ]
    messages = {p["row"]: p["message"] for p in _report(response)["problems"] if p["sheet"] == "Connections"}
    assert messages[6].startswith("Row 4 connects")
    assert "Bench Placements row 7" in messages[12]
    assert "date" in messages[13]
    assert "DC power" in messages[9] and "Wi-Fi" in messages[9]

    assert _post(admin_client, workbook, apply=True).status_code == 422
    assert not (EquipmentConnection.objects.exists() or Equipment.objects.exists())


def test_the_other_way_round_of_a_stored_connection_is_an_error(lab):
    response = _post(lab, {"Connections": _sheet([["ECU", "PSU", DC]])}, mode="upsert")
    assert _problems(response) == [(4, "From Asset Tag", "equipment_connection_reversed")]
    assert "Disconnect" in _report(response)["problems"][0]["message"]


def test_two_units_in_the_store_cannot_be_connected(admin_client):
    workbook = _lab([["PC-S", "PC-T", USB]])
    workbook["Equipment"][1].append(["PC-T", "Power", "Supply", "RM-1"])
    assert _problems(_post(admin_client, workbook)) == [(4, None, "equipment_not_connectable")]


def test_an_import_without_a_row_disconnects_nothing(lab):
    _report(_post(lab, {"Connections": _sheet([["DBG", "ECU", "Debug (JTAG/SWD)"]])}, apply=True, mode="upsert"))
    assert len(_active()) == 2


def test_moving_a_unit_warns_and_a_row_connects_it_again(lab):
    move = {"Bench Placements": (["Bench Asset Tag", "Equipment Asset Tag"], [["BN-2", "ECU"], ["BN-1", "DBG"]])}
    response = _post(lab, move, mode="upsert")
    assert _problems(response, "Bench Placements") == [(4, "Bench Asset Tag", "connections_ended")]
    assert "ends 1 connection." in _report(response)["problems"][0]["message"]

    move["Connections"] = _sheet([["PSU", "ECU", DC, "CH1", "VBAT", "C-1", "red"]])
    assert _counts(_post(lab, move, apply=True, mode="upsert")) == (1, 0, 0, 0)
    assert len(_active()) == 1
    assert EquipmentConnection.objects.get(disconnected_at__isnull=False).end_reason == "unit_moved"


def test_moving_a_unit_to_a_store_room_warns_too(lab):
    store = {
        "Equipment": (["Asset Tag", "Category", "Kind", "Storage Room"], [["ECU", "Power", "Supply", "RM-1"]]),
    }
    response = _post(lab, store, mode="upsert")
    assert _problems(response, "Equipment") == [(4, "Storage Room", "connections_ended")]


def test_template_lists_the_types_and_keeps_ports_as_text(admin_client):
    workbook = load_workbook(io.BytesIO(admin_client.get(TEMPLATE_URL).content))
    sheet = workbook["Connections"]
    assert [cell.value for cell in sheet[2]] == HEADERS
    assert [sheet.column_dimensions[letter].number_format for letter in "DEF"] == ["@"] * 3
    choices = {str(item.sqref).split(":")[0]: item.formula1 for item in sheet.data_validations.dataValidation}
    name, cells = choices["C4"].lstrip("=").split("!")
    listed = [cell.value for (cell,) in workbook[name][cells.replace("$", "")]]
    assert listed == [str(label) for label in EquipmentConnectionType.labels]


def test_export_holds_active_connections_and_imports_back_unchanged(lab, admin_user):
    units = dict(Equipment.objects.values_list("sku", "pk"))
    # Text a spreadsheet would run as a formula is written with a quote and must come back without it.
    for port in ("+12V", "-", "'x", "'+12V"):
        connect_equipment(
            ConnectEquipmentInput(units["DBG"], units["ECU"], "wire", port, "=1", note="@a"), actor=admin_user
        )
    EquipmentConnection.objects.filter(source_port="-").update(
        disconnected_at=EquipmentConnection.objects.get(source_port="-").connected_at, end_reason="removed"
    )
    before = _active()

    content = lab.get(EXPORT_URL).content

    rows = [
        [cell.value for cell in row] for row in load_workbook(io.BytesIO(content))["Connections"].iter_rows(min_row=4)
    ]
    assert ["PSU", "ECU", DC, "CH1", "VBAT", "C-1", "red"] in rows
    assert ["DBG", "ECU", "Wire (single)", "'+12V", "'=1", None, "'@a"] in rows
    assert ["DBG", "ECU", "Wire (single)", "''+12V", "'=1", None, "'@a"] in rows
    assert len(rows) == 4
    response = _post(lab, content, apply=True, mode="upsert")
    assert _counts(response) == (0, 0, 4, 0)
    assert _report(response)["problems"] == []
    assert _active() == before


def test_queries_grow_by_a_constant_per_new_connection_and_by_none_for_an_unchanged_one(admin_client):
    def check(rows, mode="create"):
        data = build_xlsx({"Connections": _sheet(rows)})
        with CaptureQueriesContext(connection) as queries:
            response = _post(admin_client, data, mode=mode)
        assert _report(response)["is_valid"], _report(response)["problems"]
        return len(queries)

    _report(_post(admin_client, _lab([]), apply=True))
    rows = [["PSU", "ECU", DC, f"CH{n}"] for n in range(6)]
    check(rows[:1])  # warm the per-process caches
    # Savepoints of the row and the command (4), both locks, the same and the reversed connection, the insert.
    assert check(rows) - check(rows[:2]) == 4 * 9

    _report(_post(admin_client, {"Connections": _sheet(rows)}, apply=True))
    assert check(rows, "upsert") - check(rows[:2], "upsert") == 4 * 2  # the row's savepoint


@pytest.mark.django_db(transaction=True)
@pytest.mark.parametrize(
    ("tag", "extra"),
    [
        ("ECU", {}),
        ("DBG", {"Bench Placements": (["Bench Asset Tag", "Equipment Asset Tag"], [["BN-2", "DBG"]])}),
        ("DBG", {"Equipment": (["Asset Tag", "Category", "Kind", "Name"], [["DBG", "Power", "Supply", "Probe"]])}),
    ],
    ids=["connections", "bench placements", "equipment"],
)
def test_an_import_does_not_deadlock_with_a_move_to_a_bench_it_changes(admin_client, admin_user, tag, extra):
    """The move holds the unit and wants the bench; the import must wait for the unit before it takes the bench."""
    if connection.vendor != "postgresql":
        pytest.skip("Tests PostgreSQL row locking")
    _report(_post(admin_client, _lab([["PSU", "ECU", DC]]), apply=True))
    unit, bench = Equipment.objects.get(sku=tag), Bench.objects.get(sku="BN-2")
    data = build_xlsx(
        {
            "Benches": (["Asset Tag", "Name"], [["BN-2", "Renamed"]]),
            "Connections": _sheet([["PSU", "ECU", DC]]),
            **extra,
        }
    )
    unit_is_locked = Event()

    def move():
        try:
            with transaction.atomic():
                Equipment.objects.select_for_update().get(pk=unit.pk)
                unit_is_locked.set()
                _wait_until_blocked()
                place_equipment(PlaceEquipmentInput(equipment_id=unit.pk, bench_id=bench.pk), actor=admin_user)
        finally:
            connections.close_all()

    def check():
        try:
            client = APIClient()
            client.force_authenticate(user=admin_user)
            assert unit_is_locked.wait(10)
            return _report(_post(client, data, mode="upsert"))
        finally:
            connections.close_all()

    with ThreadPoolExecutor(max_workers=2) as executor:
        moved, checked = executor.submit(move), executor.submit(check)
        moved.result(timeout=20)
        assert checked.result(timeout=20)["is_valid"]
    assert EquipmentAssignment.objects.get(equipment=unit, unassigned_at__isnull=True).bench_id == bench.pk


def _wait_until_blocked() -> None:
    """Until another session of this database waits for a row lock."""
    deadline = monotonic() + 10
    while monotonic() < deadline:
        with connection.cursor() as cursor:
            cursor.execute("SELECT pg_stat_clear_snapshot()")  # the view is cached for the transaction
            cursor.execute(
                "SELECT count(*) FROM pg_stat_activity WHERE datname = current_database() AND wait_event_type = 'Lock'"
            )
            if cursor.fetchone()[0]:
                return
        sleep(0.02)
    raise AssertionError("The import never waited for the unit.")


def test_a_check_of_connections_takes_the_import_lock(lab):
    with CaptureQueriesContext(connection) as queries:
        _report(_post(lab, {"Connections": _sheet([["PSU", "ECU", DC]])}))
    assert any("pg_advisory_xact_lock" in query["sql"] for query in queries)


def test_an_export_says_when_connections_were_cut(lab, monkeypatch):
    _report(_post(lab, {"Connections": _sheet([["DBG", "ECU", USB]])}, apply=True))
    monkeypatch.setattr(export, "MAX_DATA_ROWS", 1)
    workbook = load_workbook(io.BytesIO(lab.get(EXPORT_URL).content))
    assert len(list(workbook["Connections"].iter_rows(min_row=4))) == 1
    texts = [str(cell.value) for sheet in workbook for row in sheet.iter_rows() for cell in row if cell.value]
    assert any("Connections" in text and "only the first" in text for text in texts)


def test_an_update_is_saved_by_apply_only_and_undone_by_an_error_in_another_row(lab, admin_user):
    before = _active()
    EquipmentConnection.objects.update(last_modified_by=None)
    good, bad = ["PSU", "ECU", DC, "CH1", "VBAT", "C-9", "blue"], ["NOPE", "ECU", USB]
    assert _counts(_post(lab, {"Connections": _sheet([good])}, mode="upsert")) == (0, 1, 0, 0)
    assert _post(lab, {"Connections": _sheet([good, bad])}, apply=True, mode="upsert").status_code == 422
    assert _active() == before
    assert _counts(_post(lab, {"Connections": _sheet([good])}, apply=True, mode="upsert")) == (0, 1, 0, 0)
    assert _active() == {("PSU", "ECU", "power", "CH1", "VBAT", "C-9", "blue")}
    assert EquipmentConnection.objects.get().last_modified_by == admin_user


def test_moving_the_unit_a_connection_starts_at_warns_too(lab):
    move = {"Bench Placements": (["Bench Asset Tag", "Equipment Asset Tag"], [["BN-2", "PSU"]])}
    response = _post(lab, move, mode="upsert")
    assert _problems(response, "Bench Placements") == [(4, "Bench Asset Tag", "connections_ended")]


def test_a_port_in_another_case_adds_a_connection_and_keeps_the_stored_one(lab):
    sheet = {"Connections": _sheet([["PSU", "ECU", DC, "ch1", "VBAT"]])}
    assert _problems(_post(lab, sheet, apply=True, mode="upsert")) == [(4, "From Port", "adds_connection")]
    assert {row[3] for row in _active()} == {"CH1", "ch1"}


def test_the_same_units_in_another_case_are_a_duplicate(lab):
    rows = [["DBG", "ECU", USB], ["dbg", "ecu", USB]]
    assert _problems(_post(lab, {"Connections": _sheet(rows)})) == [(5, "From Asset Tag", "duplicate")]
