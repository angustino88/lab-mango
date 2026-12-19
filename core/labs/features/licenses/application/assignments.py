"""Commands for assigning and releasing licenses on equipment."""

from collections.abc import Collection
from dataclasses import dataclass

from django.db import IntegrityError, transaction
from django.utils import timezone

from core.common.domain.errors import DetailMessage, ValidationFailed
from core.labs.features.licenses.exceptions import LicenseAlreadyAssigned, LicenseConflict
from core.labs.models import Equipment, License, LicenseAssignment, LicenseStatus

from .status import sync_seat_status


@dataclass(frozen=True)
class AssignLicenseInput:
    equipment_id: int
    license_id: int
    require_assignable: bool = False
    # The request field that named the equipment; a missing item is then 422 does_not_exist on it (VAL-6).
    equipment_field: str | None = None


@dataclass(frozen=True)
class UnassignLicenseInput:
    equipment_id: int
    license_id: int
    equipment_field: str | None = None


def lock_license_workbook_targets(
    *, equipment_skus: Collection[str], license_skus: Collection[str]
) -> tuple[dict[str, int], dict[str, License], set[tuple[int, int]]]:
    """Within the workbook transaction, lock equipment before licenses, each in primary-key order."""
    equipment = dict(
        Equipment.objects.select_for_update()
        .filter(sku__in=equipment_skus, deleted_at__isnull=True)
        .order_by("pk")
        .values_list("sku", "pk")
    )
    licenses = {
        license.sku: license
        for license in License.objects.select_for_update()
        .filter(sku__in=license_skus, deleted_at__isnull=True)
        .order_by("pk")
    }
    pairs = set(
        LicenseAssignment.objects.filter(
            license_id__in=[license.pk for license in licenses.values()],
            equipment_id__in=equipment.values(),
            unassigned_at__isnull=True,
        ).values_list("license_id", "equipment_id")
    )
    return equipment, licenses, pairs


def _equipment(equipment_id: int, *, field: str | None) -> Equipment:
    """The live equipment row, locked; a body reference that matches none is a field error."""
    queryset = Equipment.objects.select_for_update().filter(id=equipment_id, deleted_at__isnull=True)
    if field is None:
        return queryset.get()
    equipment = queryset.first()
    if equipment is None:
        raise ValidationFailed(details={field: DetailMessage("No live equipment has this ID.", "does_not_exist")})
    return equipment


@transaction.atomic
def assign_license(command: AssignLicenseInput, *, actor):
    if (
        command.equipment_field is not None
        and not License.objects.filter(id=command.license_id, deleted_at__isnull=True).exists()
    ):
        raise License.DoesNotExist()
    equipment = _equipment(command.equipment_id, field=command.equipment_field)
    license_record = License.objects.select_for_update().get(id=command.license_id, deleted_at__isnull=True)
    assignment = LicenseAssignment.objects.select_for_update().filter(
        equipment=equipment,
        license=license_record,
        unassigned_at__isnull=True,
    ).first()
    if assignment:
        return assignment
    if command.require_assignable:
        status = license_record.status_records.order_by("-created", "-id").values_list("status", flat=True).first()
        if status in (LicenseStatus.REVOKED, LicenseStatus.SUSPENDED, LicenseStatus.EXPIRED):
            raise LicenseConflict(f"The license is {status}.", reason="license_not_assignable")
        if license_record.expiry_date and license_record.expiry_date <= timezone.now():
            raise LicenseConflict("The license expiry time has passed.", reason="license_not_assignable")
    # Seats are the number of equipment items that may use the license at once. The license row is
    # locked above, so concurrent assignments of one license are checked one after another.
    in_use = LicenseAssignment.objects.filter(license=license_record, unassigned_at__isnull=True).count()
    if in_use >= license_record.seats:
        raise LicenseConflict("All seats of this license are already in use.", reason="seat_limit")
    try:
        with transaction.atomic():
            assignment = LicenseAssignment(
                equipment=equipment,
                license=license_record,
                creator=actor,
                last_modified_by=actor,
            )
            assignment.save(actor=actor)
        sync_seat_status(license_record, actor=actor, equipment=equipment)
        return assignment
    except IntegrityError as exc:
        assignment = LicenseAssignment.objects.filter(
            equipment=equipment,
            license=license_record,
            unassigned_at__isnull=True,
        ).first()
        if assignment is not None:
            return assignment
        raise LicenseAlreadyAssigned() from exc


@transaction.atomic
def unassign_license(command: UnassignLicenseInput, *, actor):
    if command.equipment_field is not None and not License.objects.filter(id=command.license_id).exists():
        return None
    # Same lock order as assign (equipment, then license) so the seat count read below is stable.
    equipment = Equipment.objects.select_for_update().filter(id=command.equipment_id).first()
    if equipment is None and command.equipment_field is not None:
        raise ValidationFailed(
            details={command.equipment_field: DetailMessage("No equipment has this ID.", "does_not_exist")}
        )
    license_record = License.objects.select_for_update().filter(id=command.license_id).first()
    assignment = LicenseAssignment.objects.select_for_update().filter(
        equipment_id=command.equipment_id,
        license_id=command.license_id,
        unassigned_at__isnull=True,
    ).first()
    if assignment is None:
        return None
    assignment.unassigned_at = timezone.now()
    assignment.last_modified_by = actor
    assignment.save(actor=actor, update_fields=("unassigned_at", "last_modified_by"))
    if license_record is not None:
        sync_seat_status(license_record, actor=actor, equipment=equipment)
    return assignment


__all__ = [
    "AssignLicenseInput",
    "UnassignLicenseInput",
    "assign_license",
    "lock_license_workbook_targets",
    "unassign_license",
]
