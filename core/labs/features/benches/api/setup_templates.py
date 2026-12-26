"""Bench setup templates: the equipment a set-up needs, and a check of what the inventory has for it."""

from __future__ import annotations

from typing import Any

from drf_spectacular.utils import extend_schema_field
from rest_framework import serializers

from core.common.api.summary_serializers import choice_field, embedded_resource
from core.labs.features.base import operation
from core.labs.features.base.serializers import NamedReferenceSerializer
from core.labs.features.equipment.contracts import CONNECTION_CHECK_CHOICES
from core.labs.models.resource.bench.setup_template import (
    MAX_ITEM_QUANTITY,
    MAX_TEMPLATE_CONNECTIONS,
    MAX_TEMPLATE_ITEMS,
)
from core.labs.models.resource.equipment.connection import EquipmentConnectionType

from ..application import setup_templates as commands
from ..queries import setup_templates as queries
from .serializers import BenchEquipmentCandidateSerializer
from .views import BenchAPIView

# Serializers -------------------------------------------------------------------------------------


@embedded_resource
class BenchSetupTemplateItemSerializer(serializers.Serializer):
    """A requirement line: ``quantity`` units matching every criterion that is set."""

    id = serializers.IntegerField(read_only=True)
    position = serializers.IntegerField(read_only=True)
    label = serializers.CharField(read_only=True)
    quantity = serializers.IntegerField(read_only=True)
    is_optional = serializers.BooleanField(read_only=True)
    category = NamedReferenceSerializer(read_only=True, allow_null=True)
    kind = NamedReferenceSerializer(read_only=True, allow_null=True)
    type = NamedReferenceSerializer(source="equipment_type", read_only=True, allow_null=True)
    manufacturer = NamedReferenceSerializer(read_only=True, allow_null=True)
    product_model = NamedReferenceSerializer(read_only=True, allow_null=True)
    criteria = serializers.SerializerMethodField(help_text="The criteria as one line of text.")

    def get_criteria(self, obj) -> str:
        return criteria_text(obj)


@embedded_resource
class BenchSetupTemplateConnectionSerializer(serializers.Serializer):
    """Each unit of the target line needs a connection of this type from a unit of the source line."""

    id = serializers.IntegerField(read_only=True)
    source_position = serializers.IntegerField(
        source="source_item.position", read_only=True, help_text="Position of the line that feeds or drives."
    )
    target_position = serializers.IntegerField(
        source="target_item.position", read_only=True, help_text="Position of the line that is fed or driven."
    )
    connection_type = choice_field(EquipmentConnectionType.choices)
    is_optional = serializers.BooleanField(read_only=True)


class BenchSetupTemplateSerializer(serializers.Serializer):
    id = serializers.IntegerField(read_only=True)
    name = serializers.CharField(read_only=True)
    description = serializers.CharField(read_only=True)
    bench_type = NamedReferenceSerializer(read_only=True, allow_null=True)
    is_active = serializers.BooleanField(read_only=True)
    items = BenchSetupTemplateItemSerializer(many=True, read_only=True)
    connections = serializers.SerializerMethodField(help_text="Connections the set-up needs between its lines.")
    created_at = serializers.DateTimeField(source="created", read_only=True)
    updated_at = serializers.DateTimeField(source="modified", read_only=True)

    @extend_schema_field(BenchSetupTemplateConnectionSerializer(many=True))
    def get_connections(self, template: Any) -> list[dict[str, Any]]:
        rows = queries.template_connections(template)
        return list(BenchSetupTemplateConnectionSerializer(rows, many=True).data)


class BenchSetupTemplateItemWriteSerializer(serializers.Serializer):
    label = serializers.CharField(required=False, allow_blank=True, max_length=255, default="")
    quantity = serializers.IntegerField(min_value=1, max_value=MAX_ITEM_QUANTITY, default=1)
    is_optional = serializers.BooleanField(required=False, default=False)
    category_id = serializers.IntegerField(min_value=1, required=False, allow_null=True, default=None)
    kind_id = serializers.IntegerField(min_value=1, required=False, allow_null=True, default=None)
    type_id = serializers.IntegerField(min_value=1, required=False, allow_null=True, default=None)
    manufacturer_id = serializers.IntegerField(min_value=1, required=False, allow_null=True, default=None)
    product_model_id = serializers.IntegerField(min_value=1, required=False, allow_null=True, default=None)


