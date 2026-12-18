"""Old relation filter names that keep working for one release (CMP-3, VER-3).

Equipment audit A-11 renamed the relation filters to ``category_id``, ``kind_id``, ``type_id`` and
``manufacturer_id`` (NAM-6). The old names are still accepted until ``SUNSET``: the view rewrites them
to the new names before validation and marks the response with ``Deprecation`` and ``Sunset``. A request
that sends both spellings of one filter keeps the old key, which then fails as an unknown parameter, so
nothing is silently dropped. Delete this module and its uses after the sunset date.
"""

from collections.abc import Mapping
from dataclasses import replace
from types import MappingProxyType
from typing import Any

from drf_api_contracts import OperationContract
from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import OpenApiParameter

RELATION_FILTER_ALIASES: Mapping[str, str] = MappingProxyType(
    {"category": "category_id", "kind": "kind_id", "type": "type_id", "manufacturer": "manufacturer_id"}
)
CATEGORY_ALIAS: Mapping[str, str] = MappingProxyType({"category": "category_id"})
# Facet ``dimension`` values took the same names.
DIMENSION_ALIASES: Mapping[str, str] = RELATION_FILTER_ALIASES
# 2026-12-18, the day the new names shipped, as an RFC 9745 timestamp.
DEPRECATION = "@1797552000"
SUNSET = "Wed, 30 Jun 2027 00:00:00 GMT"


def rewrite_deprecated_query(
    request: Any, aliases: Mapping[str, str], dimension_aliases: Mapping[str, str] | None = None
) -> bool:
    """Rename deprecated keys (and ``dimension`` values) in ``request.GET``; return whether any was used."""
    query = request.GET
    renamed = [old for old, new in aliases.items() if old in query and new not in query]
    dimension = query.get("dimension")
    new_dimension = (dimension_aliases or {}).get(dimension or "") if len(query.getlist("dimension")) == 1 else None
    if not renamed and new_dimension is None:
        return False
    rewritten = query.copy()
    for old in renamed:
        rewritten.setlist(aliases[old], rewritten.pop(old))
    if new_dimension is not None:
        rewritten.setlist("dimension", [new_dimension])
    rewritten._mutable = False
    request.GET = rewritten
    request.META["QUERY_STRING"] = rewritten.urlencode()
    return True


class DeprecatedQueryAliasMixin:
    """Accept ``deprecated_query_aliases`` (and ``deprecated_dimension_aliases``) for one release."""

    deprecated_query_aliases: Mapping[str, str] = MappingProxyType({})
    deprecated_dimension_aliases: Mapping[str, str] | None = None

    async def async_dispatch(self, request: Any, *args: Any, **kwargs: Any) -> Any:
        used = rewrite_deprecated_query(request, self.deprecated_query_aliases, self.deprecated_dimension_aliases)
        response = await super().async_dispatch(request, *args, **kwargs)  # type: ignore[misc]
        if used and response is not None and hasattr(response, "__setitem__"):
            response["Deprecation"] = DEPRECATION
            response["Sunset"] = SUNSET
        return response


def with_deprecated_query_parameters(
    contract: OperationContract,
    aliases: Mapping[str, str],
    parameter_type: OpenApiTypes = OpenApiTypes.STR,
) -> OperationContract:
    """Document the old names as ``deprecated: true`` query parameters on ``contract``.

    ``parameter_type`` keeps the type the old name had: a comma list on the collection
    filters, a single integer on reference-data and the status summary.
    """
    parameters = [
        OpenApiParameter(
            name=old,
            type=parameter_type,
            location=OpenApiParameter.QUERY,
            required=False,
            deprecated=True,
            description=f"Deprecated: use `{new}`. Accepted until {SUNSET}.",
        )
        for old, new in aliases.items()
    ]
    return replace(contract, parameters=(*contract.parameters, *parameters))


__all__ = (
    "CATEGORY_ALIAS",
    "DEPRECATION",
    "DIMENSION_ALIASES",
    "RELATION_FILTER_ALIASES",
    "SUNSET",
    "DeprecatedQueryAliasMixin",
    "rewrite_deprecated_query",
    "with_deprecated_query_parameters",
)
