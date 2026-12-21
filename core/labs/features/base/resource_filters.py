"""Shared collection contract for ResourceModel descendants, not model methods.

Only inherited identity/ownership/timestamp fields belong here. Concrete resource
features supply their own status choices, annotation paths and extra filters.
"""

from collections.abc import Mapping, Sequence
from typing import Any

from rest_framework import serializers

from core.common.api.filtering import Filter, FilterSpec, PositiveIDField, QueryDateTimeField


def resource_filter_spec(
    filters: Sequence[Filter] = (),
    *,
    search_fields: Sequence[str] = ("sku", "name"),
    status_choices: Any = None,
    status_lookup: str = "current_status",
    distinct: bool = False,
    extra_ordering: Mapping[str, str] | None = None,
) -> FilterSpec:
    """Specialize the general FilterSpec with ResourceModel's shared fields.

    Concrete features append explicit filters, supply their own status enum and may add ordering keys for
    annotations their list queryset always carries.
    Non-resource collections use FilterSpec directly, not this factory.
    """
    common = [
        Filter("id", PositiveIDField(), "pk", "reference", multiple=True),
        Filter("owner_id", PositiveIDField(), "owner_id", "reference", multiple=True),
        Filter("group_id", PositiveIDField(), "group_id", "reference", multiple=True),
        Filter(
            "created_at_gte",
            QueryDateTimeField(required=False, help_text="Created at or after this instant (included)."),
            "created__gte",
            "datetime",
        ),
        Filter(
            "created_at_lt",
            QueryDateTimeField(required=False, help_text="Created before this instant (excluded)."),
            "created__lt",
            "datetime",
        ),
    ]
    if status_choices is not None:
        common.append(
            Filter("status", serializers.ChoiceField(choices=status_choices), status_lookup, "enum", multiple=True)
        )
    return FilterSpec(
        [*common, *filters],
        search_fields=search_fields,
        ordering={"sku": "sku", "name": "name", "created_at": "created", "id": "pk", **(extra_ordering or {})},
        ranges=(("created_at_gte", "created_at_lt"),),
        search_distinct=distinct,
    )