class BenchSetupTemplateConnectionWriteSerializer(serializers.Serializer):
    source_position = serializers.IntegerField(
        min_value=0,
        max_value=MAX_TEMPLATE_ITEMS - 1,
        help_text="Index in ``items`` (from 0) of the supply, host or sender.",
    )
    target_position = serializers.IntegerField(
        min_value=0,
        max_value=MAX_TEMPLATE_ITEMS - 1,
        help_text="Index in ``items`` (from 0) of the consumer, device or receiver.",
    )
    connection_type = serializers.ChoiceField(choices=EquipmentConnectionType.choices)
    is_optional = serializers.BooleanField(required=False, default=False)


class BenchSetupTemplateWriteSerializer(serializers.Serializer):
    name = serializers.CharField(max_length=255)
    description = serializers.CharField(required=False, allow_blank=True, default="")
    bench_type_id = serializers.IntegerField(min_value=1, required=False, allow_null=True, default=None)
    is_active = serializers.BooleanField(required=False, default=True)
    items = BenchSetupTemplateItemWriteSerializer(many=True, max_length=MAX_TEMPLATE_ITEMS, min_length=1)
    connections = BenchSetupTemplateConnectionWriteSerializer(
        many=True,
        required=False,
        max_length=MAX_TEMPLATE_CONNECTIONS,
        help_text="Left out of a replace, the stored connections are kept while their lines are recognisable; "
        "otherwise the request is refused.",
    )


class BenchSetupTemplateListQuerySerializer(serializers.Serializer):
    page = serializers.IntegerField(min_value=1, required=False)
    page_size = serializers.IntegerField(min_value=1, max_value=100, required=False)
    q = serializers.CharField(required=False, min_length=1, max_length=100, help_text="Part of the name.")
    bench_type = serializers.IntegerField(required=False, min_value=1)
    is_active = serializers.BooleanField(required=False, allow_null=True, default=None)


class BenchSetupCheckQuerySerializer(serializers.Serializer):
    bench_id = serializers.IntegerField(
        required=False,
        min_value=1,
        help_text="Count the units already on this bench and rank the others by nearness to it.",
    )


@embedded_resource
class BenchSetupCandidateSerializer(BenchEquipmentCandidateSerializer):
    """A unit the check suggests for a line (same fields as an equipment candidate of the bench)."""


@embedded_resource
class BenchSetupUnitSerializer(serializers.Serializer):
    """A unit that counts toward a line: on the bench, or connected to it from elsewhere."""

    id = serializers.IntegerField(read_only=True)
    sku = serializers.CharField(read_only=True)
    name = serializers.CharField(read_only=True)
    kind = NamedReferenceSerializer(read_only=True)
    product_model = NamedReferenceSerializer(read_only=True, allow_null=True)


@embedded_resource
class BenchSetupLineCheckSerializer(serializers.Serializer):
    item = BenchSetupTemplateItemSerializer(read_only=True)
    status = serializers.SerializerMethodField(
        help_text="on_bench (already set up, on the bench or connected to it), available (the inventory can fill it) "
        "or short (it cannot)."
    )
    missing = serializers.IntegerField(source="check.missing", read_only=True)
    on_bench = BenchSetupUnitSerializer(source="check.on_bench", many=True, read_only=True)
    connected = BenchSetupUnitSerializer(
        source="check.connected",
        many=True,
        read_only=True,
        help_text="Units that stand elsewhere and are connected to a unit on the bench.",
    )
    ready = BenchSetupCandidateSerializer(
        source="check.ready", many=True, read_only=True, help_text="Units to add, closest first."
    )
    ready_count = serializers.IntegerField(
        source="check.ready_count", read_only=True, help_text="Every ready unit matching the line."
    )
    with_problems = BenchSetupCandidateSerializer(
        source="check.with_problems", many=True, read_only=True, help_text="A few matching units with a problem."
    )
    with_problems_count = serializers.IntegerField(source="check.with_problems_count", read_only=True)

    def get_status(self, obj) -> str:
        return obj["check"].status


