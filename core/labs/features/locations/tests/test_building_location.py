"""POST and PATCH /api/labs/buildings: adding, correcting and placing a building, and the database rules behind it."""

from concurrent.futures import ThreadPoolExecutor
from threading import Barrier

import pytest
from django.db import IntegrityError, close_old_connections, connections, transaction
from rest_framework.test import APIClient
from rest_framework_api_key.models import APIKey

from core.labs.models import Building, City, Country, ResourceChangeLog, Room
from tests.factories import UserFactory, grant_labs_role

pytestmark = pytest.mark.django_db

POINT = {"latitude": 10.7769, "longitude": 106.7009}


@pytest.fixture
def building():
    city = City.objects.create(name="Ho Chi Minh City")
    return Building.objects.create(name="HCM-DC1", city=city, address="1 Le Loi")


def _client(role):
    user = UserFactory(username=f"building-{role}")
    grant_labs_role(user, role)
    client = APIClient()
    client.force_authenticate(user)
    client.user = user
    return client


def _patch(client, building, body):
    return client.patch(f"/api/labs/buildings/{building.pk}", body, format="json")


def test_sets_the_location_and_a_repeat_changes_nothing(building):
    client = _client("coord")
    body = {"coordinates": POINT, "timezone": "Asia/Ho_Chi_Minh"}
    first = _patch(client, building, body)
    building.refresh_from_db()
    modified = building.modified
    second = _patch(client, building, body)
    assert first.status_code == second.status_code == 200, first.content
    assert first.json()["data"] == second.json()["data"]
    data = first.json()["data"]
    assert data["coordinates"] == POINT
    assert data["timezone"] == "Asia/Ho_Chi_Minh"
    assert data["address"] == "1 Le Loi"  # an omitted key is unchanged
    building.refresh_from_db()
    assert building.modified == modified
    assert building.last_modified_by == client.user
    assert client.get(f"/api/labs/buildings/{building.pk}").json()["data"] == data


def test_null_takes_the_building_off_the_map(building):
    client = _client("coord")
    _patch(client, building, {"coordinates": POINT, "timezone": "UTC"})
    data = _patch(client, building, {"coordinates": None, "timezone": None}).json()["data"]
    assert data["coordinates"] is None
    assert data["timezone"] is None


def test_each_change_is_kept_with_who_made_it(building):
    client = _client("coord")
    _patch(client, building, {"address": "1 Le Loi"})  # already so
    assert not ResourceChangeLog.objects.for_resource(building).exists()
    _patch(client, building, {"coordinates": POINT})
    _patch(client, building, {"coordinates": None, "address": "2 Le Loi"})
    last, first = ResourceChangeLog.objects.for_resource(building)
    assert first.old_value == {"latitude": None, "longitude": None}
    assert first.new_value == {"latitude": "10.776900", "longitude": "106.700900"}
    assert last.old_value == {"address": "1 Le Loi", **first.new_value}
    assert last.new_value == {"address": "2 Le Loi", **first.old_value}
    assert last.creator == client.user


def test_zero_is_a_position(building):
    data = _patch(_client("coord"), building, {"coordinates": {"latitude": 0, "longitude": 0}}).json()["data"]
    assert data["coordinates"] == {"latitude": 0.0, "longitude": 0.0}


@pytest.mark.parametrize(
    ("body", "field"),
    [
        ({"coordinates": {"latitude": 91, "longitude": 0}}, "coordinates"),
        ({"coordinates": {"latitude": 0, "longitude": -181}}, "coordinates"),
        ({"coordinates": {"latitude": 10.7}}, "coordinates"),
        ({"coordinates": {"latitude": "10.7", "longitude": "106.7"}}, "coordinates"),
        ({"timezone": "CET"}, "timezone"),
        ({"timezone": "+07:00"}, "timezone"),
        ({"name": " "}, "name"),
        ({"name": None}, "name"),
        ({"city_id": None}, "city_id"),
        ({"city_id": 999999}, "city_id"),
        ({"floors": 3}, "floors"),
    ],
)
def test_refuses_an_invalid_body(building, body, field):
    response = _patch(_client("coord"), building, body)
    assert response.status_code == 422, response.content
    assert field in response.content.decode()
    building.refresh_from_db()
    assert (building.latitude, building.timezone, building.name) == (None, "", "HCM-DC1")


def _post(client, body):
    return client.post("/api/labs/buildings", body, format="json")


def test_adds_a_building_with_its_place_in_one_request():
    city = City.objects.create(name="Hanoi")
    client = _client("coord")
    body = {
        "name": " HAN-LAB ",
        "city_id": city.pk,
        "address": "1 Trang Tien",
        "coordinates": POINT,
        "timezone": "Asia/Ho_Chi_Minh",
    }
    response = _post(client, body)
    assert response.status_code == 201, response.content
    data = response.json()["data"]
    assert data["name"] == "HAN-LAB"
    assert data["city"] == {"id": city.pk, "name": "Hanoi"}
    assert (data["address"], data["coordinates"], data["timezone"]) == ("1 Trang Tien", POINT, "Asia/Ho_Chi_Minh")
    assert client.get(response["Location"]).json()["data"] == data
    building = Building.objects.get(pk=data["id"])
    assert building.creator == client.user
    (log,) = ResourceChangeLog.objects.for_resource(building)
    assert (log.action, log.old_value, log.creator) == ("CREATE", {}, client.user)
    assert log.new_value["latitude"] == "10.776900"


def test_only_the_name_and_the_city_are_needed(building):
    data = _post(_client("coord"), {"name": "Annex", "city_id": building.city_id}).json()["data"]
    assert (data["address"], data["coordinates"], data["timezone"]) == ("", None, None)


