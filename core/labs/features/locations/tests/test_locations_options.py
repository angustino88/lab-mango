"""Tests for locations selectors and catalog endpoints (ADR 002)."""

import pytest
from django.contrib.auth import get_user_model
from rest_framework import status
from rest_framework.test import APIClient

from core.labs.models import Building, City, Country, Room, Station, StationType
from tests.factories import grant_labs_role


@pytest.fixture()
def actor(db):
    return get_user_model().objects.create_user(username="loc_user", email="loc@example.com")


@pytest.fixture()
def client(actor):
    c = APIClient()
    grant_labs_role(actor, "coord")
    c.force_authenticate(user=actor)
    return c


def _assert_needs_a_filter(response, fields):
    assert response.status_code == status.HTTP_400_BAD_REQUEST, response.content
    error = response.json()["error"]
    assert error["code"] == "invalid_query"
    assert {item["field"] for item in error["details"]} == fields


@pytest.mark.django_db
def test_include_ids_alone_does_not_satisfy_the_filter_rule(client):
    room = Room.objects.create(sku="R-INC", name="Room")
    _assert_needs_a_filter(
        client.get(f"/api/labs/rooms/options?include_ids={room.pk}"), {"q", "building_id", "city_id"}
    )


@pytest.mark.django_db
def test_country_options(client):
    Country.objects.create(name="Germany", code="DE")
    resp = client.get("/api/labs/countries/options")
    assert resp.status_code == status.HTTP_200_OK
    assert "ETag" in resp.headers
    assert any(item["name"] == "Germany" and item["sku"] == "DE" for item in resp.data["data"])


@pytest.mark.django_db
def test_city_options_filtering(client):
    de = Country.objects.create(name="Germany", code="DE")
    city = City.objects.create(name="Berlin", country=de)

    # OPT-11: a large catalog needs q or a parent filter
    _assert_needs_a_filter(client.get("/api/labs/cities/options"), {"q", "country_id"})

    # Filter with q
    resp_q = client.get("/api/labs/cities/options?q=Ber")
    assert resp_q.status_code == status.HTTP_200_OK
    assert resp_q.data["data"] == [{"id": city.pk, "sku": None, "name": "Berlin"}]

    # Filter with country_id
    resp_cid = client.get(f"/api/labs/cities/options?country_id={de.pk}")
    assert resp_cid.status_code == status.HTTP_200_OK
    assert any(item["name"] == "Berlin" for item in resp_cid.data["data"])


@pytest.mark.django_db
def test_building_options(client):
    de = Country.objects.create(name="Germany", code="DE")
    city = City.objects.create(name="Stuttgart", country=de)
    b = Building.objects.create(name="Building 101", city=city)

    _assert_needs_a_filter(client.get("/api/labs/buildings/options"), {"q", "city_id"})
    assert client.get(f"/api/labs/buildings/options?city_id={city.pk}").status_code == status.HTTP_200_OK

    # Filter with q
    resp = client.get("/api/labs/buildings/options?q=101")
    assert resp.status_code == status.HTTP_200_OK
    assert resp.data["data"] == [{"id": b.pk, "sku": None, "name": "Building 101"}]


@pytest.mark.django_db
def test_room_options(client):
    room = Room.objects.create(name="Lab Room 1", sku="ROOM-01")

    # OPT-11: a large catalog needs q or a parent filter
    _assert_needs_a_filter(client.get("/api/labs/rooms/options"), {"q", "building_id", "city_id"})

    resp = client.get("/api/labs/rooms/options?q=Room")
    assert resp.status_code == status.HTTP_200_OK
    assert resp.data["data"] == [{"id": room.pk, "sku": "ROOM-01", "name": "Lab Room 1"}]


@pytest.mark.django_db
def test_station_and_station_type_options(client):
    st_type = StationType.objects.create(name="Soldering Station")
    st = Station.objects.create(name="Bench Station 1", sku="ST-01", type=st_type)

    # Station type is small: returns all without filter
    resp_type = client.get("/api/labs/station-types/options")
    assert resp_type.status_code == status.HTTP_200_OK
    assert any(item["name"] == "Soldering Station" and item["sku"] is None for item in resp_type.data["data"])

    # OPT-11: a large catalog needs q or a parent filter
    _assert_needs_a_filter(client.get("/api/labs/stations/options"), {"q", "room_id", "station_type_id"})

    resp_st = client.get("/api/labs/stations/options?q=Station")
    assert resp_st.status_code == status.HTTP_200_OK
    assert resp_st.data["data"] == [{"id": st.pk, "sku": "ST-01", "name": "Bench Station 1"}]


@pytest.mark.django_db
def test_room_and_station_options_accept_a_parent_filter_with_include_ids(client):
    de = Country.objects.create(name="Germany", code="DE")
    city = City.objects.create(name="Munich", country=de)
    building = Building.objects.create(name="Building 7", city=city)
    inside = Room.objects.create(name="Inside Room", sku="ROOM-IN", building=building)
    outside = Room.objects.create(name="Outside Room", sku="ROOM-OUT")
    station = Station.objects.create(name="Inside Station", sku="ST-IN", room=inside)
    other = Station.objects.create(name="Other Station", sku="ST-OUT", room=outside)

    rooms = client.get(f"/api/labs/rooms/options?building_id={building.pk}")
    assert rooms.status_code == status.HTTP_200_OK, rooms.content
    assert [item["id"] for item in rooms.data["data"]] == [inside.pk]

    # include_ids adds a selected value that the filter would leave out.
    with_selected = client.get(f"/api/labs/rooms/options?building_id={building.pk}&include_ids={outside.pk}")
    assert with_selected.status_code == status.HTTP_200_OK, with_selected.content
    assert {item["id"] for item in with_selected.data["data"]} == {inside.pk, outside.pk}

    stations = client.get(f"/api/labs/stations/options?room_id={inside.pk}")
    assert stations.status_code == status.HTTP_200_OK, stations.content
    assert [item["id"] for item in stations.data["data"]] == [station.pk]
    assert other.pk not in {item["id"] for item in stations.data["data"]}
