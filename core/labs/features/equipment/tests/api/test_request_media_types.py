"""Equipment JSON writes take one strict JSON object (audit A-01, A-28; request standard SAF-3, TRN-2, HDR-1, BDY)."""

import json
from datetime import timedelta

import pytest
from django.contrib.auth import get_user_model
from django.utils import timezone
from rest_framework.test import APIClient

from core.labs.features.equipment.tests.roles import grant_labs_role
from core.labs.models import EquipmentCategory, EquipmentKind
from tests.factories import create_computing_equipment

ROOT = "/api/labs/"
KEY = "1d2c3b4a-5e6f-4a7b-8c9d-0e1f2a3b4c5d"
User = get_user_model()


@pytest.fixture
def coord(db):
    client = APIClient()
    client.force_authenticate(grant_labs_role(User.objects.create_user(username="media-coord"), "coord"))
    return client


@pytest.fixture
def unit(db):
    category, _ = EquipmentCategory.objects.get_or_create(
        key="computing", defaults={"name": "Computing", "definition": "Computing", "active": True}
    )
    kind = EquipmentKind.objects.create(category=category, name="Media kind")
    return create_computing_equipment(sku="MEDIA-1", name="Media unit", kind=kind)


def _loan_body(unit):
    return {
        "equipment_ids": [unit.pk],
        "borrower_name": "Anna",
        "due_at": (timezone.now() + timedelta(days=2)).isoformat(),
    }


@pytest.mark.django_db
@pytest.mark.parametrize("media", ["multipart", "application/x-www-form-urlencoded"])
def test_form_bodies_are_415_on_json_writes(coord, unit, media):
    url = ROOT + f"equipment/{unit.pk}"
    if media == "multipart":
        response = coord.patch(url, {"name": "Renamed"}, format="multipart")
    else:
        response = coord.generic("PATCH", url, "name=Renamed", content_type=media)

    assert response.status_code == 415
    assert response.data["error"]["code"] == "unsupported_media_type"
    unit.refresh_from_db()
    assert unit.name == "Media unit"


@pytest.mark.django_db
def test_form_body_is_415_on_an_action(coord, unit):
    response = coord.post(
        ROOT + f"equipment/{unit.pk}/actions/change-condition",
        {"condition": "in_maintenance", "reason": "x", "downtime_reason": "maintenance"},
        format="multipart",
    )

    assert response.status_code == 415


@pytest.mark.django_db
def test_form_body_is_415_on_a_reference_data_create(coord):
    response = coord.post(
        ROOT + "equipment/reference-data/materials",
        {"name": "Steel"},
        format="multipart",
        HTTP_IDEMPOTENCY_KEY=KEY,
    )

    assert response.status_code == 415


@pytest.mark.django_db
@pytest.mark.parametrize(
    "raw",
    [
        '{"name": "A", "name": "B"}',  # duplicate key
        '[{"name": "A"}]',  # a bare array is not an object
        '{"weight_kg": NaN}',
    ],
)
def test_ambiguous_json_is_400(coord, unit, raw):
    response = coord.generic("PATCH", ROOT + f"equipment/{unit.pk}", raw, content_type="application/json")

    assert response.status_code == 400
    assert response.data["error"]["code"] == "malformed_request"


@pytest.mark.django_db
def test_json_write_still_works(coord, unit):
    response = coord.patch(ROOT + f"equipment/{unit.pk}", {"name": "Renamed"}, format="json")

    assert response.status_code == 200, response.data
    assert response.data["data"]["name"] == "Renamed"


@pytest.mark.django_db
def test_json_create_with_charset_still_works(coord, unit):
    response = coord.generic(
        "POST",
        ROOT + "equipment-loans",
        json.dumps(_loan_body(unit)),
        content_type="application/json; charset=utf-8",
        HTTP_IDEMPOTENCY_KEY=KEY,
    )

    assert response.status_code == 201, response.data


