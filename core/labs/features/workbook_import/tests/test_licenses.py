"""License inventory, seat allocation and rollback through the shared workbook API."""

from concurrent.futures import ThreadPoolExecutor
from io import BytesIO
from threading import Barrier

import pytest
from django.db import OperationalError, connection, connections
from openpyxl import load_workbook
from psycopg.errors import DeadlockDetected
from rest_framework.test import APIClient

from core.labs.features.licenses.public import (
    AssignLicenseInput,
    ChangeLicenseStatusInput,
    LicenseConflict,
    assign_license,
    change_license_status,
)
from core.labs.models import Equipment, License, LicenseAssignment, LicenseStatusRecord, Room
from core.labs.models.resource.license.license import LicenseCategory, LicenseProduct, LicenseType, LicenseVendor

from .conftest import APPLY_URL, CHECK_URL, TEMPLATE_URL, build_xlsx, upload

pytestmark = pytest.mark.django_db


@pytest.fixture
def license_catalog(db):
    vendor = LicenseVendor.objects.create(name="Fixture Vendor")
    LicenseVendor.objects.create(name="Other Vendor")
    LicenseProduct.objects.create(name="Fixture Product", vendor=vendor)
    LicenseType.objects.create(name="Fixture Type")
    LicenseCategory.objects.create(name="Fixture Category")


def _inventory(sku, *, vendor="fixture vendor", seats=1, serial="000123", expiry=None):
    return [sku, vendor, "Fixture Product", "Fixture Type", "Fixture Category", seats, serial, expiry, "labadmin"]


def _workbook(licenses, equipment_tags, assignments):
    return {
        "Rooms": (["Asset Tag"], [["LIC-TEST-ROOM"]]),
        "Equipment Kinds": (["Category", "Name"], [["Power", "License test kind"]]),
        "Equipment": (
            ["Asset Tag", "Category", "Kind"],
            [[tag, "Power", "License test kind"] for tag in equipment_tags],
        ),
        "Licenses": (
            [
                "Asset Tag",
                "Vendor",
                "Product",
                "License Type",
                "License Category",
                "Seats",
                "Vendor Serial",
                "Expires At",
                "Owner ID",
            ],
            licenses,
        ),
        "License Assignments": (["License Asset Tag", "Equipment Asset Tag"], assignments),
    }


def _post(client, sheets, *, apply=False, mode="create"):
    return client.post(
        APPLY_URL if apply else CHECK_URL, {"file": upload(build_xlsx(sheets)), "mode": mode}, format="multipart"
    )


def _sheet_report(response):
    assert response.status_code == 200, response.json()
    report = response.json()["data"]
    assert report["is_valid"], report["problems"]
    return {sheet["name"]: sheet for sheet in report["sheets"]}


def test_template_contains_license_catalog_and_text_identifiers(admin_client, license_catalog):
    response = admin_client.get(TEMPLATE_URL)
    assert response.status_code == 200
    workbook = load_workbook(BytesIO(response.content))
    assert workbook["License Catalog"]["B4"].value == "Fixture Product"
    assert workbook["License Catalog"]["C4"].value == "Fixture Vendor"
    assert workbook["Licenses"].column_dimensions["A"].number_format == "@"
    assert workbook["License Assignments"].column_dimensions["B"].number_format == "@"
    assert {cell.value for cell in workbook["License Assignments"][2]} == {
        "License Asset Tag *",
        "Equipment Asset Tag *",
    }


