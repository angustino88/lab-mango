"""Read-only service record selectors: history, one record, and what is coming due.

Same-app reads of the resource models (rooms, stations, benches, equipment) to resolve and name the
resource a record is for, and to keep resources in service in the due list (design note
``docs/proposals/maintenance-service-records.md``).
"""

from datetime import timedelta

from django.db.models import CharField, Q, QuerySet
from django.db.models.functions import Cast
from django.utils import timezone

from core.labs.models import (
    Bench,
    Equipment,
    EquipmentLifecycleState,
    ResourceLifecycleStatus,
    ResourceServiceRecord,
    Room,
    Station,
)
from core.labs.models.resource.base.generic_links import resource_content_type_filter

RESOURCE_MODELS = {"room": Room, "station": Station, "bench": Bench, "equipment": Equipment}
_MODEL_TYPES = {model._meta.model_name: name for name, model in RESOURCE_MODELS.items()}

DUE_STATES = ("overdue", "due_soon")
DEFAULT_DUE_WITHIN_DAYS = 30
MAX_DUE_WITHIN_DAYS = 365


def resource_type_of(record: ResourceServiceRecord) -> str:
    """The API resource type (``room``, ``station``, ``bench``, ``equipment``) of a record's link."""
    model = record.resource_content_type.model
    return _MODEL_TYPES.get(model, model)


def due_state_of(record: ResourceServiceRecord, *, now=None) -> str | None:
    if record.next_due_at is None:
        return None
    return "overdue" if record.next_due_at < (now or timezone.now()) else "due_soon"


def get_resource(*, resource_type: str, resource_id: int):
    """The live (not deleted) resource; raises ``<Model>.DoesNotExist``."""
    return RESOURCE_MODELS[resource_type].objects.get(pk=resource_id, deleted_at__isnull=True)


def _base() -> QuerySet[ResourceServiceRecord]:
    return (
        ResourceServiceRecord.objects.get_queryset()
        .select_related("resource_content_type", "performed_by")
        .prefetch_related("resource")  # one query per resource type on a page (PRF-1)
    )


def _of_type(queryset, resource_type: str, resource_id: int | None = None):
    queryset = queryset.filter(resource_content_type_filter(RESOURCE_MODELS[resource_type]))
    if resource_id is not None:
        queryset = queryset.filter(resource_object_id=str(resource_id))
    return queryset


def list_service_records(
    *,
    resource_type: str | None = None,
    resource_id: int | None = None,
    kind: str | None = None,
    result: str | None = None,
) -> QuerySet[ResourceServiceRecord]:
    """Service history, newest first (``performed_at``, then id)."""
    queryset = _base()
    if resource_type is not None:
        queryset = _of_type(queryset, resource_type, resource_id)
    if kind is not None:
        queryset = queryset.filter(kind=kind)
    if result is not None:
        queryset = queryset.filter(result=result)
    return queryset.order_by("-performed_at", "-pk")


def get_service_record(*, service_record_id: int) -> ResourceServiceRecord:
    return _base().get(pk=service_record_id)


def _in_service() -> Q:
    """Records of resources that are in service and not deleted (one subquery per resource type)."""
    condition = Q(pk__in=[])
    for model in RESOURCE_MODELS.values():
        live = model.objects.filter(deleted_at__isnull=True)
        if model is Equipment:
            live = live.filter(lifecycle_state=EquipmentLifecycleState.IN_SERVICE)
        else:
            live = live.filter(lifecycle_status=ResourceLifecycleStatus.IN_SERVICE)
        ids = live.annotate(object_id=Cast("pk", CharField())).values("object_id")
        condition |= resource_content_type_filter(model) & Q(resource_object_id__in=ids)
    return condition


def _resource_matches(search: str) -> Q:
    """Records whose live resource's SKU or name contains ``search`` (one subquery per resource type)."""
    condition = Q(pk__in=[])
    for model in RESOURCE_MODELS.values():
        ids = (
            model.objects.filter(deleted_at__isnull=True)
            .filter(Q(sku__icontains=search) | Q(name__icontains=search))
            .annotate(object_id=Cast("pk", CharField()))
            .values("object_id")
        )
        condition |= resource_content_type_filter(model) & Q(resource_object_id__in=ids)
    return condition


def list_due_service_records(
    *,
    within_days: int = DEFAULT_DUE_WITHIN_DAYS,
    kind: str | None = None,
    resource_type: str | None = None,
    due_state: str | None = None,
    q: str | None = None,
) -> QuerySet[ResourceServiceRecord]:
    """The latest record per resource and kind whose next due date is before now + ``within_days``.

    A newer record of the same kind replaces an older one, so work already done is never listed as due.
    ``q`` keeps resources whose SKU or name contains it. Oldest due first.
    """
    now = timezone.now()
    latest = (
        ResourceServiceRecord.objects.order_by(
            "resource_content_type", "resource_object_id", "kind", "-performed_at", "-pk"
        )
        .distinct("resource_content_type", "resource_object_id", "kind")
        .values("pk")
    )
    queryset = _base().filter(pk__in=latest).filter(_in_service())
    if due_state == "overdue":
        queryset = queryset.filter(next_due_at__lt=now)
    else:
        queryset = queryset.filter(next_due_at__lt=now + timedelta(days=within_days))
        if due_state == "due_soon":
            queryset = queryset.filter(next_due_at__gte=now)
    if kind is not None:
        queryset = queryset.filter(kind=kind)
    if resource_type is not None:
        queryset = _of_type(queryset, resource_type)
    if q:
        queryset = queryset.filter(_resource_matches(q))
    return queryset.order_by("next_due_at", "pk")


__all__ = [
    "DEFAULT_DUE_WITHIN_DAYS",
    "DUE_STATES",
    "MAX_DUE_WITHIN_DAYS",
    "RESOURCE_MODELS",
    "due_state_of",
    "get_resource",
    "get_service_record",
    "list_due_service_records",
    "list_service_records",
    "resource_type_of",
]
