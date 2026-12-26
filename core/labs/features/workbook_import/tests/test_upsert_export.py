"""Update mode (upsert) and the data export: existing asset tags update their records, and an exported file
imports back with nothing to change."""

from __future__ import annotations

import io
from typing import Any

import pytest
from openpyxl import load_workbook

from core.labs.models import Bench, Building, Room, Station
from core.labs.models.resource.equipment.assignment import EquipmentAssignment
from core.labs.models.resource.equipment.equipment import Equipment
from tests.factories import UserFactory, grant_labs_role

from .conftest import APPLY_URL, CHECK_URL, build_xlsx, upload
from .test_api import full_workbook

pytestmark = pytest.mark.django_db

EXPORT_URL = "/api/labs/workbook-imports/export"


def _post(client, data: bytes, *, mode: str | None = None, apply: bool = False):
    body: dict[str, Any] = {"file": upload(data)}
    if mode is not None:
        body["mode"] = mode
    return client.post(APPLY_URL if apply else CHECK_URL, body, format="multipart")


def _sheets(response) -> dict[str, dict[str, Any]]:
    return {sheet["key"]: sheet for sheet in response.json()["data"]["sheets"]}


def _errors(response) -> list[dict[str, Any]]:
    return [p for p in response.json()["data"]["problems"] if p["severity"]["value"] == "error"]


@pytest.fixture()
def imported(admin_client):
    response = _post(admin_client, build_xlsx(full_workbook()), apply=True)
    assert response.status_code == 200, response.json()
    return admin_client


def test_create_mode_names_the_existing_asset_tag(imported):
    response = _post(imported, build_xlsx(full_workbook()), apply=True)

    assert response.status_code == 422
    details = response.json()["error"]["details"]
    room = next(item for item in details if item["field"].startswith("Rooms["))
    assert room["code"] == "already_exists"
    assert "RM-001" in room["message"] and "upsert" in room["message"]


def test_upsert_of_the_same_rows_reports_them_unchanged(imported):
    response = _post(imported, build_xlsx(full_workbook()), mode="upsert")

    report = response.json()["data"]
    assert report["is_valid"] is True, _errors(response)
    assert report["mode"]["value"] == "upsert"
    sheets = _sheets(response)
    for key in ("rooms", "stations", "station_slots", "benches", "bench_placements"):
        assert (sheets[key]["created"], sheets[key]["updated"], sheets[key]["existing"]) == (0, 0, 1), key
    assert sheets["equipment"]["created"] == 0


def test_upsert_updates_changed_cells_keeps_blank_ones_and_creates_new_tags(imported):
    workbook = full_workbook()
    headers, rows = workbook["Rooms"]
    room = list(rows[0])
    room[headers.index("Name")] = "Radar lab (renovated)"
    room[headers.index("Floor")] = None  # blank keeps the stored floor
    new_room: list[Any] = [None] * len(headers)
    new_room[0], new_room[1] = "RM-002", "Second lab"
    workbook["Rooms"] = (headers, [room, new_room])
    bench_headers, bench_rows = workbook["Benches"]
    bench = list(bench_rows[0])
    bench[bench_headers.index("Name")] = "Radar bench 1 (moved)"
    workbook["Benches"] = (bench_headers, [bench])

    response = _post(imported, build_xlsx(workbook), mode="upsert", apply=True)

    assert response.status_code == 200, response.json()
    sheets = _sheets(response)
    assert (sheets["rooms"]["created"], sheets["rooms"]["updated"]) == (1, 1)
    assert sheets["benches"]["updated"] == 1
    assert response.json()["data"]["summary"]["updated"] >= 2
    stored = Room.objects.get(sku="RM-001")
    assert (stored.name, stored.floor) == ("Radar lab (renovated)", "GF")
    assert Room.objects.filter(sku="RM-002", name="Second lab").exists()
    assert Bench.objects.get(sku="BN-001").name == "Radar bench 1 (moved)"


