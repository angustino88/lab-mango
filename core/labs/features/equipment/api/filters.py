"""HTTP filtering backends for equipment list endpoints."""

from django.core.exceptions import FieldError
from rest_framework.filters import BaseFilterBackend

from core.common.queries.text_search import text_search_q


class CustomSearchFilter(BaseFilterBackend):
    """Apply the shared free-text search across fields declared by the view."""

    search_param = "search"

    def filter_queryset(self, request, queryset, view):
        search_term = request.query_params.get(self.search_param, "").strip()
        if not search_term:
            return queryset

        fields = tuple(getattr(view, "text_search_fields", ()))
        if not fields:
            return queryset
        query = text_search_q(search_term, fields)

        try:
            return queryset.filter(query).distinct()
        except FieldError as exc:
            raise ValueError(f"Invalid search field configured on {view.__class__.__name__}") from exc
