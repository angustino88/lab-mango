"""Booking calendar feed and e-mail invites (P2.2)."""

from datetime import timedelta

import pytest
from django.core import mail
from django.utils import timezone
from rest_framework.test import APIClient

from core.infrastructure.calendar.ics import IcsEvent, fold_line, render_calendar
from core.labs.features.bench_bookings.contracts import BookingNotificationSnapshot
from core.labs.features.bench_bookings.integrations.calendar import booking_invite, booking_uid
from core.labs.features.bench_bookings.integrations.notification_transport import deliver
from core.labs.models import BookingCalendarFeed, BookingStatus
from core.users.tests.factories import UserFactory
from tests.factories import grant_labs_role

FEED = "/api/labs/bench-bookings/calendar-feed"


def _feed_path(url: str) -> str:
    return url[url.index("/api/") :]


def _unfold(body: bytes) -> str:
    return body.decode().replace("\r\n ", "")


@pytest.mark.django_db
class TestFeed:
    def test_reset_returns_a_url_once_and_the_feed_lists_own_bookings(self, api_client, make_booking, bench, now):
        mine = make_booking(starts_at=now + timedelta(days=1), ends_at=now + timedelta(days=1, hours=2))
        make_booking(
            starts_at=now + timedelta(days=2), ends_at=now + timedelta(days=2, hours=1), status=BookingStatus.CANCELLED
        )
        reset = api_client.post(f"{FEED}/actions/reset").json()["data"]
        state = api_client.get(FEED).json()["data"]

        assert reset["is_enabled"] is True and reset["url"].endswith(".ics")
        assert state["is_enabled"] is True and state["url"] is None
        assert BookingCalendarFeed.objects.get().token_hash not in reset["url"]

        response = APIClient().get(_feed_path(reset["url"]))
        assert response.status_code == 200
        assert response["Content-Type"].startswith("text/calendar")
        body = _unfold(response.content)
        assert body.count("BEGIN:VEVENT") == 1
        assert f"UID:{booking_uid(mine.booking_code)}" in body
        assert mine.booking_code not in body
        assert "SUMMARY:Lab booking: Bench 01" in body

    def test_reset_response_with_the_secret_url_is_not_stored(self, api_client):
        # D-11: the reset body holds the feed's only credential; browsers and proxies must not keep it.
        response = api_client.post(f"{FEED}/actions/reset")

        assert response.status_code == 200
        assert response.json()["data"]["url"]
        assert response["Cache-Control"] == "no-store"

    def test_reset_invalidates_the_old_url_and_disable_turns_it_off(self, api_client):
        first = api_client.post(f"{FEED}/actions/reset").json()["data"]["url"]
        second = api_client.post(f"{FEED}/actions/reset").json()["data"]["url"]

        assert APIClient().get(_feed_path(first)).status_code == 404
        assert APIClient().get(_feed_path(second)).status_code == 200

        api_client.post(f"{FEED}/actions/disable")
        api_client.post(f"{FEED}/actions/disable")
        assert APIClient().get(_feed_path(second)).status_code == 404
        assert api_client.get(FEED).json()["data"]["is_enabled"] is False

    def test_feed_holds_only_the_owners_bookings_and_an_inactive_owner_has_none(self, bench, make_booking, now):
        other = grant_labs_role(UserFactory(username="feed-other"), "member")
        client = APIClient()
        client.force_authenticate(other)
        make_booking(starts_at=now + timedelta(days=1), ends_at=now + timedelta(days=1, hours=1))
        url = client.post(f"{FEED}/actions/reset").json()["data"]["url"]

        assert "BEGIN:VEVENT" not in APIClient().get(_feed_path(url)).content.decode()
        other.is_active = False
        other.save(update_fields=["is_active"])
        assert APIClient().get(_feed_path(url)).status_code == 404

    def test_unknown_token_is_404_and_anonymous_cannot_manage(self):
        assert APIClient().get("/api/calendar/bench-bookings/nope.ics").status_code == 404
        assert APIClient().post(f"{FEED}/actions/reset").status_code in (401, 403)


def _snapshot(**overrides):
    values = {
        "booking_code": "BB-CODE-1",
        "bench_id": 1,
        "starts_at": (timezone.now() + timedelta(days=1)).isoformat(),
        "ends_at": (timezone.now() + timedelta(days=1, hours=2)).isoformat(),
        "status": "reserved",
        "approval_status": "approved",
        "bench_name": "Bench, 01; East",
    }
    values.update(overrides)
    return BookingNotificationSnapshot(**values)


class TestInvites:
    def test_created_booking_invite(self):
        body = _unfold(booking_invite(kind="created", snapshot=_snapshot(), recipient="user@example.com"))
        assert "METHOD:REQUEST" in body
        assert "STATUS:CONFIRMED" in body
        assert f"UID:{booking_uid('BB-CODE-1')}" in body
        assert "LOCATION:Bench\\, 01\\; East" in body
        assert "BB-CODE-1" not in body

    def test_cancelled_booking_cancels_the_entry_and_reminders_carry_no_invite(self):
        cancelled = _unfold(booking_invite(kind="updated", snapshot=_snapshot(status="cancelled"), recipient="u@x.io"))
        assert "METHOD:CANCEL" in cancelled and "STATUS:CANCELLED" in cancelled
        pending = _unfold(
            booking_invite(kind="created", snapshot=_snapshot(approval_status="pending"), recipient="u@x.io")
        )
        assert "STATUS:TENTATIVE" in pending and "(awaiting approval)" in pending
        assert booking_invite(kind="start", snapshot=_snapshot(), recipient="u@x.io") is None

    @pytest.mark.django_db
    def test_email_delivery_attaches_the_invite(self, settings):
        import uuid

        settings.EMAIL_BACKEND = "django.core.mail.backends.locmem.EmailBackend"
        outcome = deliver(
            channel="email", recipient="user@example.com", event_id=uuid.uuid4(), kind="created", snapshot=_snapshot()
        )
        assert outcome.state == "sent"
        ((filename, content, mimetype),) = mail.outbox[0].attachments
        assert (filename, mimetype) == ("booking.ics", "text/calendar")
        assert b"BEGIN:VCALENDAR" in (content if isinstance(content, bytes) else content.encode())


def test_lines_are_folded_at_75_octets_without_splitting_characters():
    line = "SUMMARY:" + "Phòng thí nghiệm " * 10
    folded = fold_line(line)
    assert all(len(part.encode()) <= 75 for part in folded.split("\r\n"))
    assert folded.replace("\r\n ", "") == line
    body = render_calendar(
        [IcsEvent(uid="x@y", starts_at=timezone.now(), ends_at=timezone.now() + timedelta(hours=1), summary="A\nB")],
        product="Test",
    )
    assert b"SUMMARY:A\\nB" in body and body.endswith(b"END:VCALENDAR\r\n")
