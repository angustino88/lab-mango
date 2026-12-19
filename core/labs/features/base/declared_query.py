"""Refuse query parameters an operation does not declare, and blank filter values (procurement and expense audit
E-21, E-22).

Every operation, reads and writes alike, takes only the query parameters its contract documents (plus ``page`` and
``page_size`` on paged lists). A blank value is refused unless the field allows it, instead of being skipped as
if it were absent. The check runs after authentication and permissions, so 401 and 403 still come first.
"""

from typing import Any

from core.common.domain.errors import DetailMessage, InvalidQuery

_PAGE_PARAMS = frozenset({"page", "page_size"})


class DeclaredQueryMixin:
    def initial(self, request: Any, *args: Any, **kwargs: Any) -> None:
        super().initial(request, *args, **kwargs)
        method = (request.method or "").lower()
        if method in ("options", "head"):
            return
        contract = getattr(type(self), f"{method}_contract", None)
        if contract is None:
            return
        query = contract.query
        serializer = query() if isinstance(query, type) else query
        fields = dict(getattr(serializer, "fields", {}) or {})
        allowed = set(fields)
        if contract.responses.success.is_paginated:
            allowed |= _PAGE_PARAMS
        params = request.query_params
        problems: dict[str, DetailMessage] = {}
        for key in sorted(set(params.keys()) - allowed):
            problems[key] = DetailMessage("Unknown query parameter.", "invalid_query")
        for key in sorted(set(params.keys()) & set(fields)):
            field = fields[key]
            if "" in params.getlist(key) and not getattr(field, "allow_blank", False):
                problems[key] = DetailMessage("This parameter may not be blank.", "blank")
        if problems:
            raise InvalidQuery(details=problems)


__all__ = ["DeclaredQueryMixin"]
