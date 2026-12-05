"""Release equipment from its active bench assignment."""

from dataclasses import dataclass

from django.db import transaction

from core.labs.models import Equipment
from core.labs.models.resource.equipment.assignment import EquipmentAssignment

from ._placement import close_placement


@dataclass(frozen=True, slots=True)
class UnassignEquipmentInput:
    equipment_id: int


@transaction.atomic
def unassign_equipment(command: UnassignEquipmentInput, *, actor):
    equipment = Equipment.objects.select_for_update().get(id=command.equipment_id, deleted_at__isnull=True)
    assignment = EquipmentAssignment.objects.select_for_update().filter(
        equipment=equipment, unassigned_at__isnull=True
    ).first()
    if assignment is None:
        return None
    close_placement(assignment, actor=actor)
    return assignment