def test_one_workbook_creates_100_licenses_and_assignments_and_can_be_replayed(admin_client, license_catalog):
    tags = [f"LIC-EQ-{i}" for i in range(100)]
    workbook = _workbook(
        [_inventory(f"LIC-{i}", serial=f"{i:06d}") for i in range(100)],
        tags,
        [[f"LIC-{i}", tag] for i, tag in enumerate(tags)],
    )
    for apply in (False, True):
        report = _sheet_report(_post(admin_client, workbook, apply=apply))
        assert report["Licenses"]["created"] == report["License Assignments"]["created"] == 100
        assert License.objects.count() == LicenseAssignment.objects.count() == (100 if apply else 0)
    license = License.objects.get(sku="LIC-0")
    assert (license.serial_number, license.owner.username, license.seats_in_use) == ("000000", "labadmin", 1)
    assert license.status_records.first().status == "assigned"
    assert Room.objects.filter(sku="LIC-TEST-ROOM").exists()

    replay = {key: workbook[key] for key in ("Licenses", "License Assignments")}
    report = _sheet_report(_post(admin_client, replay, apply=True, mode="upsert"))
    assert report["Licenses"]["existing"] == report["License Assignments"]["existing"] == 100
    assert LicenseStatusRecord.objects.count() == 200


def test_update_is_partial_and_two_devices_can_share_a_license(admin_client, license_catalog):
    workbook = _workbook([_inventory("LIC-1", seats=2)], ["EQ-1", "EQ-2"], [["LIC-1", "EQ-1"], ["LIC-1", "EQ-2"]])
    _sheet_report(_post(admin_client, workbook, apply=True))
    update = {"Licenses": (["Asset Tag", "Name", "Seats"], [["LIC-1", "Updated", 3]])}
    report = _sheet_report(_post(admin_client, update, apply=True, mode="upsert"))
    assert report["Licenses"]["updated"] == 1
    license = License.objects.get(sku="LIC-1")
    assert (license.name, license.seats, license.seats_in_use, license.serial_number) == ("Updated", 3, 2, "000123")
    update["Licenses"][1][0][2] = 1
    response = _post(admin_client, update, apply=True, mode="upsert")
    assert response.status_code == 422
    assert (response.json()["error"]["details"][0]["field"], response.json()["error"]["details"][0]["code"]) == (
        "Licenses[4].Seats",
        "seat_limit",
    )
    license.refresh_from_db()
    assert license.seats == 3


def test_full_or_duplicate_assignments_are_reported_and_roll_back_entire_upload(admin_client, license_catalog):
    workbook = _workbook(
        [_inventory("LIC-CAP")], ["EQ-1", "EQ-2"], [["LIC-CAP", "EQ-1"], ["LIC-CAP", "EQ-1"], ["LIC-CAP", "EQ-2"]]
    )
    response = _post(admin_client, workbook, apply=True)
    assert response.status_code == 422
    details = {(p["field"], p["code"]) for p in response.json()["error"]["details"]}
    assert ("License Assignments[5].Equipment Asset Tag", "duplicate") in details
    assert ("License Assignments[6].License Asset Tag", "seat_limit") in details
    assert not (Room.objects.exists() or Equipment.objects.exists() or License.objects.exists())
    assert not LicenseStatusRecord.objects.exists()


@pytest.mark.parametrize("apply", [False, True])
def test_interrupted_transaction_returns_a_retryable_workbook_problem(
    admin_client, license_catalog, monkeypatch, apply
):
    def interrupted(*args, **kwargs):
        raise OperationalError("interrupted") from DeadlockDetected()

    monkeypatch.setattr("core.labs.features.workbook_import.application.licenses.assign_license", interrupted)
    workbook = _workbook([_inventory("LIC-RETRY")], ["EQ-1"], [["LIC-RETRY", "EQ-1"]])
    response = _post(admin_client, workbook, apply=apply)
    assert response.status_code == (422 if apply else 200)
    body = response.json()
    problems = body["error"]["details"] if apply else body["data"]["problems"]
    assert [problem["code"] for problem in problems] == ["concurrent_write"]
    assert not (Room.objects.exists() or Equipment.objects.exists() or License.objects.exists())


