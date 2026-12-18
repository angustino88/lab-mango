"""Service records: record, history, due list, certificates, access and the calibration status they drive.

Design: docs/proposals/maintenance-service-records.md.
"""

import threading
from datetime import timedelta

import pytest
from django.core.exceptions import ValidationError
from django.core.files.uploadedfile import SimpleUploadedFile
from django.db import close_old_connections, connection
from django.test.utils import CaptureQueriesContext
from django.utils import timezone
from rest_framework.test import APIClient

from core.labs.features.maintenance.public import (
    RecordServiceInput,
    ServiceRecordExists,
    list_due_service_records,
    record_service,
)
from core.labs.models import Equipment, ResourceServiceRecord, Room
from core.users.models import User
from tests.factories import create_computing_equipment, grant_labs_role

URL = "/api/labs/service-records"
PDF = b"%PDF-1.7\n%test certificate\n"


@pytest.fixture(autouse=True)
def media(settings, tmp_path):
    settings.MEDIA_ROOT = str(tmp_path)
    return tmp_path


@pytest.fixture
def coordinator(db):
    return grant_labs_role(User.objects.create_user(username="maint-coord", display_name="Coord"), "coord")


@pytest.fixture
def client(coordinator):
    result = APIClient()
    result.force_authenticate(coordinator)
    return result


@pytest.fixture
def unit(db):
    return create_computing_equipment(sku="MT-1", name="Scope 1")


def _ago(days):
    return timezone.now() - timedelta(days=days)


def _in(days):
    return timezone.now() + timedelta(days=days)


def _record(resource_type, resource_id, *, kind="calibration", performed_at=None, next_due_at=None, result="pass"):
    return record_service(
        RecordServiceInput(
            resource_type=resource_type,
            resource_id=resource_id,
            kind=kind,
            performed_at=performed_at or _ago(1),
            next_due_at=next_due_at,
            result=result,
        ),
        actor=None,
    )


def _body(unit, **overrides):
    return {
        "resource_type": "equipment",
        "resource_id": unit.pk,
        "kind": "calibration",
        "performed_at": _ago(2).isoformat(),
        "next_due_at": _in(363).isoformat(),
        "vendor": "Cal Lab Ltd",
        "certificate_no": "C-2026-001",
        **overrides,
    }


# Recording ---------------------------------------------------------------------------------


@pytest.mark.django_db
def test_record_a_calibration(client, coordinator, unit):
    response = client.post(URL, _body(unit, notes="  annual  "), format="json")

    assert response.status_code == 201, response.content
    data = response.json()["data"]
    assert data["resource"] == {"id": unit.pk, "name": "Scope 1", "type": "equipment"}
    assert data["kind"]["value"] == "calibration"
    assert data["result"]["value"] == "pass"
    assert data["due_state"]["value"] == "due_soon"
    assert data["notes"] == "annual"
    assert data["has_certificate"] is False and data["certificate_download_url"] is None
    assert data["performed_by"]["id"] == coordinator.pk
    record = ResourceServiceRecord.objects.get(pk=data["id"])
    assert record.resource == unit and record.creator == coordinator


@pytest.mark.django_db
def test_without_a_due_date_nothing_is_due(client, unit):
    response = client.post(URL, _body(unit, next_due_at=None), format="json")

    assert response.status_code == 201
    assert response.json()["data"]["due_state"] is None


@pytest.mark.django_db
@pytest.mark.parametrize(
    ("overrides", "field"),
    [
        ({"performed_at": "FUTURE"}, "performed_at"),
        ({"next_due_at": "BEFORE"}, "next_due_at"),
        ({"resource_id": 999999}, "resource_id"),
    ],
)
def test_invalid_records_are_refused(client, unit, overrides, field):
    if overrides.get("performed_at") == "FUTURE":
        overrides = {"performed_at": _in(1).isoformat(), "next_due_at": _in(30).isoformat()}
    elif overrides.get("next_due_at") == "BEFORE":
        overrides = {"next_due_at": _ago(10).isoformat()}

    response = client.post(URL, _body(unit, **overrides), format="json")

    assert response.status_code in (400, 422), response.content
    assert field in str(response.json()["error"]["details"])
    assert not ResourceServiceRecord.objects.exists()


