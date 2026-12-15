"""License-owned lookup queries (ADR 002)."""

from collections.abc import Collection
from typing import Any

from django.db.models import CharField, Model, Q, QuerySet, Value
from django.db.models.functions import Lower

from core.common.queries.text_search import text_search_q
from core.labs.models.resource.license.license import (
    LicenseCategory,
    LicenseProduct,
    LicenseRestriction,
    LicenseType,
    LicenseVendor,
)
from core.reference_data.contracts import ReferenceResource
from core.reference_data.public import get_reference, list_references

_CATALOG_MODELS: dict[str, type[Model]] = {
    "vendor": LicenseVendor,
    "product": LicenseProduct,
    "type": LicenseType,
    "category": LicenseCategory,
    "restriction": LicenseRestriction,
}


def license_catalog_entries(
    field: str, *, names: Collection[str] | None = None, limit: int | None = None
) -> list[tuple[int, str, str | None]]:
    """Return (ID, name, product vendor name) for the workbook's catalog references."""
    entries = _CATALOG_MODELS[field]._default_manager.order_by("name", "pk")
    if names is not None:
        entries = entries.alias(normalized_name=Lower("name")).filter(normalized_name__in={n.lower() for n in names})
    vendor = "vendor__name" if field == "product" else Value(None, output_field=CharField())
    return list(entries.values_list("pk", "name", vendor)[:limit])


def list_catalog_references(resource: ReferenceResource, *, actor: Any, filters: dict[str, Any]) -> QuerySet:
    return list_references(resource, actor=actor, filters=filters)


def get_catalog_reference(resource: ReferenceResource, *, actor: Any, reference_id: int) -> Any:
    return get_reference(resource, actor=actor, reference_id=reference_id)


# Vendors
def list_license_vendors(*, search: str | None = None) -> QuerySet[LicenseVendor]:
    qs = LicenseVendor.objects.all().order_by("name", "pk")
    if search:
        qs = qs.filter(text_search_q(search, ("name",)))
    return qs


def get_license_vendor(*, vendor_id: int) -> LicenseVendor:
    return LicenseVendor.objects.get(pk=vendor_id)


def list_license_vendor_options(*, actor: Any = None, q: str | None = None, include_ids: list[int] | None = None) -> QuerySet:
    cond = Q()
    if q:
        cond &= text_search_q(q, ("name",), numbers="prefix")
    if include_ids:
        cond |= Q(pk__in=include_ids)
    return (
        LicenseVendor.objects.filter(cond)
        .annotate(sku=Value(None, output_field=CharField()))
        .values("id", "sku", "name")
        .order_by("name", "id")
    )


# Products
def list_license_products(*, search: str | None = None, vendor_id: int | None = None) -> QuerySet[LicenseProduct]:
    qs = LicenseProduct.objects.select_related("vendor").order_by("name", "pk")
    if vendor_id is not None:
        qs = qs.filter(vendor_id=vendor_id)
    if search:
        qs = qs.filter(text_search_q(search, ("name",)))
    return qs


def get_license_product(*, product_id: int) -> LicenseProduct:
    return LicenseProduct.objects.select_related("vendor").get(pk=product_id)


def list_license_product_options(
    *, actor: Any = None, q: str | None = None, vendor_id: int | None = None, include_ids: list[int] | None = None
) -> QuerySet:
    cond = Q()
    if vendor_id is not None:
        cond &= Q(vendor_id=vendor_id)
    if q:
        cond &= text_search_q(q, ("name",), numbers="prefix")
    if include_ids:
        cond |= Q(pk__in=include_ids)
    return (
        LicenseProduct.objects.filter(cond)
        .annotate(sku=Value(None, output_field=CharField()))
        .values("id", "sku", "name")
        .order_by("name", "id")
    )


# Types
def list_license_types(*, search: str | None = None) -> QuerySet[LicenseType]:
    qs = LicenseType.objects.all().order_by("name", "pk")
    if search:
        qs = qs.filter(text_search_q(search, ("name",)))
    return qs


def get_license_type(*, type_id: int) -> LicenseType:
    return LicenseType.objects.get(pk=type_id)


def list_license_type_options(*, actor: Any = None, q: str | None = None, include_ids: list[int] | None = None) -> QuerySet:
    cond = Q()
    if q:
        cond &= text_search_q(q, ("name",), numbers="prefix")
    if include_ids:
        cond |= Q(pk__in=include_ids)
    return (
        LicenseType.objects.filter(cond)
        .annotate(sku=Value(None, output_field=CharField()))
        .values("id", "sku", "name")
        .order_by("name", "id")
    )


# Categories
def list_license_categories(*, search: str | None = None) -> QuerySet[LicenseCategory]:
    qs = LicenseCategory.objects.all().order_by("name", "pk")
    if search:
        qs = qs.filter(text_search_q(search, ("name",)))
    return qs


def get_license_category(*, category_id: int) -> LicenseCategory:
    return LicenseCategory.objects.get(pk=category_id)


def list_license_category_options(*, actor: Any = None, q: str | None = None, include_ids: list[int] | None = None) -> QuerySet:
    cond = Q()
    if q:
        cond &= text_search_q(q, ("name",), numbers="prefix")
    if include_ids:
        cond |= Q(pk__in=include_ids)
    return (
        LicenseCategory.objects.filter(cond)
        .annotate(sku=Value(None, output_field=CharField()))
        .values("id", "sku", "name")
        .order_by("name", "id")
    )


# Restrictions
def list_license_restrictions(*, search: str | None = None) -> QuerySet[LicenseRestriction]:
    qs = LicenseRestriction.objects.all().order_by("name", "pk")
    if search:
        qs = qs.filter(text_search_q(search, ("name",)))
    return qs


def get_license_restriction(*, restriction_id: int) -> LicenseRestriction:
    return LicenseRestriction.objects.get(pk=restriction_id)


def list_license_restriction_options(*, actor: Any = None, q: str | None = None, include_ids: list[int] | None = None) -> QuerySet:
    cond = Q()
    if q:
        cond &= text_search_q(q, ("name",), numbers="prefix")
    if include_ids:
        cond |= Q(pk__in=include_ids)
    return (
        LicenseRestriction.objects.filter(cond)
        .annotate(sku=Value(None, output_field=CharField()))
        .values("id", "sku", "name")
        .order_by("name", "id")
    )