def test_invalid_catalog_and_vendor_serial_errors_point_to_cells(admin_client, license_catalog):
    workbook = _workbook(
        [
            _inventory("LIC-GOOD", serial="000abc"),
            _inventory("LIC-DUP", serial="000ABC"),
            _inventory("LIC-VENDOR", vendor="Other Vendor"),
            _inventory("LIC-MISSING", vendor=None),
            _inventory("LIC-UNKNOWN", vendor="Unknown Vendor"),
        ],
        ["EQ-1"],
        [["LIC-VENDOR", "EQ-1"], ["LIC-GOOD", "missing"]],
    )
    response = _post(admin_client, workbook)
    assert response.status_code == 200
    report = response.json()["data"]
    assert not report["is_valid"]
    problems = {(p["sheet"], p["row"], p["column"]): p for p in report["problems"]}
    assert problems["Licenses", 5, "Vendor Serial"]["code"] == "duplicate_vendor_serial"
    assert problems["Licenses", 6, "Vendor"]["code"] == "validation_failed"
    assert problems["Licenses", 7, "Vendor"]["code"] == "required"
    assert problems["Licenses", 8, "Vendor"]["code"] == "unknown_reference"
    assert "Licenses row 6" in problems["License Assignments", 4, "License Asset Tag"]["message"]
    assert problems["License Assignments", 5, "Equipment Asset Tag"]["code"] == "unknown_reference"
    assert not License.objects.exists()


@pytest.mark.parametrize("status", ["expired", "revoked", "suspended", None])
def test_ineligible_license_blocks_new_assignments(admin_client, admin_user, license_catalog, status):
    workbook = _workbook([_inventory("LIC-STATE", expiry=None if status else "2000-01-01 00:00")], ["EQ-1"], [])
    _sheet_report(_post(admin_client, workbook, apply=True))
    if status:
        change_license_status(ChangeLicenseStatusInput(License.objects.get().pk, status), actor=admin_user)
    workbook["License Assignments"][1].append(["LIC-STATE", "EQ-1"])
    response = _post(admin_client, {"License Assignments": workbook["License Assignments"]}, apply=True)
    assert response.status_code == 422
    assert response.json()["error"]["details"][0]["code"] == "license_not_assignable"
    assert not LicenseAssignment.objects.exists()


@pytest.mark.django_db(transaction=True)
def test_concurrent_workbook_and_direct_assignment_compete_for_the_final_seat(
    admin_client, admin_user, license_catalog
):
    if connection.vendor != "postgresql":
        pytest.skip("Tests PostgreSQL row locking")
    workbook = _workbook([_inventory("LIC-RACE")], ["EQ-1", "EQ-2"], [])
    _sheet_report(_post(admin_client, workbook, apply=True))
    license_id = License.objects.get(sku="LIC-RACE").pk
    equipment_id = Equipment.objects.get(sku="EQ-2").pk
    assignment_sheet = {"License Assignments": (["License Asset Tag", "Equipment Asset Tag"], [["LIC-RACE", "EQ-1"]])}
    start = Barrier(2, timeout=10)

    def workbook_assign():
        try:
            client = APIClient()
            client.force_authenticate(user=admin_user)
            start.wait()
            response = _post(client, assignment_sheet, apply=True)
            if response.status_code == 422:
                assert response.json()["error"]["details"][0]["code"] == "seat_limit"
                return False
            _sheet_report(response)
            return True
        finally:
            connections.close_all()

    def direct_assign():
        try:
            start.wait()
            assign_license(AssignLicenseInput(equipment_id, license_id), actor=admin_user)
            return True
        except LicenseConflict as error:
            assert error.reason == "seat_limit"
            return False
        finally:
            connections.close_all()

    with ThreadPoolExecutor(max_workers=2) as executor:
        workbook_future = executor.submit(workbook_assign)
        direct_future = executor.submit(direct_assign)
        assert workbook_future.result(timeout=20) != direct_future.result(timeout=20)
    assert LicenseAssignment.objects.filter(license_id=license_id, unassigned_at__isnull=True).count() == 1