def test_upsert_changes_lifecycle_and_access_and_keeps_open_downtime_with_a_warning(imported):
    workbook = full_workbook()
    headers, rows = workbook["Rooms"]
    room = list(rows[0])
    room[headers.index("Access")] = "Open"
    workbook["Rooms"] = (headers, [room])
    bench_headers, bench_rows = workbook["Benches"]
    bench = list(bench_rows[0])
    bench[bench_headers.index("Condition")] = "Operational"  # an open downtime is ended in the app
    workbook["Benches"] = (bench_headers, [bench])

    response = _post(imported, build_xlsx(workbook), mode="upsert", apply=True)

    assert response.status_code == 200, response.json()
    assert Room.objects.get(sku="RM-001").access_policy == "open"
    warnings = [p for p in response.json()["data"]["problems"] if p["code"] == "condition_not_changed"]
    assert len(warnings) == 1 and warnings[0]["sheet"] == "Benches"


def test_upsert_never_changes_the_asset_tag(imported):
    # A row is matched by its asset tag, so another tag is another record: it is created, the old one stays.
    workbook = full_workbook()
    headers, rows = workbook["Stations"]
    station = list(rows[0])
    station[0] = "ST-NEW"
    station[headers.index("Room Slot Code")] = "R1C2"
    workbook["Stations"] = (headers, [station])

    response = _post(imported, build_xlsx(workbook), mode="upsert", apply=True)

    assert response.status_code == 200, response.json()
    assert set(Station.objects.values_list("sku", flat=True)) == {"ST-001", "ST-NEW"}


def test_export_round_trips_with_nothing_to_change(imported):
    response = imported.get(EXPORT_URL)

    assert response.status_code == 200
    assert response["Content-Disposition"].startswith('attachment; filename="labmango-data-export-')
    workbook = load_workbook(io.BytesIO(response.content))
    rooms = workbook["Rooms"]
    headers = [cell.value for cell in rooms[2]]
    first = {header.rstrip(" *"): cell.value for header, cell in zip(headers, rooms[4], strict=False) if header}
    assert first["Asset Tag"] == "RM-001"
    assert first["Access"] == "Restricted"
    assert sorted(part.strip() for part in first["Utilities"].split(",")) == ["230V", "ethernet=4"]
    assert workbook["Equipment"].max_row >= 5  # two units from row 4
    assert workbook["Bench Placements"]["A4"].value == "BN-001"

    check = _post(imported, response.content, mode="upsert")

    report = check.json()["data"]
    assert report["is_valid"] is True, _errors(check)
    assert report["summary"]["created"] == 0
    assert report["summary"]["updated"] == 0, [s for s in report["sheets"] if s["updated"]]


def test_export_then_edit_then_upsert_applies_the_edit(imported):
    exported = load_workbook(io.BytesIO(imported.get(EXPORT_URL).content))
    sheet = exported["Equipment"]
    headers = [cell.value.rstrip(" *") if cell.value else None for cell in sheet[2]]
    for row in sheet.iter_rows(min_row=4):
        if row[0].value == "PC-001":
            row[headers.index("Serial Number")].value = "SN1-REPLACED"
    buffer = io.BytesIO()
    exported.save(buffer)

    response = _post(imported, buffer.getvalue(), mode="upsert", apply=True)

    assert response.status_code == 200, response.json()
    assert _sheets(response)["equipment"]["updated"] == 1
    assert Equipment.objects.get(sku="PC-001").serial_number == "SN1-REPLACED"


def test_export_is_for_labs_administrators_only(admin_client):
    user: Any = UserFactory()
    coordinator = grant_labs_role(user, "coord")
    admin_client.force_authenticate(user=coordinator)

    assert admin_client.get(EXPORT_URL).status_code == 403


def test_unknown_mode_is_a_field_error(admin_client):
    response = _post(admin_client, build_xlsx(full_workbook()), mode="replace")

    assert response.status_code == 422
    assert any(item["field"] == "mode" for item in response.json()["error"]["details"])


