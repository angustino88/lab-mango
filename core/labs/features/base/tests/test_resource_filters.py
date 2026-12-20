"""One wire contract across ResourceModel descendants and equipment subtypes."""


from datetime import UTC, datetime, timedelta

import pytest
from django.db.models import F
from django.http import QueryDict
from rest_framework.request import Request
from rest_framework.test import APIRequestFactory

from core.labs.features.benches.api.filters import BENCH_FILTERS
from core.labs.features.benches.api.views import BenchFiltersAPIView
from core.labs.features.benches.queries.selectors import list_benches
from core.labs.features.equipment.api.collection import EquipmentCollectionAPIView, EquipmentFiltersAPIView
from core.labs.features.equipment.api.resource_filters import EQUIPMENT_FILTERS
from core.labs.features.equipment.queries.equipment import list_equipment
from core.labs.features.licenses.api.filters import LICENSE_FILTERS
from core.labs.features.licenses.api.views import LicenseFiltersAPIView
from core.labs.features.licenses.queries.selectors import list_licenses
from core.labs.features.locations.rooms.api.filters import ROOM_FILTERS
from core.labs.features.locations.rooms.api.views import RoomFiltersAPIView
from core.labs.features.locations.rooms.queries.selectors import list_rooms
from core.labs.features.locations.stations.api.filters import STATION_FILTERS
from core.labs.features.locations.stations.api.views import StationFiltersAPIView
from core.labs.features.locations.stations.queries.selectors import list_stations
from core.labs.models import Room
from core.labs.models.resource.base.resource import ResourceModel


@pytest.mark.parametrize(
    "spec,selector,expected_state_filters,has_composite_status",
    [
        (ROOM_FILTERS, list_rooms, {"lifecycle_status", "access_policy", "condition", "activity_status"}, False),
        (STATION_FILTERS, list_stations, {"lifecycle_status", "access_policy", "condition", "activity_status"}, False),
        (BENCH_FILTERS, list_benches, {"lifecycle_status", "condition", "activity_status"}, False),
        (EQUIPMENT_FILTERS, list_equipment, {"status"}, True),
        (LICENSE_FILTERS, list_licenses, {"status"}, True),
    ],
)
def test_common_fields_work_for_every_resource(spec, selector, expected_state_filters, has_composite_status):
    queryset = selector()
    assert issubclass(queryset.model, ResourceModel)
    serializer = spec.serializer("ResourceTestQuery")(
        data=QueryDict("id=1,2&owner_id=3,4&group_id=5&q=abc&ordering=-name&created_at_gte=2026-01-01T00:00:00Z")
    )
    assert serializer.is_valid(), serializer.errors
    filtered = spec.apply(queryset, serializer.validated_data)
    sql, params = filtered.query.sql_with_params()
    assert filtered.query.order_by == (F("name").desc(nulls_last=True), F("pk").asc())
    assert all(value in params for value in (1, 2, 3, 4, 5))
    assert "IN" in sql
    filter_names = {entry["name"] for entry in spec.metadata()["filters"]}
    assert {
        "id",
        "owner_id",
        "group_id",
        "created_at_gte",
        "created_at_lt",
        *expected_state_filters,
    } <= filter_names
    assert ("status" in filter_names) is has_composite_status


@pytest.mark.django_db
def test_created_at_range_includes_the_start_and_excludes_the_end():
    """QRY-5: ``created_at_gte`` keeps ``created >= bound``, ``created_at_lt`` keeps ``created < bound``."""
    lower = datetime(2026, 1, 1, tzinfo=UTC)
    upper = datetime(2026, 2, 1, tzinfo=UTC)
    created = {
        "before-start": lower - timedelta(microseconds=1),
        "at-start": lower,
        "inside": lower + timedelta(days=1),
        "at-end": upper,
    }
    for sku, value in created.items():
        room = Room.objects.create(sku=f"QRY5-{sku}", name=f"QRY5 {sku}")
        Room.objects.filter(pk=room.pk).update(created=value)

    def skus(query: str) -> set[str]:
        serializer = ROOM_FILTERS.serializer("ResourceRangeQuery")(data=QueryDict(query))
        assert serializer.is_valid(), serializer.errors
        rows = ROOM_FILTERS.apply(list_rooms().filter(sku__startswith="QRY5-"), serializer.validated_data)
        return {sku.removeprefix("QRY5-") for sku in rows.values_list("sku", flat=True)}

    assert skus("created_at_gte=2026-01-01T00:00:00Z") == {"at-start", "inside", "at-end"}
    assert skus("created_at_lt=2026-02-01T00:00:00Z") == {"before-start", "at-start", "inside"}
    assert skus("created_at_gte=2026-01-01T00:00:00Z&created_at_lt=2026-02-01T00:00:00Z") == {"at-start", "inside"}


