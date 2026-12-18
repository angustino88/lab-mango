"""Recurring bench bookings (P2.1): rule expansion, check, create, idempotency, cancel and object scope."""

import uuid
from datetime import date, time, timedelta
from zoneinfo import ZoneInfo

import pytest
from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import IntegrityError, connection, transaction
from django.test.utils import CaptureQueriesContext
from django.utils import timezone
from rest_framework.test import APIClient

from core.labs.features.bench_bookings.application import BenchBookingSeriesRule, expand_series
from core.labs.models import BenchBooking, BenchBookingSeries, BookingStatus
from core.users.tests.factories import UserFactory
from tests.factories import grant_labs_role

URL = "/api/labs/bench-booking-series"
ZONE = ZoneInfo(settings.TIME_ZONE)


def _monday_in(weeks: int) -> date:
    today = timezone.localdate()
    return today + timedelta(days=7 * weeks - today.weekday())


def _rule(bench_id=1, **overrides) -> BenchBookingSeriesRule:
    values = {
        "bench_id": bench_id,
        "project_id": 1,
        "reason": "Course",
        "weekdays": (2,),
        "starts_on": _monday_in(1),
        "start_time": time(9),
        "end_time": time(12),
        "count": 4,
    }
    values.update(overrides)
    return BenchBookingSeriesRule(**values)


def _body(bench, project, **overrides):
    body = {
        "bench_id": bench.pk,
        "project_id": project.pk,
        "reason": "Weekly course",
        "weekdays": [2],
        "start_date": _monday_in(1).isoformat(),
        "start_time": "09:00",
        "end_time": "12:00",
        "count": 4,
    }
    body.update(overrides)
    return body


def _occupy(bench, actor, day: date, *, code="OTHER-0001"):
    booking = BenchBooking(
        bench=bench,
        starts_at=timezone.make_aware(timezone.datetime.combine(day, time(10)), ZONE),
        ends_at=timezone.make_aware(timezone.datetime.combine(day, time(11)), ZONE),
        booking_code=code,
    )
    booking.save(actor=actor)
    return booking


class TestExpand:
    def test_weekly_on_two_days_every_other_week(self):
        monday = _monday_in(1)
        periods = expand_series(
            _rule(weekdays=(2, 4), interval_weeks=2, count=None, ends_on=monday + timedelta(days=27))
        )
        assert [p.starts_at.date() for p in periods] == [
            monday + timedelta(days=1),
            monday + timedelta(days=3),
            monday + timedelta(days=15),
            monday + timedelta(days=17),
        ]
        assert all(p.starts_at.tzinfo == ZONE and p.starts_at.hour == 9 and p.ends_at.hour == 12 for p in periods)

    def test_count_stops_the_series(self):
        assert len(expand_series(_rule(weekdays=(1, 2, 3, 4, 5), count=7))) == 7

    @pytest.mark.parametrize(
        "overrides, field",
        [
            ({"end_time": time(9)}, "end_time"),
            ({"weekdays": ()}, "weekdays"),
            ({"weekdays": (8,)}, "weekdays"),
            ({"interval_weeks": 5}, "interval_weeks"),
            ({"count": None, "ends_on": None}, "end_date"),
            ({"count": 101}, "count"),
            ({"count": None, "ends_on": _monday_in(1) + timedelta(days=200)}, "end_date"),
            ({"count": 30, "interval_weeks": 4}, "count"),  # 30 four-weekly dates do not fit in 183 days
        ],
    )
    def test_invalid_rules(self, overrides, field):
        with pytest.raises(ValidationError) as error:
            expand_series(_rule(**overrides))
        assert field in error.value.message_dict


@pytest.mark.django_db
class TestCheckAndCreate:
    def test_check_reports_each_date(self, api_client, bench, project, actor):
        _occupy(bench, actor, _monday_in(2) + timedelta(days=1))

        response = api_client.post(f"{URL}/actions/check", _body(bench, project), format="json")

        assert response.status_code == 200, response.content
        data = response.json()["data"]
        assert [r["is_bookable"] for r in data["results"]] == [True, False, True, True]
        assert data["results"][1]["problems"][0]["code"] == "bench_booking_conflict"
        assert data["can_book_all"] is False
        assert BenchBookingSeries.objects.count() == 0

    def test_a_busy_date_refuses_the_whole_series(self, api_client, bench, project, actor):
        busy = _monday_in(2) + timedelta(days=1)
        _occupy(bench, actor, busy)

        response = api_client.post(URL, _body(bench, project), format="json")

        assert response.status_code == 409, response.content
        error = response.json()["error"]
        assert error["code"] == "series_not_bookable"
        assert error["details"] == [
            {
                "field": f"occurrences.{busy.isoformat()}",
                "code": "bench_booking_conflict",
                "message": error["details"][0]["message"],
            }
        ]
        assert BenchBookingSeries.objects.count() == 0
        assert BenchBooking.objects.count() == 1

    def test_skip_unavailable_books_the_free_dates(self, api_client, bench, project, actor):
        _occupy(bench, actor, _monday_in(2) + timedelta(days=1))

        response = api_client.post(URL, _body(bench, project, skip_unavailable=True), format="json")

        assert response.status_code == 201, response.content
        data = response.json()["data"]
        assert response["Location"].endswith(f"{URL}/{data['id']}")
        assert len(data["occurrences"]) == 3
        assert len(data["skipped"]) == 1
        assert {o["series"] for o in data["occurrences"]} == {data["id"]}
        assert all(o["booking_code"] for o in data["occurrences"])
        series = BenchBookingSeries.objects.get()
        assert series.bookings.count() == 3
        assert series.creator == actor

    def test_nothing_free_is_refused_even_when_skipping(self, api_client, bench, project, actor):
        _occupy(bench, actor, _monday_in(1) + timedelta(days=1))

        response = api_client.post(URL, _body(bench, project, count=1, skip_unavailable=True), format="json")

        assert response.status_code == 409
        assert BenchBookingSeries.objects.count() == 0

    def test_long_occurrences_wait_for_approval_one_by_one(self, api_client, bench, project):
        response = api_client.post(URL, _body(bench, project, start_time="08:00", end_time="13:00"), format="json")

        assert response.status_code == 201, response.content
        assert {o["approval_status"]["value"] for o in response.json()["data"]["occurrences"]} == {"pending"}

    def test_bad_rule_is_400_or_422(self, api_client, bench, project):
        body = _body(bench, project)
        del body["count"]
        response = api_client.post(URL, body, format="json")
        assert response.status_code in (400, 422)
        assert response.json()["error"]["details"][0]["field"] == "end_date"

    def test_same_key_replays_and_another_body_is_refused(self, api_client, bench, project):
        headers = {"HTTP_IDEMPOTENCY_KEY": str(uuid.uuid4())}

        first = api_client.post(URL, _body(bench, project), format="json", **headers)
        replay = api_client.post(URL, _body(bench, project), format="json", **headers)
        other = api_client.post(URL, _body(bench, project, reason="Other"), format="json", **headers)

        assert first.status_code == replay.status_code == 201
        assert replay["Idempotency-Replayed"] == "true"
        assert replay.json()["data"]["id"] == first.json()["data"]["id"]
        assert other.status_code == 422
        assert other.json()["error"]["code"] == "idempotency_key_reuse"
        assert BenchBookingSeries.objects.count() == 1
        assert BenchBooking.objects.count() == 4


