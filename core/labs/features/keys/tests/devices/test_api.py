"""Device webhook and operator endpoints."""

import json
import time
from pathlib import Path

import pytest
from django.core.management import call_command
from django.core.management.base import CommandError
from rest_framework.test import APIClient

from core.labs.models.keys import (
    KeyDeviceMode,
    KeyDeviceObservation,
    KeyLoan,
    KeyLockerDevice,
    KeyPersonBinding,
    KeySlotBinding,
    KeyTagBinding,
)

from .conftest import DEVICES, OBSERVATIONS, signed_post

pytestmark = pytest.mark.django_db


class TestWebhook:
    def test_signed_report_is_stored_and_processed_after_commit(
        self, device, key, at, event, django_capture_on_commit_callbacks
    ):
        from core.labs.models.keys import KeyBooking

        KeyBooking.objects.create(key=key, owner=device_owner(), starts_at=at(), ends_at=at(hours=1))
        with django_capture_on_commit_callbacks(execute=True):
            response = signed_post(APIClient(), device.pk, [event(occurred_at=at())])
        assert response.status_code == 200, response.content
        assert response.json()["data"] == {"stored": 1, "duplicates": 0, "conflicts": []}
        assert KeyDeviceObservation.objects.get().status == "applied"
        assert KeyLoan.objects.filter(key=key, closed_at__isnull=True).exists()

    def test_redelivery_counts_as_duplicate(self, device, event):
        report = event()
        signed_post(APIClient(), device.pk, [report])
        response = signed_post(APIClient(), device.pk, [report])
        assert response.json()["data"] == {"stored": 0, "duplicates": 1, "conflicts": []}

    @pytest.mark.parametrize(
        "tamper",
        [
            {"secret": "wrong"},
            {"timestamp": int(time.time()) - 600},
        ],
    )
    def test_bad_or_stale_signature_is_rejected(self, device, event, tamper):
        response = signed_post(APIClient(), device.pk, [event()], **tamper)
        assert response.status_code == 403
        assert response.json()["error"]["code"] == "key_device_rejected"
        assert not KeyDeviceObservation.objects.exists()

    def test_unknown_device_and_missing_secret_look_the_same(self, device, event, settings):
        assert signed_post(APIClient(), device.pk + 99, [event()]).json()["error"]["code"] == "key_device_rejected"
        settings.KEY_DEVICE_WEBHOOK_SECRETS = {}
        assert signed_post(APIClient(), device.pk, [event()]).json()["error"]["code"] == "key_device_rejected"

    def test_vendor_without_push_is_rejected(self, device, event):
        device.vendor = "cykeo"
        device.save()
        assert signed_post(APIClient(), device.pk, [event()]).status_code == 403

    def test_malformed_body_is_a_bad_request(self, device):
        response = signed_post(APIClient(), device.pk, [], body=b'{"events": [{"type": "key_removed"}]}')
        assert response.status_code == 400
        assert response.json()["error"]["code"] == "key_device_payload_invalid"

    def test_disabled_device_conflicts(self, device, event):
        device.mode = KeyDeviceMode.DISABLED
        device.save()
        assert signed_post(APIClient(), device.pk, [event()]).status_code == 409

    def test_signed_in_people_cannot_post_device_reports(self, device, event, client_for, operator):
        response = signed_post(client_for(operator), device.pk, [event()])
        assert response.status_code == 403
        assert not KeyDeviceObservation.objects.exists()


def device_owner():
    return KeyPersonBinding.objects.get(external_person="U-1").user


class TestOperatorViews:
    def test_operator_lists_devices_and_the_review_queue(self, device, event, client_for, operator):
        signed_post(APIClient(), device.pk, [event(slot="P99")])
        from core.labs.features.keys.application import process_device_observations

        process_device_observations(device_id=device.pk)
        client = client_for(operator)
        devices = client.get(DEVICES).json()["data"]
        assert devices[0]["external_id"] == "SIM-1"
        assert (devices[0]["review_count"], devices[0]["slot_binding_count"]) == (1, 2)
        queue = client.get(OBSERVATIONS, {"status": "needs_review"}).json()["data"]
        assert [item["outcome"] for item in queue] == ["unknown_slot"]
        resolved = client.post(
            f"{OBSERVATIONS}/{queue[0]['id']}/actions/resolve", {"note": "Tag relabelled"}, format="json"
        )
        assert resolved.status_code == 200, resolved.content
        assert resolved.json()["data"]["status"]["value"] == "resolved"

    def test_members_cannot_see_devices(self, device, client_for, member):
        client = client_for(member)
        assert client.get(DEVICES).status_code == 403
        assert client.get(OBSERVATIONS).status_code == 403

    def test_resolve_requires_a_note(self, device, client_for, operator):
        observation = KeyDeviceObservation.objects.create(
            device=device,
            external_event_id="x",
            kind="key_removed",
            occurred_at=device.created,
            received_at=device.created,
            payload_hash="0" * 64,
            status="needs_review",
        )
        response = client_for(operator).post(
            f"{OBSERVATIONS}/{observation.pk}/actions/resolve", {"note": " "}, format="json"
        )
        assert response.status_code in (400, 422)


class TestCommands:
    def test_configure_maps_slots_tags_and_people(self, locker, key, second_key, member, tmp_path: Path):
        path = tmp_path / "map.json"
        path.write_text(
            json.dumps(
                {
                    "locker": locker.name,
                    "vendor": "simulator",
                    "external_id": "CAB-7",
                    "slots": {"P01": 1, "P02": 2},
                    "tags": {"E-1": "k-1"},
                    "persons": {"U-9": member.username},
                }
            )
        )
        call_command("configure_key_locker_device", str(path))
        device = KeyLockerDevice.objects.get(external_id="CAB-7")
        assert device.mode == KeyDeviceMode.OBSERVE
        assert dict(KeySlotBinding.objects.values_list("external_slot", "slot__number")) == {"P01": 1, "P02": 2}
        assert KeyTagBinding.objects.get(tag="E-1").key == key
        assert KeyPersonBinding.objects.get(external_person="U-9").user == member

        path.write_text(
            json.dumps({"locker": locker.name, "vendor": "simulator", "external_id": "CAB-7", "slots": {"P05": 2}})
        )
        call_command("configure_key_locker_device", str(path))
        assert dict(KeySlotBinding.objects.values_list("external_slot", "slot__number")) == {"P05": 2}

    def test_configure_rejects_unknown_references_atomically(self, locker, key, tmp_path: Path):
        path = tmp_path / "map.json"
        path.write_text(
            json.dumps({"locker": locker.name, "vendor": "simulator", "external_id": "CAB-7", "tags": {"E": "NOPE"}})
        )
        with pytest.raises(CommandError, match="Unknown key codes: NOPE"):
            call_command("configure_key_locker_device", str(path))
        assert not KeyLockerDevice.objects.exists()

    def test_simulate_posts_a_signed_event(self, device, capsys):
        call_command("simulate_key_locker_event", device=device.pk, type="door_opened", slot="P01")
        assert capsys.readouterr().out.startswith("200 ")
        assert KeyDeviceObservation.objects.get().kind == "door_opened"
