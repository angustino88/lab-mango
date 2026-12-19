from decimal import Decimal
from unittest.mock import patch

import pytest
from django.contrib.auth.models import Group
from django.contrib.contenttypes.models import ContentType

from core.labs.features.procurement.api.serializers import (
    RequisitionItemResourceCreateSerializer,
    RequisitionItemResourceSerializer,
)
from core.labs.features.procurement.application.commands import CreateRequisitionItemResourceInput
from core.labs.features.procurement.queries.selectors import list_requisition_item_resources
from core.labs.models import Bench, Equipment, License, Requisition, RequisitionItem, RequisitionItemResource, Station
from core.users.models import URSGroup

pytestmark = pytest.mark.django_db
_role_sequence = 0


def _authorize_coordinator(api_client, user):
    global _role_sequence
    _role_sequence += 1
    group = Group.objects.create(name=f"procurement-test-coord-{_role_sequence}")
    URSGroup.objects.create(group=group, urs_group_id=2000 + _role_sequence, labs_role="coord")
    user.groups.add(group)
    api_client.force_authenticate(user=user)


@pytest.mark.parametrize(
    ("kind", "model"),
    (("bench", Bench), ("equipment", Equipment), ("license", License), ("station", Station)),
)
def test_resource_kind_validates_to_canonical_content_type(kind, model):
    serializer = RequisitionItemResourceCreateSerializer(
        data={
            "resource_kind": kind,
            "resource_id": 1,
            "acquisition_price": {"amount": "1.00", "currency": "EUR"},
        }
    )

    assert serializer.is_valid(), serializer.errors
    assert serializer.validated_data["resource_type_id"] == ContentType.objects.get_for_model(model).pk


def test_stable_kind_post_creates_allocation_through_endpoint(api_client, user):
    requisition = Requisition.objects.create(
        supplier="Supplier",
        request_date="2026-01-01",
        total_amount="1.00",
        creator=user,
    )
    item = RequisitionItem.objects.create(
        requisition=requisition,
        description="Bench",
        quantity=1,
        unit_price="1.00",
        creator=user,
    )
    bench = Bench.objects.create(name="Bench", sku="BENCH", creator=user)
    _authorize_coordinator(api_client, user)
    with patch(
        "core.labs.features.procurement.api.views.public.create_requisition_item_resource",
        return_value=RequisitionItemResource(
            id=9001,  # a created allocation always has an id; the response contract checks it (DOC-4)
            requisition_item=item,
            resource_type=ContentType.objects.get_for_model(Bench),
            resource_id=bench.pk,
            acquisition_price=Decimal("1.00"),
            creator=user,
        ),
    ) as create_allocation:
        response = api_client.post(
            f"/api/labs/requisition-items/{item.pk}/resources",
            {
                "resource_kind": "bench",
                "resource_id": bench.pk,
                "acquisition_price": {"amount": "1.00", "currency": "EUR"},
            },
            format="json",
        )

    assert response.status_code == 201, response.content
    assert response.data["data"]["resource"]["type"] == "bench"
    command = create_allocation.call_args.args[0]
    assert isinstance(command, CreateRequisitionItemResourceInput)
    assert command.resource_type_id == ContentType.objects.get_for_model(Bench).pk
    assert command.resource_id == bench.pk


@pytest.mark.parametrize(
    "payload",
    (
        {"resource_id": 1, "acquisition_price": {"amount": "1.00", "currency": "EUR"}},
        {
            "resource_kind": "room",
            "resource_id": 1,
            "acquisition_price": {"amount": "1.00", "currency": "EUR"},
        },
    ),
    ids=("missing_kind", "unsupported_kind"),
)
def test_invalid_kind_input_returns_422_without_creating_allocation(api_client, user, payload):
    with patch(
        "core.labs.features.procurement.api.views.public.create_requisition_item_resource",
    ) as create_allocation:
        _authorize_coordinator(api_client, user)
        # Requisitions are private: the line must exist and belong to the caller to reach validation.
        requisition = Requisition.objects.create(
            supplier="Supplier", request_date="2026-01-01", total_amount="1.00", creator=user
        )
        item = RequisitionItem.objects.create(
            requisition=requisition, description="Bench", quantity=1, unit_price="1.00", creator=user
        )

        response = api_client.post(
            f"/api/labs/requisition-items/{item.pk}/resources",
            payload,
            format="json",
        )

        assert response.status_code == 422
        create_allocation.assert_not_called()


