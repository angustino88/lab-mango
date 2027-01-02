"""The computing profile follows its unit: created with a monitored category, deleted with the unit."""

import pytest

from core.labs.features.equipment.application import UpdateEquipmentInput, update_equipment
from core.labs.models import ComputingProfile, Equipment, EquipmentCategory, EquipmentKind
from core.labs.models.activity.computing_activity import ComputingActivity

pytestmark = pytest.mark.django_db


def _kind(name: str, *, monitored: bool) -> EquipmentKind:
    category = EquipmentCategory.objects.create(name=name, definition=name, monitored=monitored)
    return EquipmentKind.objects.create(category=category, name=name)


def _move_to_computing(unit: Equipment) -> None:
    fields = (("kind", _kind("Computing", monitored=True)),)
    update_equipment(UpdateEquipmentInput(equipment_id=unit.pk, fields=fields), actor=None)


def test_moving_a_unit_into_a_monitored_category_creates_its_profile_and_activity():
    unit = Equipment.objects.create(kind=_kind("Display", monitored=False), sku="PC-MOVE", name="Panel PC")
    assert not ComputingProfile.objects.filter(equipment=unit).exists()

    _move_to_computing(unit)

    assert ComputingProfile.objects.get(equipment=unit).rdp_host == "PC-MOVE"
    assert ComputingActivity.objects.filter(computing=unit).exists()


def test_hard_deleting_a_computing_unit_deletes_its_profile():
    unit = Equipment.objects.create(kind=_kind("Display", monitored=False), sku="PC-GONE", name="Panel PC")
    _move_to_computing(unit)

    Equipment.objects.get(pk=unit.pk).hard_delete()

    assert not ComputingProfile.objects.filter(equipment_id=unit.pk).exists()
