"""Helpers for generic links to lab resources (audits, costs, requisitions, service records).

Every lab resource is one concrete model with one ContentType, so a generic link stores that ContentType.
"""

from __future__ import annotations

from django.contrib.contenttypes.models import ContentType
from django.db import DatabaseError, models
from django.db.models import Q


def _model_of(resource: type[models.Model] | models.Model) -> type[models.Model]:
    model: type[models.Model] = resource if isinstance(resource, type) else type(resource)
    return model._meta.concrete_model or model


def resource_root_model(resource: type[models.Model] | models.Model) -> type[models.Model]:
    """Return the concrete model of ``resource`` (a model or instance)."""
    return _model_of(resource)


def resource_content_type(resource: type[models.Model] | models.Model) -> ContentType:
    """ContentType that generic links to ``resource`` store."""
    return ContentType.objects.get_for_model(_model_of(resource), for_concrete_model=True)


def resource_content_types(resource: type[models.Model] | models.Model) -> list[ContentType]:
    """ContentTypes to match when reading generic links to ``resource`` (always exactly one)."""
    return [resource_content_type(resource)]


def resource_content_type_filter(
    model: type[models.Model],
    *,
    field_name: str = "resource_content_type",
) -> Q:
    """Return a Q filter matching ``field_name`` for ``model``.

    Uses Django's cached ``ContentType.objects.get_for_model`` so correlated subqueries filter by the integer FK
    instead of joining ``django_content_type``. Falls back to an ``app_label``/``model`` lookup when database
    access is unavailable (DB-less tests or pre-migration schema introspection).
    """
    concrete = _model_of(model)
    try:
        content_type = ContentType.objects.get_for_model(concrete, for_concrete_model=True)
        if content_type.pk is not None:
            return Q(**{f"{field_name}_id": int(content_type.pk)})
    except RuntimeError, DatabaseError:
        pass
    return Q(
        **{f"{field_name}__app_label": concrete._meta.app_label, f"{field_name}__model": concrete._meta.model_name}
    )