def _furniture(length: Any, width: Any, height: Any) -> bytes:
    return build_xlsx(
        {
            "Equipment Kinds": (["Category *", "Name *", "Active"], [["Furniture", "Desk", "Yes"]]),
            "Equipment": (["Asset Tag *", "Name", "Category *", "Kind *"], [["DSK-001", "Desk", "Furniture", "Desk"]]),
            "Furniture": (
                ["Asset Tag *", "Length (mm)", "Width (mm)", "Height (mm)"],
                [["DSK-001", length, width, height]],
            ),
        }
    )


def test_real_sizes_import_with_fractions_or_in_part_and_survive_an_export(admin_client):
    response = _post(admin_client, _furniture(800, 1600.5, None), apply=True)
    assert response.status_code == 200, response.json()
    desk = Equipment.objects.get(sku="DSK-001")
    assert desk.dimensions == {"length_mm": 800, "width_mm": 1600.5}

    # The export has no category details, so importing it back must leave the size alone.
    response = _post(admin_client, admin_client.get(EXPORT_URL).content, mode="upsert", apply=True)
    assert response.status_code == 200, response.json()
    desk.refresh_from_db()
    assert desk.dimensions == {"length_mm": 800, "width_mm": 1600.5}

    # One size alone is accepted here, as stored data may have it; an impossible one is a row error.
    response = _post(admin_client, _furniture(None, 1500, None), mode="upsert", apply=True)
    assert response.status_code == 200, response.json()
    desk.refresh_from_db()
    assert desk.dimensions == {"width_mm": 1500}
    refused = _post(admin_client, _furniture(800, 0, None), mode="upsert")
    assert any("between 1 and 20000" in problem["message"] for problem in _errors(refused))


_BUILDING_HEADERS = ["Building *", "City", "Address", "Latitude", "Longitude", "Time Zone"]


def _buildings(*rows: list[Any]) -> bytes:
    return build_xlsx({"Cities": (["City *", "Country"], [["Hue", ""]]), "Buildings": (_BUILDING_HEADERS, list(rows))})


def test_buildings_are_added_with_their_place_and_corrected_in_update_mode(admin_client):
    placed = ["HUE-LAB", "Hue", "1 Le Loi", 16.4637, 107.5909, "Asia/Ho_Chi_Minh"]
    created = _post(admin_client, _buildings(placed, ["HUE-ANNEX", "Hue", "", None, None, None]), apply=True)
    assert created.status_code == 200, created.json()
    assert _sheets(created)["buildings"]["created"] == 2
    lab = Building.objects.get(name="HUE-LAB")
    assert lab.coordinates == {"latitude": 16.4637, "longitude": 107.5909}
    assert lab.timezone == "Asia/Ho_Chi_Minh"
    assert Building.objects.get(name="HUE-ANNEX").coordinates is None

    # The export carries the position, so it can be corrected there and imported again.
    exported = load_workbook(io.BytesIO(admin_client.get(EXPORT_URL).content))["Buildings"]
    rows = {row[0].value: [cell.value for cell in row[:6]] for row in exported.iter_rows(min_row=4) if row[0].value}
    assert [float(value) for value in rows["HUE-LAB"][3:5]] == [16.4637, 107.5909]

    moved = ["HUE-ANNEX", "Hue", "", 16.47, 107.6, None]
    refused = _post(admin_client, _buildings(placed, moved), apply=True)  # create mode never changes a record
    assert _sheets(refused)["buildings"]["existing"] == 2
    assert Building.objects.get(name="HUE-ANNEX").coordinates is None
    updated = _post(admin_client, _buildings(placed, moved), mode="upsert", apply=True)
    assert (_sheets(updated)["buildings"]["updated"], _sheets(updated)["buildings"]["existing"]) == (1, 1)
    assert Building.objects.get(name="HUE-ANNEX").coordinates == {"latitude": 16.47, "longitude": 107.6}


