"""GET /api/labs/benches/downtimes: when benches are down, for everyone who can book them."""

from datetime import timedelta

import pytest
from django.db import connection
from django.test.utils import CaptureQueriesContext
from rest_framework.test import APIClient

from core.labs.features.bench_bookings.queries.bench_downtimes import list_bench_downtimes
from core.labs.models import Bench, DowntimeBookingAccess, ResourceDowntime, Room, Station
from core.users.tests.factories import UserFactory
from tests.factories import grant_labs_role

URL = "/api/labs/benches/downtimes"
FIELDS = {"id", "bench_ids", "scope", "condition", "reason", "booking_access", "starts_at", "ends_at"}


@pytest.fixture()
def window(now):
    starts_at = (now + timedelta(days=1)).replace(minute=0, second=0, microsecond=0)
    return starts_at, starts_at + timedelta(days=7)


@pytest.fixture()
def member():
    client = APIClient()
    client.force_authenticate(user=grant_labs_role(UserFactory(username="down-member"), "member"))
    return client


@pytest.fixture()
def placed(bench, other_bench):
    """``bench`` on a station in a room; ``other_bench`` on another station of the same room."""
    room = Room.objects.create(sku="DOWN-ROOM", name="Downtime room")
    stations = [Station.objects.create(sku=f"DOWN-ST-{n}", name=f"Station {n}", room=room) for n in (1, 2)]
    for item, station in zip((bench, other_bench), stations, strict=True):
        Bench.objects.filter(pk=item.pk).update(setup_location=station)
    return room, stations


def _down(resource, starts_at, ends_at=None, **fields):
    fields = {"condition": "in_maintenance", "reason": "calibration", **fields}
    row = ResourceDowntime.for_new_resource(resource, starts_at=starts_at, ends_at=ends_at, **fields)
    row.save()
    return row


def _get(client, window, *benches, **params):
    return client.get(
        URL,
        {
            "bench_id": ",".join(str(bench.pk) for bench in benches),
            "starts_at": window[0].isoformat(),
            "ends_at": window[1].isoformat(),
            **params,
        },
    )


def _items(response):
    assert response.status_code == 200, response.content
    return response.json()["data"]["downtimes"]