@pytest.mark.django_db
def test_equipment_is_addressed_by_id_only_and_updated_by_patch_only(coord, unit):
    """Audit A-16 (PTH-1) and A-14: the sku and uid routes are gone, and PUT is 405."""
    assert coord.get(ROOT + f"equipment/sku/{unit.sku}").status_code == 404
    assert coord.get(ROOT + f"equipment/uid/{unit.uid}").status_code == 404
    put = coord.put(ROOT + f"equipment/{unit.pk}", {"name": "Put"}, format="json")
    assert put.status_code == 405
    assert put["Allow"] == "GET, PATCH, DELETE, OPTIONS"


@pytest.mark.django_db
def test_image_upload_keeps_multipart(coord, unit):
    response = coord.put(ROOT + f"equipment/{unit.pk}/image", {}, format="multipart")

    assert response.status_code != 415


@pytest.mark.django_db
def test_reference_data_create_without_idempotency_key_is_400(coord):
    response = coord.post(ROOT + "equipment/reference-data/materials", {"name": "Steel"}, format="json")

    assert response.status_code == 400
    assert response.data["error"]["code"] == "idempotency_key_required"


def test_equipment_detail_returns_a_strong_etag_and_304_when_unchanged(coord, unit):
    """Audit A-03 (the part that changes no request): detail GETs carry a strong ETag (CCH-2)."""
    url = f"{ROOT}equipment/{unit.pk}"
    first = coord.get(url)
    assert first.status_code == 200
    assert first["Cache-Control"] == "private, no-cache"
    etag = first["ETag"]
    assert etag.startswith('"') and not etag.startswith("W/")

    assert coord.get(url, HTTP_IF_NONE_MATCH=etag).status_code == 304

    assert coord.patch(url, {"name": "Media unit renamed"}, format="json").status_code == 200
    changed = coord.get(url, HTTP_IF_NONE_MATCH=etag)
    assert changed.status_code == 200
    assert changed["ETag"] != etag


@pytest.mark.django_db
@pytest.mark.parametrize("method", ["get", "patch", "delete"])
def test_unknown_query_parameter_is_refused_on_detail_and_writes(coord, unit, method):
    """A-19 (QRY-1): an operation without a query serializer refuses every parameter, writes included."""
    response = getattr(coord, method)(f"{ROOT}equipment/{unit.pk}?expand=everything", {}, format="json")
    assert response.status_code == 400, response.content
    body = json.loads(response.content)
    assert body["error"]["code"] == "invalid_query"
    assert [detail["field"] for detail in body["error"]["details"]] == ["expand"]
    unit.refresh_from_db()
    assert unit.deleted_at is None


@pytest.mark.django_db
def test_unknown_query_parameter_is_refused_on_a_sub_resource(coord, unit):
    response = coord.get(f"{ROOT}equipment/{unit.pk}/placement?debug=1")
    assert response.status_code == 400
    assert json.loads(response.content)["error"]["details"][0]["field"] == "debug"


@pytest.mark.django_db
@pytest.mark.parametrize(
    ("path", "old_name"),
    [
        ("equipment", "category"),
        ("equipment", "kind"),
        ("equipment", "type"),
        ("equipment", "manufacturer"),
        ("equipment/facets?dimension=category_id&", "kind"),
        ("equipment/status-summary", "category"),
        ("equipment/reference-data", "category"),
    ],
)
def test_the_removed_filter_names_are_refused(coord, unit, path, old_name):
    """A-11: only the ``*_id`` names are accepted; the old names are unknown parameters."""
    separator = "" if path.endswith("&") else "?"
    response = coord.get(f"{ROOT}{path}{separator}{old_name}=1")
    assert response.status_code == 400, response.content
    body = json.loads(response.content)
    assert body["error"]["code"] == "invalid_query"
    assert old_name in [detail["field"] for detail in body["error"]["details"]]
