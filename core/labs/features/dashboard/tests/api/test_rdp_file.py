"""The .rdp download behind ``rdp_file_url`` of the dashboard list.

Production nginx answers 404 for every file under ``/media/rdp_file/`` (tests/unit/test_deploy_media_allowlist.py),
so the link must lead to a permission-checked API download (FIL-4).
"""

from datetime import timedelta

import pytest
from django.utils import timezone
from rest_framework.test import APIClient

from core.labs.models import Bench, ComputingProfile, Equipment
from core.labs.models.resource.equipment.assignment import EquipmentAssignment
from core.labs.models.resource.equipment.computing import TechnicalUser
from tests.factories import (
    BenchFactory,
    EquipmentKindFactory,
    UserFactory,
    create_computing_equipment,
    grant_labs_role,
)

pytestmark = pytest.mark.django_db


def _url(equipment_id: int) -> str:
    return f"/api/labs/dashboard/computers/{equipment_id}/rdp-file"


def _client(role: str | None) -> APIClient:
    user = UserFactory()
    if role:
        grant_labs_role(user, role)
    client = APIClient()
    client.force_authenticate(user)
    return client


@pytest.fixture()
def member():
    return _client("member")


@pytest.fixture()
def bench():
    return BenchFactory(sku="BN-RDP", name="RDP bench")


def _place(unit, bench):
    return EquipmentAssignment.objects.create(bench=bench, equipment=unit, assigned_at=timezone.now())


@pytest.fixture()
def computer(bench):
    """A placed computer whose stored file is gone, as after a deployment that lost the uploads."""
    unit = create_computing_equipment(
        sku="PC-RDP-1",
        name="Rig PC",
        hostname="pc-1.lab",
        technical_user=TechnicalUser.objects.create(username="LAB\\tech_rig"),
        rdp_file="rdp_file/lost.rdp",
    )
    _place(unit, bench)
    return unit


def _listed(client, bench):
    rows = client.get(f"/api/labs/dashboard?q={bench.sku}").json()["data"]
    return next(row for row in rows if row["id"] == bench.pk)["computers"]


def test_the_listed_link_downloads_the_file_even_when_the_stored_one_is_gone(member, bench, computer):
    (entry,) = _listed(member, bench)
    assert entry["rdp_file_url"] == _url(computer.pk)

    response = member.get(entry["rdp_file_url"])

    assert response.status_code == 200
    lines = b"".join(response).decode().splitlines()
    assert "full address:s:pc-1.lab" in lines
    assert "username:s:LAB\\tech_rig" in lines
    assert response["Content-Type"] == "application/x-rdp"
    assert response["Content-Disposition"] == 'attachment; filename="PC-RDP-1.rdp"'
    assert response["X-Content-Type-Options"] == "nosniff"
    assert response["Cache-Control"] == "private, no-store"


def test_each_listed_computer_downloads_its_own_file(member, bench, computer):
    _place(create_computing_equipment(sku="PC-RDP-9", name="Second", hostname="pc-9.lab"), bench)

    first, second = [b"".join(member.get(entry["rdp_file_url"])) for entry in _listed(member, bench)]

    assert b"full address:s:pc-1.lab\n" in first
    assert b"full address:s:pc-9.lab\n" in second


def test_an_unplaced_computer_is_not_found_while_another_is_placed(member, computer):
    other = create_computing_equipment(sku="PC-RDP-9", name="Spare", hostname="pc-9.lab")
    assert member.get(_url(other.pk)).status_code == 404


def test_the_sku_is_the_host_without_a_hostname(member, bench):
    unit = create_computing_equipment(sku="PC-RDP-2", name="No hostname")
    _place(unit, bench)

    (entry,) = _listed(member, bench)

    assert b"full address:s:PC-RDP-2\n" in b"".join(member.get(entry["rdp_file_url"]))


def test_a_renamed_technical_user_is_in_the_next_download(member, computer):
    TechnicalUser.objects.update(username="renamed")
    assert b"username:s:renamed" in b"".join(member.get(_url(computer.pk)))


def test_a_sku_cannot_break_out_of_the_header_or_the_file(member, bench):
    unit = create_computing_equipment(
        sku='..\\PC"; x=1/2', name="Odd", hostname="pc.lab\r\nalternate shell:s:calc.exe"
    )
    _place(unit, bench)

    response = member.get(_url(unit.pk))

    assert response.status_code == 200
    assert response["Content-Disposition"] == 'attachment; filename=".._PC__ x=1_2.rdp"'
    lines = b"".join(response).decode().splitlines()
    assert [line for line in lines if line.startswith("alternate shell")] == ["alternate shell:s:"]


@pytest.mark.parametrize("role", ["member", "coord", "admin"])
def test_everyone_who_reads_the_dashboard_may_download(role, computer):
    assert _client(role).get(_url(computer.pk)).status_code == 200


def test_nobody_else_may_download(computer):
    assert _client(None).get(_url(computer.pk)).status_code == 403
    assert APIClient().get(_url(computer.pk)).status_code == 401


def _unplaced(unit, bench):
    EquipmentAssignment.objects.filter(equipment=unit).update(unassigned_at=timezone.now() + timedelta(minutes=1))


def _deleted(unit, bench):
    Equipment.objects.filter(pk=unit.pk).update(deleted_at=timezone.now())


def _bench_deleted(unit, bench):
    Bench.objects.filter(pk=bench.pk).update(deleted_at=timezone.now())


@pytest.mark.parametrize("hide", [_unplaced, _deleted, _bench_deleted])
def test_a_computer_the_dashboard_does_not_list_is_not_found(hide, member, bench, computer):
    hide(computer, bench)

    response = member.get(_url(computer.pk))

    assert response.status_code == 404
    assert response.json()["error"]["code"] == "not_found"
    assert "pc-1.lab" not in response.content.decode()


def test_other_equipment_and_unknown_ids_are_not_found(member, bench):
    unit = Equipment.objects.create(sku="SCOPE-1", name="Scope", kind=EquipmentKindFactory())
    _place(unit, bench)
    for equipment_id in (unit.pk, 99_999_999):
        response = member.get(_url(equipment_id))
        assert response.status_code == 404
        assert response.json()["error"]["code"] == "not_found"


def test_without_a_host_there_is_neither_link_nor_file(member, bench, computer):
    ComputingProfile.objects.filter(equipment=computer).update(hostname=" ")
    Equipment.objects.filter(pk=computer.pk).update(sku="")

    (entry,) = _listed(member, bench)

    assert entry["rdp_file_url"] is None
    assert member.get(_url(computer.pk)).status_code == 404


def test_a_query_parameter_is_refused(member, computer):
    response = member.get(f"{_url(computer.pk)}?host=other.lab")
    assert response.status_code == 400
    assert response.json()["error"]["code"] == "invalid_query"


def test_the_computer_is_read_with_one_query(member, computer, django_assert_num_queries):
    with django_assert_num_queries(2):  # the caller's roles, the computer
        assert member.get(_url(computer.pk)).status_code == 200
