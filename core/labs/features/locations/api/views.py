"""HTTP behavior shared by the room and station transport adapters."""

from collections.abc import Callable
from typing import Any

from django.db import models, transaction
from rest_framework.response import Response

from core.common.api.api_views import AppListAPIView
from core.common.api.strict_json import StrictObjectJSONParser
from core.common.cache import compute_strong_etag, etag_matches
from core.labs.features.base import CommandAPIView
from core.labs.features.base.idempotency import idempotent_create


class _LocationJSONParser(StrictObjectJSONParser):
    """Room floor plans carry up to 10,000 tiles plus walls, so location writes allow 2 MiB of JSON."""

    max_body_bytes = 2 * 1024 * 1024


class LocationAPIView(AppListAPIView, CommandAPIView):
    """Room and station writes take one strict JSON object (SAF-3, HDR-1); image uploads keep their own parsers."""

    schema_tags = ("Locations",)
    parser_classes = [_LocationJSONParser]

    def _versioned(
        self, model: type[models.Model], lookup: dict[str, Any], respond: Callable[[], Response]
    ) -> Response:
        """CON-1: answer with the row's ETag, and refuse a write whose optional If-Match is not the current one.

        The ETag is derived from the row's ``modified`` time, which every save of the row moves. The write runs in
        the same transaction as the check, under the row lock, so a concurrent change cannot slip in between.
        """
        if_match = self.request.headers.get("If-Match")
        with transaction.atomic():
            if if_match is not None and self.request.method != "GET":
                current = model._default_manager.select_for_update().get(**lookup)
                if not etag_matches(if_match, _row_etag(current)):
                    return self.respond_problem(
                        "precondition_failed",
                        code="precondition_failed",
                        detail="The resource changed since you read it. Read it again and retry.",
                    )
            response = respond()
            if response.status_code < 300 and response.status_code != 204:
                row = model._default_manager.filter(**lookup).only("pk", "modified").first()
                if row is not None:
                    response["ETag"] = _row_etag(row)
        return response

    def _idempotent(self, create: Callable[[], Response]) -> Response:
        """WRT-8: an optional ``Idempotency-Key`` makes a retried create return the first answer."""
        return idempotent_create(self.request, create)


def _row_etag(row: models.Model) -> str:
    return compute_strong_etag({"model": row._meta.label_lower, "id": row.pk, "modified": getattr(row, "modified")})


__all__ = ["LocationAPIView"]