@embedded_resource
class BenchSetupConnectionCheckSerializer(serializers.Serializer):
    connection = BenchSetupTemplateConnectionSerializer(read_only=True)
    status = choice_field(CONNECTION_CHECK_CHOICES, source="check.status")
    units_without = BenchSetupUnitSerializer(
        source="check.units_without", many=True, read_only=True, help_text="Units that lack this connection."
    )


class BenchSetupCheckSerializer(serializers.Serializer):
    template = NamedReferenceSerializer(read_only=True)
    bench = NamedReferenceSerializer(read_only=True, allow_null=True)
    is_ready = serializers.BooleanField(
        read_only=True, help_text="Every required line is on the bench or can be filled from the inventory."
    )
    is_connected = serializers.BooleanField(
        read_only=True,
        allow_null=True,
        help_text="Every required connection is in place; null without a bench.",
    )
    lines = BenchSetupLineCheckSerializer(many=True, read_only=True)
    connections = BenchSetupConnectionCheckSerializer(many=True, read_only=True)


def criteria_text(item: Any) -> str:
    parts = [
        ref.name
        for ref in (item.manufacturer, item.product_model, item.equipment_type, item.kind, item.category)
        if ref is not None
    ]
    return item.label or " / ".join(parts)


# Views -------------------------------------------------------------------------------------------


class BenchSetupTemplateAPIView(BenchAPIView):
    schema_tags = ("Bench Setup Templates",)

    def project_result(self, result):
        return queries.get_setup_template(template_id=result.pk)


class BenchSetupTemplateListCreateAPIView(BenchSetupTemplateAPIView):
    """Bench setup templates (lab operators): the equipment each set-up needs."""

    get_contract = operation(
        "BenchSetupTemplateList",
        BenchSetupTemplateSerializer,
        query=BenchSetupTemplateListQuerySerializer,
        many=True,
    )
    post_contract = operation(
        "BenchSetupTemplateCreate",
        BenchSetupTemplateSerializer,
        request=BenchSetupTemplateWriteSerializer,
        created=True,
    )

    def handle_get(self, request, **kwargs):
        filters, error = self.validate_query()
        if error is not None:
            return error
        filters = {k: v for k, v in (filters or {}).items() if k not in ("page", "page_size") and v is not None}
        return self._execute(lambda: queries.list_setup_templates(**filters))

    def handle_post(self, request, **kwargs):
        return self._write(commands.create_setup_template, project=True)


class BenchSetupTemplateDetailAPIView(BenchSetupTemplateAPIView):
    """One bench setup template. PUT replaces it with its lines."""

    get_contract = operation("BenchSetupTemplateDetail", BenchSetupTemplateSerializer)
    put_contract = operation(
        "BenchSetupTemplateReplace", BenchSetupTemplateSerializer, request=BenchSetupTemplateWriteSerializer
    )
    delete_contract = operation("BenchSetupTemplateDelete", None, delete=True)

    def handle_get(self, request, template_id, **kwargs):
        return self._execute(lambda: queries.get_setup_template(template_id=template_id))

    def handle_put(self, request, template_id, **kwargs):
        return self._write(commands.replace_setup_template, lookup={"template_id": template_id}, project=True)

    def handle_delete(self, request, template_id, **kwargs):
        return self._execute(
            lambda: commands.delete_setup_template(template_id=template_id, actor=request.user), delete=True
        )


class BenchSetupTemplateCheckAPIView(BenchSetupTemplateAPIView):
    """Check a template against the inventory, and against one bench with bench_id. Changes nothing.

    Per line: units already on the bench that count toward it, ready units to add (closest first, each unit
    counted for one line only, narrower lines first), how many more have a problem, and what is missing.
    """

    get_contract = operation(
        "BenchSetupTemplateCheck", BenchSetupCheckSerializer, query=BenchSetupCheckQuerySerializer
    )

    def handle_get(self, request, template_id, **kwargs):
        filters, error = self.validate_query()
        if error is not None:
            return error
        return self._execute(
            lambda: queries.check_setup_template(
                template_id=template_id, bench_id=(filters or {}).get("bench_id"), actor=request.user
            )
        )


__all__ = (
    "BenchSetupTemplateCheckAPIView",
    "BenchSetupTemplateDetailAPIView",
    "BenchSetupTemplateListCreateAPIView",
)