def test_a_city_holds_a_name_once(building):
    client = _client("coord")
    body = {"name": building.name, "city_id": building.city_id}
    refused = _post(client, body)
    assert refused.status_code == 409, refused.content
    assert "already has a building with this name" in refused.content.decode()
    elsewhere = _post(client, {**body, "city_id": City.objects.create(name="Hanoi").pk})
    assert elsewhere.status_code == 201
    moved = client.patch(
        f"/api/labs/buildings/{elsewhere.json()['data']['id']}", {"city_id": building.city_id}, format="json"
    )
    assert moved.status_code == 409


@pytest.mark.parametrize(
    ("change", "field"),
    [
        ({"name": ""}, "name"),
        ({"name": "x" * 101}, "name"),
        ({"city_id": 999999}, "city_id"),
        ({"coordinates": {"latitude": 91, "longitude": 0}}, "coordinates"),
        ({"coordinates": {"longitude": 0}}, "coordinates"),
        ({"timezone": "CET"}, "timezone"),
        ({"latitude": 10}, "latitude"),
    ],
)
def test_refuses_to_add_an_invalid_building(building, change, field):
    response = _post(_client("coord"), {"name": "Annex", "city_id": building.city_id, **change})
    assert response.status_code == 422, response.content
    assert field in response.content.decode()
    assert Building.objects.count() == 1


def test_writes_refuse_an_unknown_query_parameter(building):
    client = _client("coord")
    body = {"name": "Annex", "city_id": building.city_id}
    created = client.post("/api/labs/buildings?dry_run=1", body, format="json")
    changed = client.patch(f"/api/labs/buildings/{building.pk}?dry_run=1", body, format="json")
    assert created.status_code == changed.status_code == 400
    assert Building.objects.get().name == "HCM-DC1"


def test_a_new_building_needs_a_name_and_a_city():
    body = _post(_client("coord"), {})
    assert body.status_code == 422
    assert {detail["field"] for detail in body.json()["error"]["details"]} == {"name", "city_id"}


@pytest.mark.parametrize(("role", "status"), [("member", 403), ("coord", 201), ("admin", 201)])
def test_only_the_location_catalog_writers_add_a_building(building, role, status):
    assert _post(_client(role), {"name": "Annex", "city_id": building.city_id}).status_code == status


def test_renames_a_building_and_moves_it_to_another_city(building):
    city = City.objects.create(name="Hanoi")
    data = _patch(_client("coord"), building, {"name": "HAN-DC1", "city_id": city.pk}).json()["data"]
    assert (data["name"], data["city"]["name"], data["address"]) == ("HAN-DC1", "Hanoi", "1 Le Loi")


def test_the_rooms_of_a_building_follow_it_to_another_city(building):
    room = Room(sku="RM-1", name="Lab", building=building)
    room.save()
    vietnam = Country.objects.create(code="VN", name="Vietnam")
    city = City.objects.create(name="Hanoi", country=vietnam)
    client = _client("coord")
    assert _patch(client, building, {"city_id": city.pk}).status_code == 200
    room.refresh_from_db()
    assert (room.city, room.country) == (city, vietnam)
    assert room.last_modified_by.username == "building-coord"
    renamed = client.patch(f"/api/labs/rooms/{room.pk}", {"name": "Radar lab"}, format="json")
    assert renamed.status_code == 200, renamed.content
    (log,) = ResourceChangeLog.objects.for_resource(building)
    assert (log.old_value, log.new_value) == ({"city_id": building.city_id}, {"city_id": city.pk})


@pytest.mark.parametrize("method", ["post", "patch"])
def test_a_key_without_write_access_changes_nothing(building, method):
    _, key = APIKey.objects.create_key(name="reader")
    path = "/api/labs/buildings" + (f"/{building.pk}" if method == "patch" else "")
    response = getattr(APIClient(), method)(
        path, {"name": "Annex", "city_id": building.city_id}, format="json", HTTP_AUTHORIZATION=f"Api-Key {key}"
    )
    assert response.status_code in (401, 403)
    assert Building.objects.get().name == "HCM-DC1"


@pytest.mark.django_db(transaction=True)
def test_two_people_adding_one_building_get_one():
    city = City.objects.create(name="Hanoi")
    clients = [_client("coord"), _client("admin")]
    start = Barrier(2)

    def add(client):
        close_old_connections()
        try:
            start.wait(timeout=10)
            return _post(client, {"name": "HAN-LAB", "city_id": city.pk}).status_code
        finally:
            connections.close_all()

    with ThreadPoolExecutor(max_workers=2) as pool:
        assert sorted(pool.map(add, clients)) == [201, 409]
    assert Building.objects.count() == 1


def test_a_missing_building_is_not_found():
    assert _client("coord").patch("/api/labs/buildings/999999", {}, format="json").status_code == 404


@pytest.mark.parametrize(("role", "status"), [("member", 403), ("coord", 200), ("admin", 200)])
def test_only_the_location_catalog_writers_place_a_building(building, role, status):
    assert _patch(_client(role), building, {"coordinates": POINT}).status_code == status


def test_an_anonymous_caller_is_refused(building):
    assert _patch(APIClient(), building, {"coordinates": POINT}).status_code in (401, 403)


@pytest.mark.parametrize(
    "values",
    [{"latitude": 10}, {"longitude": 10}, {"latitude": 91, "longitude": 0}, {"latitude": 0, "longitude": 181}],
)
def test_the_database_refuses_half_a_position_or_one_off_the_globe(building, values):
    with pytest.raises(IntegrityError, match="building_coordinates_valid"), transaction.atomic():
        Building.objects.filter(pk=building.pk).update(**values)
