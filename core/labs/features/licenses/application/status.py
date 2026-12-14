"""License status transition command."""

from dataclasses import dataclass, field
from typing import Any

from django.db import transaction

from core.labs.features.base.department_scope import require_resource_write
from core.labs.features.licenses.exceptions import InvalidLicenseStatus
from core.labs.models import License, LicenseStatus, LicenseStatusRecord


@dataclass(frozen=True)
class ChangeLicenseStatusInput:
    license_id: int
    status: str
    details: dict[str, Any] = field(default_factory=dict)


@transaction.atomic
def change_license_status(command: ChangeLicenseStatusInput, *, actor):
    license_record = License.objects.select_for_update().get(
        id=command.license_id,
        deleted_at__isnull=True,
    )
    require_resource_write(actor, license_record)
    if command.status not in LicenseStatus.values:
        raise InvalidLicenseStatus(f"Unsupported license status: {command.status}.")
    metadata = command.details
    latest = license_record.status_records.order_by("-created", "-id").first()
    if latest and latest.status == command.status and latest.metadata == metadata:
        return latest
    record = LicenseStatusRecord(
        license=license_record,
        status=command.status,
        metadata=metadata,
        creator=actor,
        last_modified_by=actor,
    )
    record.save(actor=actor)
    return record


def record_initial_status(license_record: License, *, actor) -> LicenseStatusRecord:
    """History starts when the license is created: ``available`` (spec §2.1 default)."""
    record = LicenseStatusRecord(license=license_record, status=LicenseStatus.AVAILABLE, metadata={})
    record.save(actor=actor)
    return record


def sync_seat_status(license_record: License, *, actor, equipment=None) -> LicenseStatusRecord | None:
    """Follow the seats after an assign or release; the caller holds the license row lock.

    ``available`` becomes ``assigned`` when a seat is taken, and ``assigned`` becomes ``available``
    when the last seat is released. A license with no record yet counts as available. Statuses set
    by people (expired, revoked, suspended) are left alone: a seat change never overrides them.
    """
    latest = license_record.status_records.order_by("-created", "-id").values_list("status", flat=True).first()
    in_use = license_record.equipment_assignments.filter(unassigned_at__isnull=True).exists()
    if in_use and latest in (None, LicenseStatus.AVAILABLE):
        target = LicenseStatus.ASSIGNED
    elif not in_use and latest == LicenseStatus.ASSIGNED:
        target = LicenseStatus.AVAILABLE
    else:
        return None
    metadata = {"reason": "seat_assigned" if in_use else "last_seat_released"}
    if equipment is not None:
        metadata["equipment"] = {"id": equipment.pk, "sku": equipment.sku}
    record = LicenseStatusRecord(license=license_record, status=target, metadata=metadata)
    record.save(actor=actor)
    return record


__all__ = ["ChangeLicenseStatusInput", "change_license_status"]
