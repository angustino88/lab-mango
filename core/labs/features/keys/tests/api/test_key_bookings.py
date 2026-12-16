import pytest

from core.labs.features.keys.tests.conftest import BOOKINGS, LOCKERS, book, new_key, post
from core.labs.models.keys import KeyBooking


def _reason(response):
    return response.json()["error"]["details"]


@pytest.mark.django_db
class TestBooking:
    def test_member_books_and_sees_own_booking(self, client_for, member, key, at):
        client = client_for(member)
        response = book(client, key, at(hours=1), at(hours=2))
        assert response.status_code == 201, response.content
        data = response.json()["data"]
        assert data["is_mine"] and data["owner_name"] == "Mia Member" and data["key_code"] == "K-1"
        assert response["Location"].endswith(f"{BOOKINGS}/{data['id']}")
        listed = client.get(BOOKINGS).json()["data"]
        assert [b["id"] for b in listed] == [data["id"]]

    def test_overlap_is_a_conflict_and_back_to_back_is_allowed(self, client_for, member, other_member, key, at):
        assert book(client_for(member), key, at(hours=1), at(hours=2)).status_code == 201
        overlap = book(client_for(other_member), key, at(minutes=90), at(hours=3))
        assert overlap.status_code == 409 and overlap.json()["error"]["code"] == "key_booking_overlap"
        assert book(client_for(other_member), key, at(hours=2), at(hours=3)).status_code == 201

    @pytest.mark.parametrize(
        ("start", "end", "reason"),
        [
            ({"hours": -2}, {"hours": 1}, "starts_in_past"),
            ({"hours": 1}, {"hours": 1, "minutes": 5}, "too_short"),
            ({"hours": 1}, {"days": 4}, "too_long"),
            ({"days": 40}, {"days": 40, "hours": 1}, "beyond_horizon"),
        ],
    )
    def test_policy_rejections(self, client_for, member, key, at, start, end, reason):
        response = book(client_for(member), key, at(**start), at(**end))
        assert response.status_code == 422, response.content
        assert response.json()["error"]["code"] == "key_booking_rejected"
        assert reason in str(_reason(response))

    def test_active_booking_cap(self, client_for, member, key, second_key, at, settings):
        settings.KEY_BOOKING_MAX_ACTIVE = 1
        client = client_for(member)
        assert book(client, key, at(hours=1), at(hours=2)).status_code == 201
        capped = book(client, second_key, at(hours=3), at(hours=4))
        assert capped.status_code == 422 and "too_many_active" in str(_reason(capped))

    def test_disabled_key_cannot_be_booked(self, client_for, member, key, at):
        key.is_enabled = False
        key.save()
        response = book(client_for(member), key, at(hours=1), at(hours=2))
        assert response.status_code == 422 and "key_disabled" in str(_reason(response))

    def test_end_before_start_is_validation_error(self, client_for, member, key, at):
        assert book(client_for(member), key, at(hours=2), at(hours=1)).status_code == 422

    def test_policy_endpoint(self, client_for, member, operator):
        member_policy = client_for(member).get(f"{BOOKINGS}/policy").json()["data"]
        assert member_policy["can_manage"] is False and member_policy["max_active_bookings"] == 5
        assert client_for(operator).get(f"{BOOKINGS}/policy").json()["data"]["can_manage"] is True


@pytest.mark.django_db
class TestCancel:
    def test_owner_cancels_and_repeat_is_harmless(self, client_for, member, key, at):
        client = client_for(member)
        booking_id = book(client, key, at(hours=1), at(hours=2)).json()["data"]["id"]
        url = f"{BOOKINGS}/{booking_id}/actions/cancel"
        first = post(client, url)
        assert first.status_code == 200 and first.json()["data"]["cancelled_at"]
        assert post(client, url).status_code == 200
        # The slot is free again.
        assert book(client, key, at(hours=1), at(hours=2)).status_code == 201

    def test_other_member_gets_404(self, client_for, member, other_member, key, at):
        booking_id = book(client_for(member), key, at(hours=1), at(hours=2)).json()["data"]["id"]
        assert post(client_for(other_member), f"{BOOKINGS}/{booking_id}/actions/cancel").status_code == 404
        assert client_for(other_member).get(f"{BOOKINGS}/{booking_id}").status_code == 404
        assert KeyBooking.objects.get(pk=booking_id).cancelled_at is None

    def test_operator_cancels_anyones(self, client_for, member, operator, key, at):
        booking_id = book(client_for(member), key, at(hours=1), at(hours=2)).json()["data"]["id"]
        assert post(client_for(operator), f"{BOOKINGS}/{booking_id}/actions/cancel").status_code == 200


