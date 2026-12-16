import pytest

from core.labs.features.keys.tests.conftest import KEYS, LOCKERS, new_key, post
from core.labs.models.keys import KeyEvent, KeyLocker, KeySlot


@pytest.mark.django_db
class TestInventory:
    def test_operator_creates_locker_with_slots(self, client_for, operator):
        response = post(client_for(operator), LOCKERS, {"name": " East ", "location": "Wall", "slot_count": 12})
        assert response.status_code == 201, response.content
        body = response.json()["data"]
        assert body["name"] == "East" and body["slot_count"] == 12 and body["key_count"] == 0
        assert response["Location"].endswith(f"{LOCKERS}/{body['id']}")
        assert KeySlot.objects.filter(locker_id=body["id"]).count() == 12
        assert KeyEvent.objects.get().action == "locker_created"

    def test_duplicate_locker_name_conflicts(self, client_for, operator, locker):
        response = post(client_for(operator), LOCKERS, {"name": locker.name, "slot_count": 1})
        assert response.status_code == 409
        assert response.json()["error"]["code"] == "key_inventory_conflict"
        assert KeyLocker.objects.count() == 1

    def test_slot_count_is_bounded(self, client_for, operator):
        assert post(client_for(operator), LOCKERS, {"name": "Big", "slot_count": 501}).status_code == 422

    def test_assign_key_normalizes_code_and_rejects_taken_slot_or_code(self, client_for, operator, locker):
        client = client_for(operator)
        slot = locker.slots.get(number=1)
        created = post(client, KEYS, {"slot_id": slot.pk, "code": " k-9 ", "name": "Rack 9"})
        assert created.status_code == 201 and created.json()["data"]["code"] == "K-9"
        taken_slot = post(client, KEYS, {"slot_id": slot.pk, "code": "OTHER", "name": "x"})
        assert taken_slot.status_code == 409
        other = locker.slots.get(number=2)
        taken_code = post(client, KEYS, {"slot_id": other.pk, "code": "k-9", "name": "x"})
        assert taken_code.status_code == 409

    def test_assign_to_missing_slot_is_404(self, client_for, operator):
        assert post(client_for(operator), KEYS, {"slot_id": 999999, "code": "A", "name": "A"}).status_code == 404

    def test_rename_key(self, client_for, operator, key):
        response = client_for(operator).patch(f"{KEYS}/{key.pk}", {"name": "Rack One"}, format="json")
        assert response.status_code == 200 and response.json()["data"]["name"] == "Rack One"

    def test_idempotent_locker_create_replays(self, client_for, operator):
        client, idem = client_for(operator), new_key()
        first = post(client, LOCKERS, {"name": "Replay", "slot_count": 3}, idem=idem)
        second = post(client, LOCKERS, {"name": "Replay", "slot_count": 3}, idem=idem)
        assert first.status_code == second.status_code == 201
        assert second["Idempotency-Replayed"] == "true"
        assert second.json()["data"] == first.json()["data"]
        assert KeyLocker.objects.filter(name="Replay").count() == 1
