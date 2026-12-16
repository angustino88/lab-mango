"""Internal transfers: the source unit comes from the organisation's departments and groups."""

import pytest
from rest_framework.test import APIClient

from core.labs.features.procurement.tests.test_receiving_workflow import (
    BASE,
    PDF,
    _change,
    _create_channel,
    _etag,
    _upload,
)
from core.labs.models import Department, Group, RequisitionAuditEvent
from core.users.models import User
from tests.factories import grant_labs_role

pytestmark = pytest.mark.django_db


@pytest.fixture(autouse=True)
def _media(settings, tmp_path):
    settings.MEDIA_ROOT = str(tmp_path)
    settings.STORAGES = {
        **settings.STORAGES,
        "default": {"BACKEND": "django.core.files.storage.FileSystemStorage"},
    }


@pytest.fixture
def admin():
    return grant_labs_role(User.objects.create_user(username="transfer-admin", display_name="Transfer Admin"), "admin")


@pytest.fixture
def client(admin):
    result = APIClient()
    result.force_authenticate(admin)
    return result


@pytest.fixture
def units(admin):
    eds = Department.objects.create(name="EDS", creator=admin)
    adas = Department.objects.create(name="ADAS Validation", creator=admin)
    closed = Department.objects.create(name="Closed unit", active=False, creator=admin)
    eds1 = Group.objects.create(name="EDS1", department=eds, creator=admin)
    Group.objects.create(name="EDS-old", department=eds, active=False, creator=admin)
    adas2 = Group.objects.create(name="ADAS2", department=adas, creator=admin)
    return {"eds": eds, "adas": adas, "closed": closed, "eds1": eds1, "adas2": adas2}


def _approve(client, requisition_id):
    _upload(client, requisition_id, name="transfer.pdf", document_type="transfer_record", content=PDF + b"transfer\n")
    return _change(client, requisition_id, "ordered")


def test_source_units_list_active_departments_with_their_active_groups(client, units):
    response = client.get(f"{BASE}/source-units")

    assert response.status_code == 200, response.content
    assert response.json()["data"] == [
        {"id": units["adas"].pk, "name": "ADAS Validation", "groups": [{"id": units["adas2"].pk, "name": "ADAS2"}]},
        {"id": units["eds"].pk, "name": "EDS", "groups": [{"id": units["eds1"].pk, "name": "EDS1"}]},
    ]


def test_a_transfer_names_its_source_unit_and_reads_it_as_the_counterparty(client, units):
    requisition_id = _create_channel(
        client, "internal_transfer", source_department_id=units["eds"].pk, source_group_id=units["eds1"].pk
    )

    data = client.get(f"{BASE}/{requisition_id}").json()["data"]
    assert data["source_department"] == {"id": units["eds"].pk, "name": "EDS"}
    assert data["source_group"] == {"id": units["eds1"].pk, "name": "EDS1"}
    assert data["supplier"] == "EDS · EDS1"
    created = RequisitionAuditEvent.objects.get(requisition_id=requisition_id, action="create")
    assert created.after["source_group"] == {"id": units["eds1"].pk, "name": "EDS1"}


@pytest.mark.parametrize(
    ("payload", "field"),
    [
        ({"source_group_id": "adas2", "source_department_id": "eds"}, "source_group_id"),  # group of another unit
        ({"source_department_id": "closed"}, "source_department_id"),  # inactive department
        ({"source_department_id": "eds", "channel": "company_procurement"}, "source"),
    ],
)
def test_the_source_unit_must_be_an_active_unit_of_a_transfer(client, units, payload, field):
    body = {key: units[value].pk for key, value in payload.items() if key != "channel"}
    response = client.post(
        BASE,
        {
            "request_date": "2026-11-01",
            "sourcing_channel": payload.get("channel", "internal_transfer"),
            **body,
            "items": [{"description": "Scope", "quantity": 1, "unit_price": {"amount": "0.00", "currency": "EUR"}}],
        },
        format="json",
    )

    assert response.status_code == 422, response.content
    assert field in response.content.decode()


def test_a_group_alone_names_its_department(client, units):
    requisition_id = _create_channel(client, "internal_transfer", source_group_id=units["adas2"].pk)

    data = client.get(f"{BASE}/{requisition_id}").json()["data"]
    assert data["source_department"]["id"] == units["adas"].pk
    assert data["supplier"] == "ADAS Validation · ADAS2"