@pytest.mark.django_db
def test_deleted_equipment_cannot_get_a_record(unit):
    Equipment.objects.filter(pk=unit.pk).update(deleted_at=timezone.now())
    with pytest.raises(ValidationError):
        _record("equipment", unit.pk)


@pytest.mark.django_db
def test_the_same_event_twice_is_refused(client, unit):
    body = _body(unit)
    first = client.post(URL, body, format="json")
    again = client.post(URL, body, format="json")

    assert again.status_code == 409
    error = again.json()["error"]
    assert error["code"] == "service_record_exists"
    assert error["details"][0]["field"] == f"service_records.{first.json()['data']['id']}"
    assert ResourceServiceRecord.objects.count() == 1


@pytest.mark.django_db(transaction=True)
def test_concurrent_identical_records_create_one_row():
    unit = create_computing_equipment(sku="MT-RACE", name="Race")
    performed_at = _ago(1)
    barrier = threading.Barrier(2)
    outcomes = []

    def worker():
        try:
            barrier.wait(timeout=10)
            _record("equipment", unit.pk, performed_at=performed_at)
            outcomes.append("created")
        except ServiceRecordExists:
            outcomes.append("exists")
        finally:
            close_old_connections()

    threads = [threading.Thread(target=worker) for _ in range(2)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=30)

    assert sorted(outcomes) == ["created", "exists"]
    assert ResourceServiceRecord.objects.filter(resource_object_id=str(unit.pk)).count() == 1


# History -------------------------------------------------------------------------------------


@pytest.mark.django_db
def test_history_is_per_resource_and_newest_first(client, unit):
    other = create_computing_equipment(sku="MT-2", name="Scope 2")
    room = Room.objects.create(name="R-MT", sku="R-MT")
    old = _record("equipment", unit.pk, performed_at=_ago(300))
    new = _record("equipment", unit.pk, kind="maintenance", performed_at=_ago(5))
    _record("equipment", other.pk)
    _record("room", room.pk, kind="safety_test")

    rows = client.get(URL, {"resource_type": "equipment", "resource_id": unit.pk}).json()["data"]
    assert [row["id"] for row in rows] == [new.pk, old.pk]

    rows = client.get(URL, {"resource_type": "room"}).json()["data"]
    assert [row["resource"]["type"] for row in rows] == ["room"]

    rows = client.get(URL, {"kind": "maintenance"}).json()["data"]
    assert [row["id"] for row in rows] == [new.pk]

    assert client.get(URL, {"resource_id": unit.pk}).status_code == 400


@pytest.mark.django_db
def test_history_query_count_does_not_grow_with_rows(client):
    room = Room.objects.create(name="R-Q", sku="R-Q")

    def count():
        with CaptureQueriesContext(connection) as queries:
            assert client.get(URL).status_code == 200
        return len(queries)

    _record("equipment", create_computing_equipment(sku="MT-Q0", name="q0").pk)
    _record("room", room.pk, kind="inspection")
    count()  # warm per-process caches (content types)
    baseline = count()
    for index in range(1, 6):
        _record("equipment", create_computing_equipment(sku=f"MT-Q{index}", name=f"q{index}").pk)
    assert count() == baseline


# Due list ------------------------------------------------------------------------------------


