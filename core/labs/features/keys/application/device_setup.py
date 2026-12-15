"""Register a locker controller and its identifier mappings (operator set-up, run from a management command).

A mapping document is applied in one transaction and replaces the device's slot mappings; tag and person
mappings are upserted. Every reference is checked first, so a typo fails the whole document.

    {"locker": "Main hallway", "vendor": "simulator", "external_id": "DEMO-01", "mode": "observe",
     "slots": {"P01": 1, "P02": 2},
     "tags": {"E200341201": "LAB-101"},
     "persons": {"U-12": "jdoe"}}
"""

from dataclasses import dataclass
from typing import Any

from django.contrib.auth import get_user_model
from django.db import transaction

from core.common.domain.errors import ValidationFailed
from core.labs.models.keys import (
    KeyDeviceMode,
    KeyDeviceVendor,
    KeyLocker,
    KeyLockerDevice,
    KeyPersonBinding,
    KeySlot,
    KeySlotBinding,
    KeyTagBinding,
    LabKey,
)


@dataclass(frozen=True, slots=True)
class DeviceSetupResult:
    device: KeyLockerDevice
    slots: int
    tags: int
    persons: int


def configure_key_locker_device(document: dict[str, Any]) -> DeviceSetupResult:
    vendor, mode = document.get("vendor"), document.get("mode", KeyDeviceMode.OBSERVE)
    external_id = str(document.get("external_id", "")).strip()
    if vendor not in KeyDeviceVendor.values:
        raise ValidationFailed(f"vendor must be one of {', '.join(KeyDeviceVendor.values)}.")
    if mode not in KeyDeviceMode.values:
        raise ValidationFailed(f"mode must be one of {', '.join(KeyDeviceMode.values)}.")
    if not external_id or len(external_id) > 100:
        raise ValidationFailed("external_id is required (at most 100 characters).")
    with transaction.atomic():
        locker = KeyLocker.objects.filter(name=document.get("locker")).first()
        if locker is None:
            raise ValidationFailed(f"Unknown locker {document.get('locker')!r}.")
        slots = _slots(locker, document.get("slots", {}))
        tags = _tags(document.get("tags", {}))
        persons = _persons(document.get("persons", {}))
        device, _ = KeyLockerDevice.objects.update_or_create(
            locker=locker, defaults={"vendor": vendor, "external_id": external_id, "mode": mode}
        )
        KeySlotBinding.objects.filter(device=device).delete()
        KeySlotBinding.objects.filter(slot__in=[slot for _, slot in slots]).delete()
        KeySlotBinding.objects.bulk_create(
            KeySlotBinding(device=device, external_slot=external, slot=slot) for external, slot in slots
        )
        for tag, key in tags:
            KeyTagBinding.objects.filter(vendor=vendor, tag=tag).exclude(key=key).delete()
            KeyTagBinding.objects.update_or_create(key=key, defaults={"vendor": vendor, "tag": tag})
        for external, user in persons:
            KeyPersonBinding.objects.update_or_create(vendor=vendor, external_person=external, defaults={"user": user})
    return DeviceSetupResult(device=device, slots=len(slots), tags=len(tags), persons=len(persons))


def _mapping(value: Any, name: str) -> dict[str, Any]:
    if not isinstance(value, dict):
        raise ValidationFailed(f"{name} must be an object.")
    return {str(k).strip(): v for k, v in value.items()}


def _slots(locker: KeyLocker, value: Any) -> list[tuple[str, KeySlot]]:
    mapping = _mapping(value, "slots")
    by_number = {slot.number: slot for slot in KeySlot.objects.filter(locker=locker)}
    if len(set(mapping.values())) != len(mapping):
        raise ValidationFailed("Two vendor slots map to the same locker slot.")
    missing = [str(n) for n in mapping.values() if n not in by_number]
    if missing:
        raise ValidationFailed(f"Locker {locker.name} has no slot {', '.join(missing)}.")
    return [(external, by_number[number]) for external, number in mapping.items()]


def _tags(value: Any) -> list[tuple[str, LabKey]]:
    mapping = _mapping(value, "tags")
    keys = {key.code: key for key in LabKey.objects.filter(code__in=[str(c).upper() for c in mapping.values()])}
    missing = [str(code) for code in mapping.values() if str(code).upper() not in keys]
    if missing:
        raise ValidationFailed(f"Unknown key codes: {', '.join(missing)}.")
    if len({str(c).upper() for c in mapping.values()}) != len(mapping):
        raise ValidationFailed("Two tags map to the same key.")
    return [(tag, keys[str(code).upper()]) for tag, code in mapping.items()]


def _persons(value: Any) -> list[tuple[str, Any]]:
    mapping = _mapping(value, "persons")
    users = {user.username: user for user in get_user_model().objects.filter(username__in=mapping.values())}
    missing = [str(name) for name in mapping.values() if name not in users]
    if missing:
        raise ValidationFailed(f"Unknown usernames: {', '.join(missing)}.")
    return [(external, users[name]) for external, name in mapping.items()]
