"""Base classes and operation contract helpers for Service Desk API views."""

from typing import Any

from drf_api_contracts import OperationContract

from core.common.api.api_views import AppListAPIView
from core.common.api.command_views import CommandAPIView
from core.common.api.operations import operation as common_operation
from core.service_desk.features.tickets.api.permissions import IsServiceDeskRequester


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