@pytest.mark.django_db
def test_due_list(client, unit):
    overdue = create_computing_equipment(sku="MT-OD", name="Overdue")
    later = create_computing_equipment(sku="MT-LT", name="Later")
    redone = create_computing_equipment(sku="MT-RD", name="Redone")
    retired = create_computing_equipment(sku="MT-RT", name="Retired")
    room = Room.objects.create(name="R-DUE", sku="R-DUE")

    soon = _record("equipment", unit.pk, performed_at=_ago(355), next_due_at=_in(10))
    late = _record("equipment", overdue.pk, performed_at=_ago(400), next_due_at=_ago(35))
    _record("equipment", later.pk, performed_at=_ago(10), next_due_at=_in(200))
    _record("equipment", redone.pk, performed_at=_ago(400), next_due_at=_ago(30))
    _record("equipment", redone.pk, performed_at=_ago(2), next_due_at=_in(363))  # replaces the overdue one
    _record("equipment", retired.pk, performed_at=_ago(400), next_due_at=_ago(30))
    Equipment.objects.filter(pk=retired.pk).update(lifecycle_state="retired")
    inspection = _record("room", room.pk, kind="inspection", performed_at=_ago(100), next_due_at=_in(20))

    rows = client.get(f"{URL}/due").json()["data"]
    assert [row["id"] for row in rows] == [late.pk, soon.pk, inspection.pk]
    assert [row["due_state"]["value"] for row in rows] == ["overdue", "due_soon", "due_soon"]

    assert [r["id"] for r in client.get(f"{URL}/due", {"due_state": "overdue"}).json()["data"]] == [late.pk]
    assert [r["id"] for r in client.get(f"{URL}/due", {"due_state": "due_soon"}).json()["data"]] == [
        soon.pk,
        inspection.pk,
    ]
    assert [r["id"] for r in client.get(f"{URL}/due", {"kind": "inspection"}).json()["data"]] == [inspection.pk]
    wide = client.get(f"{URL}/due", {"within_days": 365}).json()["data"]
    assert [row["resource"]["name"] for row in wide] == ["Overdue", "Scope 1", "R-DUE", "Later", "Redone"]
    assert client.get(f"{URL}/due", {"within_days": 0}).status_code == 400


@pytest.mark.django_db
def test_due_list_search(client, unit):
    other = create_computing_equipment(sku="MT-OTHER", name="Signal generator")
    room = Room.objects.create(name="Scope room", sku="R-SCOPE")
    mine = _record("equipment", unit.pk, performed_at=_ago(355), next_due_at=_in(10))
    _record("equipment", other.pk, performed_at=_ago(355), next_due_at=_in(12))
    in_room = _record("room", room.pk, kind="inspection", performed_at=_ago(100), next_due_at=_in(20))

    def ids(**params):
        return [row["id"] for row in client.get(f"{URL}/due", params).json()["data"]]

    assert ids(q="scope") == [mine.pk, in_room.pk]  # name, any resource type
    assert ids(q="mt-1") == [mine.pk]  # SKU, case-insensitive
    assert ids(q="r-scope", kind="inspection") == [in_room.pk]
    assert ids(q="nothing-like-this") == []


@pytest.mark.django_db
def test_equipment_list_sorts_by_next_calibration_due(client):
    late = create_computing_equipment(sku="MT-SORT-LATE", name="late")
    early = create_computing_equipment(sku="MT-SORT-EARLY", name="early")
    never = create_computing_equipment(sku="MT-SORT-NEVER", name="never")
    Equipment.objects.filter(pk__in=[late.pk, early.pk, never.pk]).update(calibration_required=True)
    _record("equipment", late.pk, performed_at=_ago(10), next_due_at=_in(300))
    _record("equipment", early.pk, performed_at=_ago(10), next_due_at=_in(20))

    def skus(ordering):
        params = {"q": "MT-SORT", "ordering": ordering}
        return [row["sku"] for row in client.get("/api/labs/equipment", params).json()["data"]]

    # Units without a due date come last in both directions.
    assert skus("next_calibration_due_at") == ["MT-SORT-EARLY", "MT-SORT-LATE", "MT-SORT-NEVER"]
    assert skus("-next_calibration_due_at") == ["MT-SORT-LATE", "MT-SORT-EARLY", "MT-SORT-NEVER"]
    assert skus("-last_calibrated_at")[-1] == "MT-SORT-NEVER"


@pytest.mark.django_db
def test_due_list_query_count_does_not_grow_with_rows(client):
    def count():
        with CaptureQueriesContext(connection) as queries:
            assert client.get(f"{URL}/due").status_code == 200
        return len(queries)

    room = Room.objects.create(name="R-DQ", sku="R-DQ")
    _record("room", room.pk, kind="inspection", performed_at=_ago(10), next_due_at=_in(5))
    _record("equipment", create_computing_equipment(sku="MT-D0", name="d0").pk, next_due_at=_in(5))
    count()  # warm per-process caches (content types)
    baseline = count()
    for index in range(1, 6):
        _record("equipment", create_computing_equipment(sku=f"MT-D{index}", name=f"d{index}").pk, next_due_at=_in(5))
    assert count() == baseline
    assert len(list_due_service_records()) == 7