@pytest.mark.django_db
class TestBenchDowntimes:
    def test_member_sees_the_window_without_notes_or_people(self, member, actor, bench, window):
        row = _down(bench, window[0], window[0] + timedelta(hours=2), notes="Secret supplier problem")
        ResourceDowntime.objects.filter(pk=row.pk).update(creator=actor, ended_by=actor)

        response = _get(member, window, bench)

        (item,) = _items(response)
        assert set(item) == FIELDS
        assert item["id"] == row.pk
        assert item["bench_ids"] == [bench.pk]
        assert item["scope"] == {"value": "bench", "label": "Bench"}
        assert item["condition"]["value"] == "in_maintenance"
        assert item["reason"] == {"value": "calibration", "label": "Calibration"}
        assert item["booking_access"]["value"] == "closed"
        assert b"Secret supplier" not in response.content
        assert actor.username.encode() not in response.content
        assert response.json()["data"]["is_truncated"] is False

    def test_member_still_may_not_read_the_downtime_register(self, member, bench, window):
        row = _down(bench, window[0], window[1])

        assert member.get("/api/labs/downtimes").status_code == 403
        assert member.get(f"/api/labs/downtimes/{row.pk}").status_code == 403

    def test_station_and_room_windows_name_the_benches_they_cover(self, member, bench, other_bench, placed, window):
        room, stations = placed
        _down(stations[0], window[0], window[0] + timedelta(hours=1))
        _down(room, window[0] + timedelta(hours=2), window[0] + timedelta(hours=3))

        items = _items(_get(member, window, bench, other_bench))

        assert [(item["scope"]["value"], item["bench_ids"]) for item in items] == [
            ("station", [bench.pk]),
            ("room", sorted([bench.pk, other_bench.pk])),
        ]

    def test_other_benches_and_their_places_are_left_out(self, member, bench, other_bench, placed, window):
        _room, stations = placed
        _down(other_bench, window[0], window[1])
        _down(stations[1], window[0], window[1])

        assert _items(_get(member, window, bench)) == []

    def test_same_id_of_another_kind_of_resource_is_not_mixed_up(self, member, bench, window):
        # A room with the bench's id, where the bench is not: only the resource type tells them apart.
        room = Room.objects.create(pk=bench.pk, sku="SAME-ID", name="Same id")
        _down(room, window[0], window[1])

        assert _items(_get(member, window, bench)) == []

    def test_window_bounds_are_half_open(self, member, bench, window):
        starts_at, ends_at = window
        _down(bench, starts_at - timedelta(hours=2), starts_at)
        inside = _down(bench, starts_at, starts_at + timedelta(hours=1))
        _down(bench, ends_at, ends_at + timedelta(hours=1))

        assert [item["id"] for item in _items(_get(member, window, bench))] == [inside.pk]

    def test_open_ended_window_has_no_end(self, member, bench, window):
        _down(bench, window[0] - timedelta(days=30))

        (item,) = _items(_get(member, window, bench))
        assert item["ends_at"] is None

    def test_cancelled_is_left_out_and_ended_is_kept(self, member, bench, now):
        past = (now - timedelta(days=5), now)
        cancelled = _down(bench, now - timedelta(days=4), now - timedelta(days=3))
        ResourceDowntime.objects.filter(pk=cancelled.pk).update(cancelled_at=now)
        ended = _down(bench, now - timedelta(days=2), now - timedelta(days=1))

        assert [item["id"] for item in _items(_get(member, past, bench))] == [ended.pk]

    def test_operator_only_window_says_who_may_book(self, member, bench, window):
        _down(bench, window[0], window[1], booking_access=DowntimeBookingAccess.LAB_OPERATORS)

        (item,) = _items(_get(member, window, bench))
        assert item["booking_access"] == {"value": "lab_operators", "label": "Lab operators only"}

    def test_deleted_and_unknown_benches_add_nothing(self, member, bench, window, now):
        _down(bench, window[0], window[1])
        Bench.objects.filter(pk=bench.pk).update(deleted_at=now)

        assert _items(_get(member, window, bench, bench_id=f"{bench.pk},99999999")) == []

    def test_truncation_is_reported(self, bench, window):
        for hour in range(3):
            _down(bench, window[0] + timedelta(hours=hour), window[0] + timedelta(hours=hour + 1))

        query = {"bench_ids": [bench.pk], "starts_at": window[0], "ends_at": window[1]}
        assert list_bench_downtimes(**query, limit=3).is_truncated is False
        result = list_bench_downtimes(**query, limit=2)
        assert result.is_truncated is True
        assert [row.starts_at for row in result.downtimes] == [window[0], window[0] + timedelta(hours=1)]

    def test_query_count_does_not_grow(self, member, bench, other_bench, placed, window):
        room, stations = placed
        _down(bench, window[0], window[0] + timedelta(hours=1))
        _get(member, window, bench)  # warm the role and content-type caches
        with CaptureQueriesContext(connection) as few:
            _get(member, window, bench)
        for hour, resource in enumerate((other_bench, *stations, room), start=2):
            _down(resource, window[0] + timedelta(hours=hour), window[0] + timedelta(hours=hour + 1))
        with CaptureQueriesContext(connection) as many:
            assert len(_items(_get(member, window, bench, other_bench))) == 5

        assert len(many) == len(few)

    @pytest.mark.parametrize(
        ("params", "field"),
        [
            ({"starts_at": "2026-01-02T00:00:00Z", "ends_at": "2026-01-01T00:00:00Z"}, "ends_at"),
            ({"starts_at": "2026-01-01T00:00:00Z", "ends_at": "2026-01-01T00:00:00Z"}, "ends_at"),
            ({"starts_at": "2026-01-01T00:00:00Z", "ends_at": "2026-03-05T00:00:00Z"}, "ends_at"),
            ({"starts_at": "2026-01-01T00:00:00", "ends_at": "2026-01-02T00:00:00Z"}, "starts_at"),
            ({"bench_id": ",".join(str(number) for number in range(1, 22))}, "bench_id"),
            ({"bench_id": "abc"}, "bench_id"),
            ({"bench_id": ""}, "bench_id"),
        ],
    )
    def test_bad_value_is_400(self, member, bench, window, params, field):
        response = _get(member, window, bench, **params)

        assert response.status_code == 400
        error = response.json()["error"]
        assert error["code"] == "validation_failed"
        assert error["details"][0]["field"].split(".")[0] == field

    @pytest.mark.parametrize("missing", ["bench_id", "starts_at", "ends_at"])
    def test_every_parameter_is_required(self, member, bench, window, missing):
        params = {"bench_id": bench.pk, "starts_at": window[0].isoformat(), "ends_at": window[1].isoformat()}
        del params[missing]

        assert member.get(URL, params).status_code == 400

    def test_longest_window_is_accepted(self, member, bench, window):
        assert _items(_get(member, (window[0], window[0] + timedelta(days=62)), bench)) == []

    def test_unknown_parameter_is_400(self, member, bench, window):
        response = _get(member, window, bench, notes="1")

        assert response.status_code == 400
        assert response.json()["error"]["code"] == "invalid_query"

    def test_anonymous_and_users_without_a_labs_role_are_refused(self, bench, window):
        outsider = APIClient()
        outsider.force_authenticate(user=UserFactory(username="down-outsider"))

        assert _get(APIClient(), window, bench).status_code in (401, 403)
        assert _get(outsider, window, bench).status_code == 403

    def test_writes_are_refused(self, member):
        assert member.post(URL, {}, format="json").status_code == 405
