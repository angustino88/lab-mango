import pytest

from core.labs.features.keys.tests.conftest import BOOKINGS, EVENTS, KEYS, LOANS, LOCKERS, book, post
from core.labs.models.keys import KeyBooking, KeyEvent, KeyLoan


def _check_out_booking(client, key, booking_id):
    return post(client, LOANS, {"key_id": key.pk, "booking_id": booking_id})


@pytest.mark.django_db
class TestCollection:
    def test_collect_reservation_and_return(self, client_for, member, other_member, operator, key, at):
        booking_id = book(client_for(member), key, at(minutes=5), at(hours=2)).json()["data"]["id"]
        ops = client_for(operator)
        loan = _check_out_booking(ops, key, booking_id)
        assert loan.status_code == 201, loan.content
        data = loan.json()["data"]
        assert data["holder_name"] == "Mia Member" and data["booking_id"] == booking_id
        assert _check_out_booking(ops, key, booking_id).status_code == 409

        board = f"{LOCKERS}/{key.slot.locker_id}"
        own = client_for(member).get(board).json()["data"]["slots"][0]["key"]["loan"]
        assert own["is_mine"] and own["holder_name"] == "Mia Member"
        assert client_for(other_member).get(board).json()["data"]["slots"][0]["key"]["loan"]["holder_name"] == ""
        assert post(client_for(member), f"{BOOKINGS}/{booking_id}/actions/cancel").status_code == 409

        returned = post(ops, f"{LOANS}/{data['id']}/actions/return")
        assert returned.status_code == 200 and returned.json()["data"]["close_reason"]["value"] == "returned"
        stale = post(ops, f"{LOANS}/{data['id']}/actions/return")
        assert stale.status_code == 409 and stale.json()["error"]["code"] == "key_custody_conflict"

    def test_reservation_too_far_ahead_cannot_be_collected(self, client_for, member, operator, key, at):
        booking_id = book(client_for(member), key, at(hours=3), at(hours=4)).json()["data"]["id"]
        assert _check_out_booking(client_for(operator), key, booking_id).status_code == 409

    def test_reservation_of_another_key_is_rejected(self, client_for, member, operator, key, second_key, at):
        booking_id = book(client_for(member), second_key, at(minutes=5), at(hours=1)).json()["data"]["id"]
        assert _check_out_booking(client_for(operator), key, booking_id).status_code == 409


@pytest.mark.django_db
class TestWalkIn:
    def test_walk_in_with_name_then_booking_after_due(self, client_for, member, operator, key, at):
        ops = client_for(operator)
        loan = post(ops, LOANS, {"key_id": key.pk, "due_at": at(hours=2), "holder_name": "Visitor Vic"})
        assert loan.status_code == 201, loan.content
        assert loan.json()["data"]["holder_id"] is None
        blocked = book(client_for(member), key, at(hours=1), at(hours=3))
        assert blocked.status_code == 422 and "key_checked_out" in str(blocked.json()["error"]["details"])
        assert book(client_for(member), key, at(hours=2), at(hours=3)).status_code == 201

    def test_walk_in_for_user_account(self, client_for, member, operator, key, at):
        response = post(client_for(operator), LOANS, {"key_id": key.pk, "due_at": at(hours=1), "holder_id": member.pk})
        assert response.status_code == 201 and response.json()["data"]["holder_name"] == "Mia Member"

    @pytest.mark.parametrize(
        ("body", "status"),
        [
            ({"holder_name": "x"}, 422),
            ({"due_at": "2030-01-01T00:00:00Z"}, 422),
            ({"booking_id": 1, "holder_name": "x", "due_at": "2030-01-01T00:00:00Z"}, 422),
        ],
    )
    def test_body_shape(self, client_for, operator, key, body, status):
        assert post(client_for(operator), LOANS, {"key_id": key.pk, **body}).status_code == status

    def test_walk_in_limits(self, client_for, member, operator, key, at):
        ops = client_for(operator)
        too_long = post(ops, LOANS, {"key_id": key.pk, "due_at": at(days=3), "holder_name": "x"})
        assert too_long.status_code == 422 and "too_long" in str(too_long.json()["error"]["details"])
        book(client_for(member), key, at(hours=1), at(hours=2))
        overlap = post(ops, LOANS, {"key_id": key.pk, "due_at": at(hours=1, minutes=30), "holder_name": "x"})
        assert overlap.status_code == 422 and "overlaps_booking" in str(overlap.json()["error"]["details"])
        assert post(ops, LOANS, {"key_id": key.pk, "due_at": at(hours=1), "holder_name": "x"}).status_code == 201

    def test_overdue_loan_holds_key_for_an_hour(self, client_for, member, operator, key, at):
        KeyLoan.objects.create(key=key, holder_name="Late Larry", checked_out_at=at(hours=-5), due_at=at(hours=-1))
        assert book(client_for(member), key, at(minutes=30), at(hours=2)).status_code == 422
        assert book(client_for(member), key, at(hours=1), at(hours=2)).status_code == 201
        overdue = client_for(operator).get(LOANS).json()["data"][0]
        assert overdue["is_overdue"] is True


@pytest.mark.django_db
class TestDisableAndLost:
    def test_disable_with_upcoming_bookings_needs_confirmation(self, client_for, member, operator, key, at):
        booking_id = book(client_for(member), key, at(hours=1), at(hours=2)).json()["data"]["id"]
        ops = client_for(operator)
        blocked = ops.patch(f"{KEYS}/{key.pk}", {"is_enabled": False}, format="json")
        assert blocked.status_code == 409 and blocked.json()["error"]["code"] == "key_has_upcoming_bookings"
        done = ops.patch(f"{KEYS}/{key.pk}", {"is_enabled": False, "cancel_bookings": True}, format="json")
        assert done.status_code == 200 and done.json()["data"]["is_enabled"] is False
        assert KeyBooking.objects.get(pk=booking_id).cancelled_at is not None

    def test_disable_while_checked_out(self, client_for, operator, key, at):
        ops = client_for(operator)
        post(ops, LOANS, {"key_id": key.pk, "due_at": at(hours=1), "holder_name": "x"})
        assert ops.patch(f"{KEYS}/{key.pk}", {"is_enabled": False}, format="json").status_code == 200

    def test_mark_lost_disables_key_and_cancels_reservations(self, client_for, member, operator, key, at):
        ops = client_for(operator)
        loan_id = post(ops, LOANS, {"key_id": key.pk, "due_at": at(minutes=30), "holder_name": "x"}).json()["data"][
            "id"
        ]
        booking_id = book(client_for(member), key, at(hours=2), at(hours=3)).json()["data"]["id"]
        lost = post(ops, f"{LOANS}/{loan_id}/actions/mark-lost")
        assert lost.status_code == 200 and lost.json()["data"]["close_reason"]["value"] == "lost"
        key.refresh_from_db()
        assert key.is_enabled is False
        assert KeyBooking.objects.get(pk=booking_id).cancelled_at is not None
        assert KeyEvent.objects.filter(action="lost").exists()


@pytest.mark.django_db
class TestAudit:
    def test_events_survive_user_deletion(self, client_for, member, operator, key, at):
        book(client_for(member), key, at(hours=1), at(hours=2))
        events = client_for(operator).get(EVENTS).json()["data"]
        assert events[0]["action"]["value"] == "booked" and events[0]["actor_name"] == "Mia Member"
        member.delete()
        event = KeyEvent.objects.get(action="booked")
        assert event.actor_id is None and event.actor_name == "Mia Member"
        assert KeyBooking.objects.get().owner_id is None
