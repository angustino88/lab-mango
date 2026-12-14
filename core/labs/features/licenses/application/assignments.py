"""Commands for assigning and releasing licenses on equipment."""

from dataclasses import dataclass

from django.db import IntegrityError, transaction
from django.utils import timezone

from core.labs.features.base.department_scope import require_resource_write
from core.labs.features.licenses.exceptions import LicenseAlreadyAssigned, LicenseConflict
from core.labs.models import Equipment, License, LicenseAssignment

from .status import sync_seat_status


@dataclass(frozen=True)
class AssignLicenseInput:
    equipment_id: int
    license_id: int


@dataclass(frozen=True)
class UnassignLicenseInput:
    equipment_id: int
    license_id: int


@transaction.atomic
def assign_license(command: AssignLicenseInput, *, actor):
    equipment = Equipment.objects.select_for_update().get(id=command.equipment_id, deleted_at__isnull=True)
    license_record = License.objects.select_for_update().get(id=command.license_id, deleted_at__isnull=True)
    # A seat of one department's license goes to another department's unit only with rights on both.
    require_resource_write(actor, equipment, license_record)
    assignment = LicenseAssignment.objects.select_for_update().filter(
        equipment=equipment,
        license=license_record,
        unassigned_at__isnull=True,
    ).first()
    if assignment:
        return assignment
    # Seats are the number of equipment items that may use the license at once. The license row is
    # locked above, so concurrent assignments of one license are checked one after another.
    in_use = LicenseAssignment.objects.filter(license=license_record, unassigned_at__isnull=True).count()
    if in_use >= license_record.seats:
        raise LicenseConflict("All seats of this license are already in use.")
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
    # Same lock order as assign (equipment, then license) so the seat count read below is stable.
    equipment = Equipment.objects.select_for_update().filter(id=command.equipment_id).first()
    license_record = License.objects.select_for_update().filter(id=command.license_id).first()
    # Releasing a seat needs rights on the unit only, so deleting one's own unit is never blocked by the
    # department of a license it used.
    if equipment is not None:
        require_resource_write(actor, equipment)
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


__all__ = ["AssignLicenseInput", "UnassignLicenseInput", "assign_license", "unassign_license"]
