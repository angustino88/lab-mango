"""Equipment-specific API foundation and persistence helpers."""

from core.common.api.strict_json import StrictObjectJSONParser
from core.labs.features.base import LAB_OPERATIONS_ACCESS, ORGANIZATION_ACCESS, FeatureAPIView
from core.labs.features.base.strict_query import StrictQueryMixin

# Equipment is visible to and managed by lab operators only (owner decision R4, 2026-11-10), or an
# API key (agents). Department scope (redesign OD9) is a later stage.
EQUIPMENT_PERMISSIONS = LAB_OPERATIONS_ACCESS
# Organisation lookups (departments, groups) served from this feature but used by other screens stay
# readable by every Labs role (R9, owner decision 2026-11-11); writes need equipment_reference.manage
# (``create_catalog_reference``).
ORGANIZATION_PERMISSIONS = ORGANIZATION_ACCESS

# JSON writes take one strict JSON object (request standard SAF-3, TRN-2, HDR-1, BDY): form-encoded and
# multipart bodies are 415, and duplicate keys, a bare array, NaN or a non-UTF-8 charset are 400. The image
# upload keeps its multipart parser (ResourceImageAPIView).
JSON_OBJECT_PARSERS = [StrictObjectJSONParser]


def sku_exists(sku: str, *, exclude_pk: int | None = None) -> bool:
    """Check normalized canonical SKUs."""
    from core.labs.models.resource.equipment.equipment import Equipment

    queryset = Equipment.objects.filter(sku=sku.strip(), deleted_at__isnull=True)
    if exclude_pk is not None:
        queryset = queryset.exclude(pk=exclude_pk)
    return queryset.exists()


def is_active_sku_unique_error(error) -> bool:
    """Recognize only the canonical equipment SKU constraint reported by PostgreSQL."""
    cause = error.__cause__ or error
    return getattr(getattr(cause, "diag", None), "constraint_name", None) == "equipment_active_sku_unique"


class EquipmentAPIView(StrictQueryMixin, FeatureAPIView):
    """Equipment specialization of the shared feature API foundation.

    Query parameters are allowlisted per operation (QRY-1, equipment audit A-19): an operation whose
    contract declares no query serializer refuses every parameter with ``400 invalid_query``, writes
    included. Operations with a query serializer validate their own parameters.
    """

    permission_classes = EQUIPMENT_PERMISSIONS
    parser_classes = JSON_OBJECT_PARSERS
    schema_tags = ("Equipment",)
