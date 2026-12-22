"""Base classes and operation contract helpers for Service Desk API views."""

from typing import Any

from drf_api_contracts import OperationContract
from rest_framework.request import Request

from core.common.api.api_views import AppListAPIView
from core.common.api.command_views import CommandAPIView
from core.common.api.operations import operation as common_operation
from core.common.domain.errors import BadRequest, DetailMessage
from core.service_desk.features.tickets.api.permissions import IsServiceDeskRequester

_BODYLESS_METHODS = frozenset({"GET", "HEAD", "DELETE"})


def operation(
    name: str = "", payload: Any = None, *, query: Any = None, many: bool = False, **kwargs: Any
) -> OperationContract:
    """Service Desk contract: documents 403, and a list is paginated only when it has a query serializer."""
    kwargs.setdefault("forbidden", True)
    return common_operation(name, payload, query=query, many=many, paginated=many and query is not None, **kwargs)


class ServiceDeskAPIView(AppListAPIView, CommandAPIView):
    """Base API view for Service Desk endpoints.

    Domain errors propagate to the global mapper; this class only declares access and schema tags.
    """

    permission_classes = [IsServiceDeskRequester]
    schema_tags = ("Service Desk",)

    def initial(self, request: Request, *args: Any, **kwargs: Any) -> None:
        super().initial(request, *args, **kwargs)
        self._refuse_unexpected_body(request)

    def _refuse_unexpected_body(self, request: Request) -> None:
        """``GET`` and ``DELETE`` take their target from the path and carry no body (MTH-1, audit F09)."""
        if request.method not in _BODYLESS_METHODS:
            return
        handler_method = "get" if request.method == "HEAD" else request.method.lower()
        if getattr(self, f"handle_{handler_method}", None) is None:
            return  # a method this view does not implement answers 405 first
        try:
            length = int(request.META.get("CONTENT_LENGTH") or 0)
        except ValueError:
            length = 0
        if length > 0 or request.META.get("HTTP_TRANSFER_ENCODING"):
            raise BadRequest(
                f"A {request.method} request carries no body.",
                code="unexpected_body",
                details={"$": DetailMessage("Send the target in the path.", "unexpected_body")},
            )