def test_a_transfer_cannot_be_approved_without_its_source_department(client, units):
    requisition_id = _create_channel(client, "internal_transfer")

    missing = _approve(client, requisition_id)
    assert missing.status_code == 422, missing.content
    assert "source_department_id" in missing.json()["error"]["details"] or "department" in missing.content.decode()

    etag, _ = _etag(client, requisition_id)
    named = client.patch(
        f"{BASE}/{requisition_id}/draft", {"source_department_id": units["eds"].pk}, format="json", HTTP_IF_MATCH=etag
    )
    assert named.status_code == 200, named.content
    assert named.json()["data"]["source_department"] == {"id": units["eds"].pk, "name": "EDS"}
    assert _change(client, requisition_id, "ordered").status_code == 200


def test_changing_the_department_clears_the_group_and_leaving_the_channel_drops_the_unit(client, units):
    requisition_id = _create_channel(
        client, "internal_transfer", source_department_id=units["eds"].pk, source_group_id=units["eds1"].pk
    )
    etag, _ = _etag(client, requisition_id)
    moved = client.patch(
        f"{BASE}/{requisition_id}/draft", {"source_department_id": units["adas"].pk}, format="json", HTTP_IF_MATCH=etag
    )
    assert moved.status_code == 200, moved.content
    assert moved.json()["data"]["source_group"] is None
    assert moved.json()["data"]["supplier"] == "ADAS Validation"

    etag, _ = _etag(client, requisition_id)
    ignored = client.patch(f"{BASE}/{requisition_id}/draft", {"supplier": "Typed"}, format="json", HTTP_IF_MATCH=etag)
    assert ignored.json()["data"]["supplier"] == "ADAS Validation"  # the unit's name stays the counterparty

    etag, _ = _etag(client, requisition_id)
    left = client.patch(
        f"{BASE}/{requisition_id}/draft",
        {"sourcing_channel": "company_procurement"},
        format="json",
        HTTP_IF_MATCH=etag,
    )
    assert left.status_code == 200, left.content
    data = left.json()["data"]
    assert (data["source_department"], data["source_group"], data["supplier"]) == (None, None, "")
    event = RequisitionAuditEvent.objects.filter(requisition_id=requisition_id, action="update").last()
    assert event.before["source_department"]["id"] == units["adas"].pk and event.after["source_department"] is None


def test_the_register_and_its_summary_filter_by_source_unit(client, units):
    eds = _create_channel(client, "internal_transfer", source_department_id=units["eds"].pk)
    eds1 = _create_channel(client, "internal_transfer", source_group_id=units["eds1"].pk)
    _create_channel(client, "internal_transfer", source_department_id=units["adas"].pk)
    _create_channel(client, "company_procurement")

    by_department = client.get(BASE, {"source_department": units["eds"].pk}).json()["data"]
    assert sorted(row["id"] for row in by_department) == sorted([eds, eds1])
    assert by_department[0]["source_department"]["name"] == "EDS"
    by_group = client.get(BASE, {"source_group": units["eds1"].pk}).json()["data"]
    assert [row["id"] for row in by_group] == [eds1]
    summary = client.get(f"{BASE}/summary", {"source_department": units["eds"].pk}).json()["data"]
    assert summary["total_count"] == 2


def test_a_duplicate_keeps_an_active_source_unit(client, units):
    source = _create_channel(
        client, "internal_transfer", source_department_id=units["eds"].pk, source_group_id=units["eds1"].pk
    )
    copy = client.post(f"{BASE}/{source}/actions/duplicate", {}, format="json")
    assert copy.status_code == 201, copy.content
    data = client.get(f"{BASE}/{copy.json()['data']['id']}").json()["data"]
    assert (data["source_department"]["id"], data["source_group"]["id"]) == (units["eds"].pk, units["eds1"].pk)

    units["eds1"].active = False
    units["eds1"].save()
    copy = client.post(f"{BASE}/{source}/actions/duplicate", {}, format="json")
    data = client.get(f"{BASE}/{copy.json()['data']['id']}").json()["data"]
    assert (data["source_department"]["id"], data["source_group"]) == (units["eds"].pk, None)


