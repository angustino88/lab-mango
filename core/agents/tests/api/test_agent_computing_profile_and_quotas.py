"""Tests for PATCH /agent/equipment/computing-profile, POST /agent/storage-quotas, and heartbeat version updates."""

import json
from decimal import Decimal

import pytest
from django.core.exceptions import ValidationError
from django.utils import timezone
from rest_framework.test import APIClient

from core.agents.application import transition_agent_state
from core.agents.models import AgentIdentity
from core.agents.tests.api.test_agent_request_signature import _clear_nonce_cache, enrolled  # noqa: F401
from core.agents.tests.signing import signed_headers
from core.labs.models import ComputingActivity, ComputingProfile, Equipment, StorageQuotaMeasurement
from tests.factories import create_computing_equipment

COMPUTING_PROFILE_PATH = "/agent/equipment/computing-profile"
STORAGE_QUOTA_PATH = "/agent/storage-quotas"
HEARTBEAT_PATH = "/agent/heartbeat"


def _patch_computing_profile(identity, key, payload, *, path=COMPUTING_PROFILE_PATH):
    body = json.dumps(payload).encode()
    headers = signed_headers(key, identity.agent_uid, body, method="PATCH", path=path)
    return APIClient().patch(COMPUTING_PROFILE_PATH, data=body, content_type="application/json", **headers)


def _post_quotas(identity, key, payload, *, path=STORAGE_QUOTA_PATH):
    body = json.dumps(payload).encode()
    headers = signed_headers(key, identity.agent_uid, body, method="POST", path=path)
    return APIClient().post(STORAGE_QUOTA_PATH, data=body, content_type="application/json", **headers)


def _post_heartbeat(identity, key, payload):
    body = json.dumps(payload).encode()
    headers = signed_headers(key, identity.agent_uid, body, method="POST", path=HEARTBEAT_PATH)
    return APIClient().post(HEARTBEAT_PATH, data=body, content_type="application/json", **headers)


def test_computing_profile_updates_agent_owned_fields_without_touching_hostname_or_activity(enrolled):  # noqa: F811
    identity, key, _ = enrolled
    profile = ComputingProfile.objects.get(equipment_id=identity.equipment_id)
    ComputingProfile.objects.filter(pk=profile.pk).update(hostname="lab-pc-01.corp.local")

    payload = {
        "ip_address": "10.20.30.40",
        "os_name": "Windows 11 Enterprise",
        "disk_usage": [
            {
                "name": "C:",
                "mountpoint": "C:\\",
                "capacity_gb": 500.0,
                "used_gb": 210.5,
                "free_gb": 289.5,
                "percent": 42.1,
            }
        ],
        "system_info": {
            "os_name": "Windows 11 Enterprise",
            "os_version": "10.0.22631",
            "architecture": "AMD64",
            "hostname": "LAB-PC-01",
            "ip_address": "10.20.30.40",
            "mac_address": "AA:BB:CC:DD:EE:FF",
            "processor_name": "Intel Core i9",
            "processor_cores": 16,
            "processor_logical": 24,
            "memory": {"capacity_gb": 64.0, "available_gb": 40.0, "used_gb": 24.0, "percent": 37.5},
            "gpus": [{"name": "NVIDIA RTX", "driver_version": "550.0", "video_processor": "RTX", "memory_mb": 8192}],
            "agent_version": "2.1.0",
        },
    }

    response = _patch_computing_profile(identity, key, payload)
    assert response.status_code == 200, response.json()
    data = response.json()["data"]
    assert data["ip_address"] == "10.20.30.40"
    assert data["os_name"] == "Windows 11 Enterprise"
    assert len(data["disk_usage"]) == 1
    assert data["system_info"]["processor_cores"] == 16

    profile.refresh_from_db()
    assert profile.hostname == "lab-pc-01.corp.local"
    assert profile.ip_address == "10.20.30.40"
    assert profile.os_name == "Windows 11 Enterprise"
    assert profile.disk_usage[0]["name"] == "C:"
    assert profile.system_info["memory"]["capacity_gb"] == 64.0
    assert not ComputingActivity.objects.filter(computing_id=identity.equipment_id).exists()

    # Idempotent repeat leaves modified timestamp unchanged
    modified_before = profile.modified
    repeat = _patch_computing_profile(identity, key, payload)
    assert repeat.status_code == 200
    profile.refresh_from_db()
    assert profile.modified == modified_before