# Certificates --------------------------------------------------------------------------------


def _upload(client, record_id, content=PDF, name="cert.pdf"):
    return client.post(
        f"{URL}/{record_id}/actions/attach-certificate",
        {"file": SimpleUploadedFile(name, content)},
        format="multipart",
    )


@pytest.mark.django_db
def test_attach_and_download_a_certificate(client, unit, media):
    record = _record("equipment", unit.pk)

    response = _upload(client, record.pk)
    assert response.status_code == 200, response.content
    data = response.json()["data"]
    assert data["has_certificate"] is True
    assert data["certificate_download_url"] == f"{URL}/{record.pk}/certificate"
    stored = ResourceServiceRecord.objects.get(pk=record.pk).certificate.name
    directory, _, file_name = (stored or "").partition("/")
    assert directory == "service_certificates" and file_name != "cert.pdf" and len(file_name) == 36  # random name

    download = client.get(data["certificate_download_url"])
    assert download.status_code == 200
    assert b"".join(download.streaming_content) == PDF
    assert download["Content-Type"] == "application/pdf"
    assert "attachment" in download["Content-Disposition"]

    again = _upload(client, record.pk)
    assert again.status_code == 409
    assert again.json()["error"]["code"] == "service_record_certificate_exists"
    assert len(list((media / "service_certificates").iterdir())) == 1  # the refused file was removed


@pytest.mark.django_db
@pytest.mark.parametrize(
    ("content", "name"),
    [
        (b"MZ\x90\x00not a pdf", "cert.pdf"),
        (PDF, "cert.exe"),
        (b"", "cert.pdf"),
        (b"\x89PNG\r\n\x1a\n" + b"0" * (10 * 1024 * 1024), "big.png"),
    ],
)
def test_bad_certificates_are_refused(client, unit, media, content, name):
    record = _record("equipment", unit.pk)

    response = _upload(client, record.pk, content=content, name=name)

    assert response.status_code in (400, 422), response.content
    assert not ResourceServiceRecord.objects.get(pk=record.pk).certificate
    assert not (media / "service_certificates").exists()


@pytest.mark.django_db
def test_missing_certificate_and_record_are_404(client, unit):
    record = _record("equipment", unit.pk)
    assert client.get(f"{URL}/{record.pk}/certificate").status_code == 404
    assert client.get(f"{URL}/999999").status_code == 404
    assert _upload(client, 999999).status_code == 404


# Access --------------------------------------------------------------------------------------


@pytest.mark.django_db
def test_only_lab_operators_read_and_write(unit):
    record = _record("equipment", unit.pk)
    _upload_client = APIClient()
    member = grant_labs_role(User.objects.create_user(username="maint-member"), "member")
    _upload_client.force_authenticate(member)

    assert _upload_client.get(URL).status_code == 403
    assert _upload_client.get(f"{URL}/due").status_code == 403
    assert _upload_client.get(f"{URL}/{record.pk}/certificate").status_code == 403
    assert _upload_client.post(URL, _body(unit), format="json").status_code == 403
    assert APIClient().get(URL).status_code in (401, 403)


# Calibration status on equipment --------------------------------------------------------------


@pytest.mark.django_db
def test_recording_calibration_updates_the_equipment_status(client, unit):
    Equipment.objects.filter(pk=unit.pk).update(calibration_required=True)
    detail = f"/api/labs/equipment/{unit.pk}"

    def status():
        return client.get(detail).json()["data"]["calibration_status"]["value"]

    assert status() == "needed"
    client.post(URL, _body(unit, performed_at=_ago(400).isoformat(), next_due_at=_ago(35).isoformat()), format="json")
    assert status() == "overdue"
    client.post(URL, _body(unit, performed_at=_ago(1).isoformat(), next_due_at=None), format="json")
    assert status() == "ok"