# --- Storekeepers raise transfers ------------------------------------------------------------------------------


@pytest.fixture
def keeper():
    return grant_labs_role(User.objects.create_user(username="transfer-keeper", display_name="Keeper"), "storekeeper")


def _as(user):
    result = APIClient()
    result.force_authenticate(user)
    return result


def test_a_storekeeper_raises_a_transfer_that_an_approver_confirms_before_it_is_committed(keeper, admin, units):
    store = _as(keeper)
    requisition_id = _create_channel(store, "internal_transfer", source_department_id=units["eds"].pk)
    data = store.get(f"{BASE}/{requisition_id}").json()["data"]
    assert data["owner"]["id"] == keeper.pk and data["access"]["can_edit_draft"]
    assert data["approval"]["is_required"] is True  # segregation of duties: they will also receive it

    # The storekeeper keeps it a transfer: no purchase, donation or loan of their own.
    etag, _ = _etag(store, requisition_id)
    switched = store.patch(
        f"{BASE}/{requisition_id}/draft",
        {"sourcing_channel": "company_procurement"},
        format="json",
        HTTP_IF_MATCH=etag,
    )
    assert switched.status_code == 403, switched.content
    assert switched.json()["error"]["code"] == "requisition_channel_forbidden"

    blocked = _approve(store, requisition_id)
    assert blocked.status_code == 409, blocked.content  # approval first
    requested = store.post(
        f"{BASE}/{requisition_id}/actions/request-approval",
        {"approver_ids": [admin.pk]},
        format="json",
        HTTP_IF_MATCH=_etag(store, requisition_id)[0],
    )
    assert requested.status_code == 200, requested.content
    approved = _as(admin).post(
        f"{BASE}/{requisition_id}/actions/approve", {}, format="json", HTTP_IF_MATCH=_etag(store, requisition_id)[0]
    )
    assert approved.status_code == 200, approved.content
    committed = _change(store, requisition_id, "ordered")
    assert committed.status_code == 200, committed.content


@pytest.mark.parametrize("channel", ["company_procurement", "donation", "loan"])
def test_a_storekeeper_cannot_raise_other_channels(keeper, channel):
    response = _as(keeper).post(
        BASE,
        {
            "request_date": "2026-11-01",
            "sourcing_channel": channel,
            "items": [{"description": "Scope", "quantity": 1, "unit_price": {"amount": "0.00", "currency": "EUR"}}],
        },
        format="json",
    )

    assert response.status_code == 403, response.content
    assert response.json()["error"]["code"] == "requisition_channel_forbidden"


def test_a_storekeeper_duplicates_only_transfers(keeper, client, units):
    purchase = _create_channel(client, "company_procurement")
    assert _change(client, purchase, "submitted").status_code == 200  # sent: the storekeeper now sees it
    copy = _as(keeper).post(f"{BASE}/{purchase}/actions/duplicate", {}, format="json")
    assert copy.status_code == 403, copy.content

    transfer = _create_channel(_as(keeper), "internal_transfer", source_department_id=units["eds"].pk)
    copy = _as(keeper).post(f"{BASE}/{transfer}/actions/duplicate", {}, format="json")
    assert copy.status_code == 201, copy.content


def test_a_requester_transfer_needs_no_approval_by_default(client, units):
    requisition_id = _create_channel(client, "internal_transfer", source_department_id=units["eds"].pk)

    assert client.get(f"{BASE}/{requisition_id}").json()["data"]["approval"]["is_required"] is False
    assert _approve(client, requisition_id).status_code == 200


def test_a_named_source_unit_cannot_be_retyped_through_the_references(client, units):
    requisition_id = _create_channel(client, "internal_transfer", source_department_id=units["eds"].pk)
    assert _approve(client, requisition_id).status_code == 200

    etag, _ = _etag(client, requisition_id)
    retyped = client.post(
        f"{BASE}/{requisition_id}/actions/update-references",
        {"supplier": "Somebody else", "reason": "Typo in the unit"},
        format="json",
        HTTP_IF_MATCH=etag,
    )
    assert retyped.status_code == 422, retyped.content
    assert client.get(f"{BASE}/{requisition_id}").json()["data"]["supplier"] == "EDS"


# --- A user or a typed-in source ------------------------------------------------------------------------------