@pytest.mark.django_db
class TestIdempotency:
    def test_replay_returns_first_response(self, client_for, member, key, at):
        client, idem = client_for(member), new_key()
        first = book(client, key, at(hours=1), at(hours=2), idem=idem)
        second = book(client, key, at(hours=1), at(hours=2), idem=idem)
        assert first.status_code == second.status_code == 201
        assert second["Idempotency-Replayed"] == "true"
        assert second.json()["data"]["id"] == first.json()["data"]["id"]
        assert KeyBooking.objects.count() == 1

    def test_reuse_with_other_body_is_rejected(self, client_for, member, key, at):
        client, idem = client_for(member), new_key()
        assert book(client, key, at(hours=1), at(hours=2), idem=idem).status_code == 201
        reused = book(client, key, at(hours=3), at(hours=4), idem=idem)
        assert reused.status_code == 422 and reused.json()["error"]["code"] == "idempotency_key_reuse"

    def test_failed_write_leaves_key_reusable(self, client_for, member, other_member, key, at):
        assert book(client_for(other_member), key, at(hours=1), at(hours=2)).status_code == 201
        client, idem = client_for(member), new_key()
        assert book(client, key, at(hours=1), at(hours=2), idem=idem).status_code == 409
        assert book(client, key, at(hours=1), at(hours=2), idem=idem).status_code == 409

    def test_invalid_key_is_400(self, client_for, member, key, at):
        response = book(client_for(member), key, at(hours=1), at(hours=2), idem="not-a-uuid")
        assert response.status_code == 400 and response.json()["error"]["code"] == "invalid_idempotency_key"


@pytest.mark.django_db
class TestBoard:
    def test_board_masks_other_peoples_names(self, client_for, member, other_member, operator, key, at):
        book(client_for(member), key, at(hours=1), at(hours=2))
        url = f"{LOCKERS}/{key.slot.locker_id}"

        def first_booking(user):
            slots = client_for(user).get(url).json()["data"]["slots"]
            return slots[0]["key"]["bookings"][0]

        assert first_booking(member)["owner_name"] == "Mia Member"
        assert first_booking(other_member)["owner_name"] == "" and not first_booking(other_member)["is_mine"]
        assert first_booking(operator)["owner_name"] == "Mia Member"

    def test_board_window_and_empty_slots(self, client_for, member, key, at):
        book(client_for(member), key, at(days=20), at(days=20, hours=1))
        data = client_for(member).get(f"{LOCKERS}/{key.slot.locker_id}", {"days": 7}).json()["data"]
        assert data["slots"][0]["key"]["bookings"] == []
        assert data["slots"][1]["key"] is None
        assert client_for(member).get(f"{LOCKERS}/{key.slot.locker_id}", {"days": 99}).status_code == 400

    def test_board_query_count_does_not_grow(self, client_for, member, locker, at, django_assert_max_num_queries):
        from core.labs.models.keys import KeyBooking, LabKey

        for slot in locker.slots.all():
            k = LabKey.objects.create(slot=slot, code=f"Q{slot.number}", name="q")
            KeyBooking.objects.create(key=k, owner=member, starts_at=at(hours=1), ends_at=at(hours=2))
        client = client_for(member)
        client.get(f"{LOCKERS}/{locker.pk}")  # warm the permission cache path
        with django_assert_max_num_queries(10):
            assert client.get(f"{LOCKERS}/{locker.pk}").status_code == 200

    def test_missing_locker_is_404(self, client_for, member):
        assert client_for(member).get(f"{LOCKERS}/999999").status_code == 404