def test_computing_profile_partial_patch_preserves_unspecified_fields(enrolled):  # noqa: F811
    identity, key, _ = enrolled
    assert (
        _patch_computing_profile(identity, key, {"os_name": "Ubuntu 24.04", "ip_address": "192.168.10.5"}).status_code
        == 200
    )
    assert _patch_computing_profile(identity, key, {"ip_address": "192.168.10.6"}).status_code == 200

    profile = ComputingProfile.objects.get(equipment_id=identity.equipment_id)
    assert profile.os_name == "Ubuntu 24.04"
    assert profile.ip_address == "192.168.10.6"


@pytest.mark.parametrize(
    "payload",
    [
        {"hostname": "hijacked.local"},
        {"rdp_file": "evil.rdp"},
        {"technical_user": 1},
        {"equipment_id": 999},
        {"ip_address": "not-an-ip"},
        {"disk_usage": [{"name": "C:", "capacity_gb": 100, "used_gb": 50, "free_gb": 50, "percent": 150}]},
        {"disk_usage": [{"name": "C:", "capacity_gb": 100, "used_gb": 50, "free_gb": 50, "percent": 50, "extra": 1}]},
        {"system_info": {"arbitrary_untrusted_blob": "nope"}},
    ],
)
def test_computing_profile_rejects_disallowed_or_invalid_fields(enrolled, payload):  # noqa: F811
    identity, key, _ = enrolled
    response = _patch_computing_profile(identity, key, payload)
    assert response.status_code == 422, response.json()
    assert response.json()["error"]["code"] == "validation_failed"


def test_computing_profile_rejects_oversized_unsigned_revoked_and_deleted(enrolled):  # noqa: F811
    identity, key, actor = enrolled
    other = create_computing_equipment(sku="STATE-OTHER", name="Other", kind=identity.equipment.kind)
    assert _patch_computing_profile(identity, key, {"equipment_id": other.pk}).status_code == 422

    # Unsigned
    assert (
        APIClient().patch(COMPUTING_PROFILE_PATH, data=b'{"os_name":"x"}', content_type="application/json").status_code
        == 401
    )
    # Oversized (> 256 KiB)
    big_body = json.dumps({"os_name": "x" * 270000}).encode()
    headers = signed_headers(key, identity.agent_uid, big_body, method="PATCH", path=COMPUTING_PROFILE_PATH)
    assert (
        APIClient().patch(COMPUTING_PROFILE_PATH, data=big_body, content_type="application/json", **headers).status_code
        == 413
    )

    # Deleted computer -> 409
    Equipment.objects.filter(pk=identity.equipment_id).update(deleted_at=timezone.now())
    deleted_resp = _patch_computing_profile(identity, key, {"os_name": "Linux"})
    assert deleted_resp.status_code == 409
    assert deleted_resp.json()["error"]["code"] == "equipment_unavailable"

    # Revoked agent -> 401
    Equipment.objects.filter(pk=identity.equipment_id).update(deleted_at=None)
    transition_agent_state(identity.agent_uid, AgentIdentity.State.REVOKED, actor=actor)
    assert _patch_computing_profile(identity, key, {"os_name": "Linux"}).status_code == 401