def test_a_transfer_can_come_from_a_lab_mango_user(client, admin, units):
    giver = User.objects.create_user(username="nam", display_name="Nam Tran")
    requisition_id = _create_channel(client, "internal_transfer", source_user_id=giver.pk)

    data = client.get(f"{BASE}/{requisition_id}").json()["data"]
    assert data["source_user"] == {"id": giver.pk, "username": "nam", "display_name": "Nam Tran"}
    assert (data["supplier"], data["source_department"], data["source_name"]) == ("Nam Tran", None, "")
    assert [row["id"] for row in client.get(BASE, {"source_user": giver.pk}).json()["data"]] == [requisition_id]
    assert _approve(client, requisition_id).status_code == 200


def test_a_transfer_can_come_from_a_team_or_person_outside_lab_mango(client, units):
    requisition_id = _create_channel(client, "internal_transfer", source_name="  Partner lab, Dr. Mai  ")

    data = client.get(f"{BASE}/{requisition_id}").json()["data"]
    assert (data["source_name"], data["supplier"], data["source_user"]) == (
        "Partner lab, Dr. Mai",
        "Partner lab, Dr. Mai",
        None,
    )
    assert [row["id"] for row in client.get(BASE, {"q": "partner lab"}).json()["data"]] == [requisition_id]
    created = RequisitionAuditEvent.objects.get(requisition_id=requisition_id, action="create")
    assert created.after["source_name"] == "Partner lab, Dr. Mai"
    assert _approve(client, requisition_id).status_code == 200


def test_a_transfer_names_one_kind_of_source_and_switching_replaces_it(client, admin, units):
    both = client.post(
        BASE,
        {
            "request_date": "2026-11-01",
            "sourcing_channel": "internal_transfer",
            "source_department_id": units["eds"].pk,
            "source_name": "Someone",
            "items": [{"description": "Scope", "quantity": 1, "unit_price": {"amount": "0.00", "currency": "EUR"}}],
        },
        format="json",
    )
    assert both.status_code == 422, both.content

    requisition_id = _create_channel(
        client, "internal_transfer", source_department_id=units["eds"].pk, source_group_id=units["eds1"].pk
    )
    etag, _ = _etag(client, requisition_id)
    typed = client.patch(
        f"{BASE}/{requisition_id}/draft", {"source_name": "Visiting team"}, format="json", HTTP_IF_MATCH=etag
    )
    assert typed.status_code == 200, typed.content
    data = typed.json()["data"]
    assert (data["source_department"], data["source_group"], data["source_name"], data["supplier"]) == (
        None,
        None,
        "Visiting team",
        "Visiting team",
    )
    etag, _ = _etag(client, requisition_id)
    person = client.patch(
        f"{BASE}/{requisition_id}/draft", {"source_user_id": admin.pk}, format="json", HTTP_IF_MATCH=etag
    )
    assert person.status_code == 200, person.content
    assert (person.json()["data"]["source_name"], person.json()["data"]["supplier"]) == ("", "Transfer Admin")


def test_inactive_users_cannot_be_named_and_people_are_searchable(client):
    gone = User.objects.create_user(username="gone", display_name="Gone Person", is_active=False)
    User.objects.create_user(username="nam", display_name="Nam Tran")

    response = client.post(
        BASE,
        {
            "request_date": "2026-11-01",
            "sourcing_channel": "internal_transfer",
            "source_user_id": gone.pk,
            "items": [{"description": "Scope", "quantity": 1, "unit_price": {"amount": "0.00", "currency": "EUR"}}],
        },
        format="json",
    )
    assert response.status_code == 422, response.content
    people = client.get(f"{BASE}/source-people", {"q": "nam"}).json()["data"]
    assert [person["display_name"] for person in people] == ["Nam Tran"]
    assert "Gone Person" not in [p["display_name"] for p in client.get(f"{BASE}/source-people").json()["data"]]


def test_a_duplicate_keeps_a_typed_in_source(client):
    source = _create_channel(client, "internal_transfer", source_name="Partner lab")
    copy = client.post(f"{BASE}/{source}/actions/duplicate", {}, format="json")
    assert copy.status_code == 201, copy.content
    assert client.get(f"{BASE}/{copy.json()['data']['id']}").json()["data"]["source_name"] == "Partner lab"