def test_resource_kind_is_required():
    serializer = RequisitionItemResourceCreateSerializer(
        data={
            "resource_id": 1,
            "acquisition_price": {"amount": "1.00", "currency": "EUR"},
        }
    )

    assert not serializer.is_valid()
    assert "resource_kind" in serializer.errors


def test_resource_kind_with_missing_content_type_is_validation_error(monkeypatch):
    manager = ContentType.objects
    queryset = manager.none()

    def no_kind_content_type(*args, **kwargs):
        return queryset

    monkeypatch.setattr(manager, "filter", no_kind_content_type)
    serializer = RequisitionItemResourceCreateSerializer(
        data={
            "resource_kind": "bench",
            "resource_id": 1,
            "acquisition_price": {"amount": "1.00", "currency": "EUR"},
        }
    )

    assert not serializer.is_valid()
    assert "resource_kind" in serializer.errors


def test_resource_kind_is_read_only_output_with_stable_enum(user):
    requisition = Requisition.objects.create(
        supplier="Supplier",
        request_date="2026-01-01",
        total_amount="1.00",
        creator=user,
    )
    item = RequisitionItem.objects.create(
        requisition=requisition,
        description="Equipment",
        quantity=1,
        unit_price="1.00",
        creator=user,
    )
    bench = Bench.objects.create(name="Bench", sku="BENCH", creator=user)
    allocation = RequisitionItemResource.objects.create(
        requisition_item=item,
        resource_type=ContentType.objects.get_for_model(Bench),
        resource_id=bench.pk,
        acquisition_price=Decimal("1.00"),
        creator=user,
    )
    output_serializer = RequisitionItemResourceSerializer(instance=allocation)
    output_fields = output_serializer.fields
    write_fields = RequisitionItemResourceCreateSerializer().fields

    assert "resource_kind" not in output_fields  # REL-13: the kind is resource.type
    assert output_serializer.data["resource"]["type"] == "bench"
    assert write_fields["resource_kind"].write_only
    assert set(write_fields["resource_kind"].choices) == {"bench", "equipment", "license", "station"}
    assert "resource_type_id" not in write_fields


def test_openapi_create_schema_requires_resource_kind():
    from drf_spectacular.generators import SchemaGenerator

    schema = SchemaGenerator().get_schema(request=None, public=True)
    component = schema["components"]["schemas"]["RequisitionItemResourceCreate"]

    assert "anyOf" not in component
    assert "resource_type_id" not in component["properties"]
    assert {"resource_kind", "resource_id", "acquisition_price"}.issubset(component["required"])


def test_resource_allocation_list_query_budget(django_assert_num_queries, user):
    requisition = Requisition.objects.create(
        supplier="Supplier",
        request_date="2026-01-01",
        total_amount="3.00",
        creator=user,
    )
    item = RequisitionItem.objects.create(
        requisition=requisition,
        description="Equipment",
        quantity=3,
        unit_price="1.00",
        creator=user,
    )
    content_type = ContentType.objects.get_for_model(Bench)
    benches = [Bench.objects.create(name=f"Bench {index}", sku=f"BENCH-{index}", creator=user) for index in range(3)]
    for resource in benches:
        RequisitionItemResource.objects.create(
            requisition_item=item,
            resource_type=content_type,
            resource_id=resource.pk,
            acquisition_price="1.00",
            creator=user,
        )

    with django_assert_num_queries(3):
        allocations = list(list_requisition_item_resources(requisition_item_id=item.pk))
        assert [
            RequisitionItemResourceSerializer(instance=allocation).data["resource"]["type"]
            for allocation in allocations
        ] == ["bench", "bench", "bench"]
