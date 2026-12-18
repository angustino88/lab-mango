import pytest

from core.labs.features.keys.tests.conftest import BOOKINGS, EVENTS, KEYS, LOANS, LOCKERS, book, post
from tests.factories import UserFactory, grant_labs_role


@pytest.mark.django_db
class TestAccess:
    def test_anonymous_is_rejected(self, locker):
        from rest_framework.test import APIClient

        assert APIClient().get(LOCKERS).status_code in (401, 403)

    @pytest.mark.parametrize("url", [LOCKERS, BOOKINGS, f"{BOOKINGS}/policy"])
    def test_user_without_labs_role_is_denied(self, client_for, outsider, locker, url):
        assert client_for(outsider).get(url).status_code == 403

    @pytest.mark.parametrize("url", [LOCKERS, BOOKINGS, f"{BOOKINGS}/policy", KEYS, LOANS, EVENTS])
    def test_lab_member_has_no_key_access(self, client_for, plain_member, key, url):
        assert client_for(plain_member).get(url).status_code == 403

    def test_lab_member_cannot_book_a_key(self, client_for, plain_member, key, at):
        assert book(client_for(plain_member), key, at(hours=1), at(hours=2)).status_code == 403

    @pytest.mark.parametrize("role", ["coord", "admin"])
    def test_coordinator_and_admin_can_use_keys(self, client_for, key, at, role):
        user = grant_labs_role(UserFactory.create(username=f"key-{role}"), role)
        client = client_for(user)
        assert client.get(LOCKERS).status_code == 200
        assert book(client, key, at(hours=1), at(hours=2)).status_code == 201

    def test_non_operator_key_user_reads_inventory_but_cannot_manage_it(self, client_for, member, key):
        client = client_for(member)
        assert client.get(LOCKERS).status_code == 200
        assert client.get(f"{LOCKERS}/{key.slot.locker_id}").status_code == 200
        assert post(client, LOCKERS, {"name": "X", "slot_count": 2}).status_code == 403
        assert post(client, KEYS, {"slot_id": key.slot_id, "code": "Z", "name": "Z"}).status_code == 403
        assert client.patch(f"{KEYS}/{key.pk}", {"is_enabled": False}, format="json").status_code == 403
        assert (
            post(client, LOANS, {"key_id": key.pk, "due_at": "2030-01-01T00:00:00Z", "holder_name": "x"}).status_code
            == 403
        )
        assert client.get(EVENTS).status_code == 403
        assert client.get(LOANS).status_code == 403

    def test_non_operator_key_user_cannot_list_everyones_bookings(self, client_for, member, other_member, key, at):
        assert book(client_for(other_member), key, at(hours=1), at(hours=2)).status_code == 201
        data = client_for(member).get(BOOKINGS, {"scope": "all"}).json()["data"]
        assert data == []