@pytest.mark.parametrize("old_name", ["created_at_after", "created_at_before"])
def test_removed_created_at_names_are_unknown_parameters(old_name):
    serializer = ROOM_FILTERS.serializer("ResourceRangeQuery")(data=QueryDict(f"{old_name}=2026-01-01T00:00:00Z"))
    assert not serializer.is_valid()
    assert [error.code for error in serializer.errors[old_name]] == ["invalid_query"]


@pytest.mark.parametrize(
    "view_class,spec",
    [
        (RoomFiltersAPIView, ROOM_FILTERS),
        (StationFiltersAPIView, STATION_FILTERS),
        (BenchFiltersAPIView, BENCH_FILTERS),
        (EquipmentFiltersAPIView, EquipmentCollectionAPIView.filter_spec),
        (LicenseFiltersAPIView, LICENSE_FILTERS),
    ],
)
def test_resource_metadata_uses_identical_envelope(view_class, spec):
    view = view_class()
    view.request = Request(APIRequestFactory().get("/filters"))
    response = view.handle_get(view.request)
    assert response.status_code == 200
    assert response.data["data"] == spec.metadata()
    assert view.permission_classes


def test_equipment_assignment_and_room_and_bench_extensions_compile():
    for spec, selector, query in (
        (EQUIPMENT_FILTERS, list_equipment, "category_id=1,2&kind_id=3,4&type_id=5&manufacturer_id=6&assigned=false"),
        (
            ROOM_FILTERS,
            list_rooms,
            "country_id=1,2&city_id=3&building_id=4&lifecycle_status=in_service&activity_status=idle",
        ),
        (BENCH_FILTERS, list_benches, "setup_location_id=1,2&bench_group_id=3&type_id=4&favorite=false"),
    ):
        serializer = spec.serializer("ExtensionTestQuery")(data=QueryDict(query))
        assert serializer.is_valid(), serializer.errors
        spec.apply(selector(), serializer.validated_data).query.sql_with_params()


def test_equipment_collection_inherits_resource_contract_and_typed_filters():
    """One collection for every category (step 6): shared and typed filters compile to SQL."""
    fields = EquipmentCollectionAPIView.ListQuerySerializer().fields
    assert {"owner_id", "group_id", "q", "ordering", "status", "assigned", "category_id"} <= set(fields)
    assert {"material_id", "size_id", "resolution_id", "protocol_id", "customer_id", "technical_user_id"} <= set(fields)
    params = QueryDict("owner_id=7,8&technical_user_id=3&size_id=4&q=server")
    serializer = EquipmentCollectionAPIView.ListQuerySerializer(data=params)
    assert serializer.is_valid(), serializer.errors
    queryset = EquipmentCollectionAPIView.filter_spec.apply(
        EquipmentCollectionAPIView.queryset_provider(), serializer.validated_data
    )
    sql, query_params = queryset.query.sql_with_params()
    assert "owner_id" in sql and "technical_user_id" in sql and "size_id" in sql
    assert 7 in query_params and 8 in query_params and 3 in query_params and "%server%" in query_params
    metadata = EquipmentFiltersAPIView.filter_spec.metadata()
    assert {item["name"] for item in metadata["filters"]} >= {"owner_id", "technical_user_id", "category_id"}


def test_all_resource_openapi_contracts_validate():
    from drf_spectacular.generators import SchemaGenerator
    from drf_spectacular.validation import validate_schema

    from core.labs.features.benches.api.urls import urlpatterns as benches
    from core.labs.features.equipment.api.urls import urlpatterns as equipment
    from core.labs.features.licenses.api.urls import urlpatterns as licenses
    from core.labs.features.locations.api.urls import urlpatterns as locations

    schema = SchemaGenerator(patterns=[*benches, *equipment, *licenses, *locations]).get_schema(public=True)
    validate_schema(schema)
    expected_state_params = {
        "benches": {"lifecycle_status", "condition", "activity_status"},
        "licenses": {"status"},
        "rooms": {"lifecycle_status", "access_policy", "condition", "activity_status"},
        "stations": {"lifecycle_status", "access_policy", "condition", "activity_status"},
    }
    for collection in ("benches", "equipment", "licenses", "rooms", "stations"):
        endpoint = schema["paths"][f"/{collection}"]["get"]
        if collection == "equipment":
            continue  # path is shared by the explicit equipment collection handlers; query schema checked separately.
        parameters = {item["name"]: item for item in endpoint.get("parameters", [])}
        if not parameters:
            continue
        assert parameters["owner_id"]["schema"]["type"] == "string"
        assert {"q", "ordering", *expected_state_params[collection]} <= parameters.keys()
        if collection != "licenses":
            assert "status" not in parameters
        assert "get" in schema["paths"][f"/{collection}/filters"]
    category_path = schema["paths"]["/equipment"]["get"]
    category_parameters = {item["name"]: item for item in category_path["parameters"]}
    assert {"owner_id", "technical_user_id"} <= category_parameters.keys()