@pytest.mark.parametrize(
    ("place", "column"),
    [
        ([16.4637, None, None], "Longitude"),
        ([None, 107.5909, None], "Latitude"),
        ([107.5909, 16.4637, None], "Latitude"),
        ([1e30, 107.5909, None], "Latitude"),
        ([16.4637, 107.5909, "GMT+7"], "Time Zone"),
    ],
)
def test_a_wrong_position_names_its_column(admin_client, place, column):
    (error,) = _errors(_post(admin_client, _buildings(["HUE-LAB", "Hue", "", *place])))
    assert (error["sheet"], error["row"], error["column"]) == ("Buildings", 4, column)


def test_buildings_without_a_name_are_not_called_duplicates(admin_client):
    rows = [["", "Hue", "", None, None, None]] * 2
    errors = _errors(_post(admin_client, _buildings(*rows)))
    assert [(error["row"], error["column"]) for error in errors] == [(4, "Building"), (5, "Building")]


def test_one_building_name_in_two_cities_survives_import_and_export(admin_client):
    workbook = build_xlsx(
        {
            "Cities": (["City *", "Country"], [["Hue", ""], ["Hanoi", ""]]),
            "Buildings": (["Building *", "City"], [["Main", "Hue"], ["Main", "Hanoi"]]),  # columns of template 2.1
        }
    )
    assert _sheets(_post(admin_client, workbook, apply=True))["buildings"]["created"] == 2
    check = _post(admin_client, admin_client.get(EXPORT_URL).content, mode="upsert")
    assert check.json()["data"]["is_valid"] is True, _errors(check)
    assert _sheets(check)["buildings"]["existing"] == 2


def test_update_mode_changes_address_and_time_zone_and_ignores_extra_decimals(admin_client):
    first = ["HUE-LAB", "Hue", "1 Le Loi", 16.463712345, 107.590912345, None]
    assert _post(admin_client, _buildings(first), apply=True).status_code == 200
    again = _post(admin_client, _buildings(first), mode="upsert")
    assert _sheets(again)["buildings"]["existing"] == 1
    corrected = ["HUE-LAB", "Hue", "2 Le Loi", None, None, "Asia/Ho_Chi_Minh"]
    assert _sheets(_post(admin_client, _buildings(corrected), mode="upsert", apply=True))["buildings"]["updated"] == 1
    lab = Building.objects.get()
    assert (lab.address, lab.timezone) == ("2 Le Loi", "Asia/Ho_Chi_Minh")
    assert lab.coordinates == {"latitude": 16.463712, "longitude": 107.590912}


def test_export_names_the_storage_room_and_it_imports_back_unchanged(imported):
    content = imported.get(EXPORT_URL).content

    rows = list(load_workbook(io.BytesIO(content))["Equipment"].iter_rows(min_row=2, values_only=True))
    tag, room = rows[0].index("Asset Tag *"), rows[0].index("Storage Room")
    assert {row[tag]: row[room] for row in rows[2:]} == {"PC-001": None, "MON-001": "RM-001"}
    before = set(EquipmentAssignment.all_placements.values_list("pk", "unassigned_at"))
    response = _post(imported, content, mode="upsert", apply=True)
    assert _sheets(response)["equipment"]["existing"] == 2, response.json()
    assert set(EquipmentAssignment.all_placements.values_list("pk", "unassigned_at")) == before


def test_an_export_rebuilds_the_storage_room_in_another_database(imported):
    content = imported.get(EXPORT_URL).content
    EquipmentAssignment.all_placements.filter(room__isnull=False).delete()

    response = _post(imported, content, mode="upsert", apply=True)

    assert response.status_code == 200, response.json()
    stored = EquipmentAssignment.all_placements.get(equipment__sku="MON-001", unassigned_at__isnull=True)
    assert stored.room.sku == "RM-001"