@pytest.mark.django_db
class TestReadAndCancel:
    @pytest.fixture()
    def series(self, api_client, bench, project):
        response = api_client.post(URL, _body(bench, project), format="json")
        assert response.status_code == 201, response.content
        return response.json()["data"]

    def test_detail_query_count_does_not_grow_with_occurrences(self, api_client, bench, project, series):
        api_client.get(f"{URL}/{series['id']}")  # warm caches (permissions, content types)
        with CaptureQueriesContext(connection) as small:
            api_client.get(f"{URL}/{series['id']}")
        bigger = api_client.post(
            URL, _body(bench, project, count=12, start_date=_monday_in(6).isoformat()), format="json"
        )
        with CaptureQueriesContext(connection) as large:
            response = api_client.get(f"{URL}/{bigger.json()['data']['id']}")

        assert len(response.json()["data"]["occurrences"]) == 12
        assert len(large) == len(small)

    def test_cancel_this_and_following(self, api_client, series):
        third = series["occurrences"][2]["id"]

        response = api_client.post(
            f"{URL}/{series['id']}/actions/cancel", {"from_booking_id": third, "reason": "Course ends"}, format="json"
        )
        repeat = api_client.post(f"{URL}/{series['id']}/actions/cancel", {"from_booking_id": third}, format="json")

        assert response.status_code == 200, response.content
        assert [b["id"] for b in response.json()["data"]["cancelled"]] == [o["id"] for o in series["occurrences"][2:]]
        assert repeat.json()["data"]["cancelled"] == []
        statuses = list(
            BenchBooking.objects.filter(series_id=series["id"]).order_by("starts_at").values_list("status", flat=True)
        )
        assert statuses == [BookingStatus.RESERVED] * 2 + [BookingStatus.CANCELLED] * 2

    def test_cancel_all(self, api_client, series):
        response = api_client.post(f"{URL}/{series['id']}/actions/cancel", {}, format="json")
        assert len(response.json()["data"]["cancelled"]) == 4

    def test_from_booking_must_belong_to_the_series(self, api_client, bench, actor, series):
        stray = _occupy(bench, actor, _monday_in(10))
        response = api_client.post(
            f"{URL}/{series['id']}/actions/cancel", {"from_booking_id": stray.pk}, format="json"
        )
        assert response.status_code in (400, 422)

    def test_other_users_get_404_and_coordinators_may_cancel(self, series):
        stranger = APIClient()
        stranger.force_authenticate(grant_labs_role(UserFactory(username="series-stranger"), "member"))
        coordinator = APIClient()
        coordinator.force_authenticate(grant_labs_role(UserFactory(username="series-coord"), "coord"))

        assert stranger.get(f"{URL}/{series['id']}").status_code == 404
        assert stranger.post(f"{URL}/{series['id']}/actions/cancel", {}, format="json").status_code == 404
        assert coordinator.get(f"{URL}/{series['id']}").status_code == 200
        assert (
            len(
                coordinator.post(f"{URL}/{series['id']}/actions/cancel", {}, format="json").json()["data"]["cancelled"]
            )
            == 4
        )

    def test_anonymous_is_refused(self, series):
        assert APIClient().get(f"{URL}/{series['id']}").status_code in (401, 403)


@pytest.mark.django_db
def test_database_refuses_a_series_longer_than_six_months(bench, actor):
    with pytest.raises(IntegrityError), transaction.atomic():
        BenchBookingSeries(
            bench=bench,
            weekdays=[1],
            starts_on=date(2027, 1, 4),
            ends_on=date(2027, 8, 1),
            start_time=time(9),
            end_time=time(10),
            time_zone=settings.TIME_ZONE,
        ).save(actor=actor)