def test_storage_quotas_records_over_quota_rows_and_is_idempotent(enrolled):  # noqa: F811
    identity, key, _ = enrolled
    measured_at = "2026-11-30T10:00:00Z"
    payload = {
        "measured_at": measured_at,
        "measurements": [
            {
                "account_identifier": "Alice",
                "account_display_name": "Alice Doe",
                "used_gibibytes": "20.500",
                "quota_gibibytes": "15.000",
            },
            {
                "account_identifier": "bob",
                "used_gibibytes": "4.250",
                "quota_gibibytes": "15.000",
            },
        ],
    }

    first = _post_quotas(identity, key, payload)
    assert first.status_code == 200, first.json()
    assert first.json()["data"]["recorded"] == 2
    assert first.json()["data"]["duplicates"] == 0

    rows = list(StorageQuotaMeasurement.objects.order_by("account_identifier"))
    assert len(rows) == 2
    assert rows[0].account_identifier == "alice"
    assert rows[0].computer_identifier == identity.equipment.sku
    assert rows[0].used_gibibytes == Decimal("20.500")
    assert rows[0].quota_gibibytes == Decimal("15.000")
    # Over-quota measurement passes model clean() so alerts & admin validation work
    rows[0].full_clean()

    # Exact retry is idempotent
    second = _post_quotas(identity, key, payload)
    assert second.status_code == 200, second.json()
    assert second.json()["data"]["recorded"] == 0
    assert second.json()["data"]["duplicates"] == 2
    assert StorageQuotaMeasurement.objects.count() == 2


def test_storage_quotas_rejects_invalid_duplicate_and_unauthorized(enrolled):  # noqa: F811
    identity, key, actor = enrolled
    assert APIClient().post(STORAGE_QUOTA_PATH, data=b"{}", content_type="application/json").status_code == 401

    # Duplicate account within one batch
    dup = _post_quotas(
        identity,
        key,
        {
            "measured_at": "2026-11-30T10:00:00Z",
            "measurements": [
                {"account_identifier": "alice", "used_gibibytes": "1.0", "quota_gibibytes": "10.0"},
                {"account_identifier": "ALICE", "used_gibibytes": "2.0", "quota_gibibytes": "10.0"},
            ],
        },
    )
    assert dup.status_code == 422

    # Unknown top-level field
    unknown = _post_quotas(
        identity,
        key,
        {"measured_at": "2026-11-30T10:00:00Z", "measurements": [], "computer_identifier": "spoof"},
    )
    assert unknown.status_code == 422

    # Deleted equipment -> 409
    Equipment.objects.filter(pk=identity.equipment_id).update(deleted_at=timezone.now())
    assert _post_quotas(identity, key, {"measured_at": "2026-11-30T10:00:00Z", "measurements": []}).status_code == 409

    # Revoked agent -> 401
    Equipment.objects.filter(pk=identity.equipment_id).update(deleted_at=None)
    transition_agent_state(identity.agent_uid, AgentIdentity.State.REVOKED, actor=actor)
    assert _post_quotas(identity, key, {"measured_at": "2026-11-30T10:00:00Z", "measurements": []}).status_code == 401


@pytest.mark.django_db
def test_storage_quota_measurement_clean_allows_over_quota_but_rejects_negative():
    over = StorageQuotaMeasurement(
        measured_at=timezone.now(),
        account_identifier="alice",
        used_gibibytes=Decimal("25.000"),
        quota_gibibytes=Decimal("15.000"),
    )
    over.clean()

    neg = StorageQuotaMeasurement(
        measured_at=timezone.now(),
        account_identifier="alice",
        used_gibibytes=Decimal("-1.000"),
        quota_gibibytes=Decimal("15.000"),
    )
    with pytest.raises(ValidationError):
        neg.clean()


def test_heartbeat_updates_agent_version_when_provided(enrolled):  # noqa: F811
    identity, key, _ = enrolled
    assert identity.agent_version == "1.0.0"

    resp = _post_heartbeat(identity, key, {"agent_version": "2.4.0"})
    assert resp.status_code == 200, resp.json()
    identity.refresh_from_db()
    assert identity.agent_version == "2.4.0"

    # Empty body preserves the updated version
    resp2 = _post_heartbeat(identity, key, {})
    assert resp2.status_code == 200
    identity.refresh_from_db()
    assert identity.agent_version == "2.4.0"
