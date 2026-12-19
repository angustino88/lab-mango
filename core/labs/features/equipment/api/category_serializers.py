"""Equipment write serializer base and write-field allowlists."""

from rest_framework import serializers

from core.common.api.summary_serializers import UserReferenceSerializer, embedded_resource
from core.common.api.wire_names import wire_name
from core.labs.features.base.serializers import ResourceWriteSerializerMixin
from core.labs.models.resource.base.resource import Group

from .serializers import (
    EquipmentKindSerializer,
    EquipmentManufacturerSerializer,
    EquipmentProductModelSerializer,
    EquipmentTypeSerializer,
)

EQUIPMENT_WRITE_FIELDS = (
    "kind",
    "type",
    "manufacturer",
    "product_model",
    "sku",
    "name",
    "serial_number",
    "log_label",
    "details",
    "metadata",
    "replacement_date",
    "owner",
    "department",
    "group",
    "firmware_version",
    "power_draw_w",
    "weight_kg",
    "warranty_until",
    "calibration_required",
    "calibration_interval_months",
)


# Request keys that differ from the model column (NAM-2, NAM-3); responses use the same names.
EQUIPMENT_WIRE_NAMES = {"warranty_until": "warranty_end_date"}

# Set once at creation; afterwards only the change-lifecycle action changes it.
EQUIPMENT_CREATE_ONLY_FIELDS = ("lifecycle_state",)


class EquipmentWriteSerializer(ResourceWriteSerializerMixin, serializers.ModelSerializer):
    """Validate related references before model save, including partial updates."""

    def get_fields(self):
        fields = super().get_fields()
        model = self.Meta.model
        for field_name in tuple(fields):
            if field_name in self._declared_fields:  # nested input such as ``computing``
                continue
            model_field = model._meta.get_field(field_name)
            if not model_field.is_relation:
                wire = wire_name(model_field, EQUIPMENT_WIRE_NAMES)
                if wire != field_name:
                    field = fields.pop(field_name)
                    field.source = field_name
                    fields[wire] = field
                continue
            input_name = f"{field_name}_ids" if model_field.many_to_many else f"{field_name}_id"
            field = fields.pop(field_name)
            field.source = field_name
            fields[input_name] = field
        return fields

    def validate(self, attrs):
        attrs = super().validate(attrs)

        unknown = set(self.initial_data) - set(self.fields)
        if unknown:
            raise serializers.ValidationError({key: "Unknown or read-only field." for key in sorted(unknown)})

        def value(name):
            return attrs.get(name, getattr(self.instance, name, None) if self.instance else None)

        kind = value("kind")
        equipment_type = value("type")
        manufacturer = value("manufacturer")
        product_model = value("product_model")
        errors = {}
        if kind and (not kind.active or not kind.category.active):
            errors["kind"] = "Select an active equipment kind and category."
        if equipment_type and kind and equipment_type.kind_id != kind.pk:
            errors["type"] = "The equipment type must belong to the selected kind."
        if product_model and (not manufacturer or product_model.manufacturer_id != manufacturer.pk):
            errors["product_model"] = "The product model must belong to the selected manufacturer."
        for name, reference in (
            ("type", equipment_type),
            ("manufacturer", manufacturer),
            ("product_model", product_model),
        ):
            if reference and not reference.active:
                errors[name] = "Select an active reference."
        owner = value("owner")
        if owner and not owner.is_active:
            errors["owner"] = "Select an active owner."
        if errors:
            raise serializers.ValidationError(errors)
        return attrs


@embedded_resource
class GroupSerializer(serializers.ModelSerializer):
    class Meta:
        model = Group
        fields = ("id", "name")
        read_only_fields = fields
        # Distinct schema name: other apps (users, service desk) have their own group-like components.
        ref_name = "LabsGroupReference"


class EquipmentFormReferenceSerializer(serializers.Serializer):
    kinds = EquipmentKindSerializer(many=True, read_only=True)
    types = EquipmentTypeSerializer(many=True, read_only=True)
    manufacturers = EquipmentManufacturerSerializer(many=True, read_only=True)
    product_models = EquipmentProductModelSerializer(many=True, read_only=True)
    groups = GroupSerializer(many=True, read_only=True)
    owners = UserReferenceSerializer(many=True, read_only=True)
