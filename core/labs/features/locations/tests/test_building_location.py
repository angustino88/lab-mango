"""PATCH /api/labs/buildings/{id}: coordinates, time zone and address, and the database rule behind them."""

import pytest
from django.db import IntegrityError, transaction
from rest_framework.test import APIClient

from core.labs.models import Building, City, ResourceChangeLog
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
        ({"name": "Renamed"}, "name"),
    ],
)
def test_refuses_an_invalid_body(building, body, field):
    response = _patch(_client("coord"), building, body)
    assert response.status_code == 422, response.content
    assert field in response.content.decode()
    building.refresh_from_db()
    assert (building.latitude, building.timezone, building.name) == (None, "", "HCM-DC1")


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
