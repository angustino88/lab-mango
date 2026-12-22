"""Read selectors for request templates, checklist items and saved views."""

from typing import Any

from django.db.models import Exists, OuterRef, QuerySet

from core.service_desk.exceptions import RecordNotFoundError
from core.service_desk.models.request_template import RequestTemplate
from core.service_desk.models.saved_view import TicketSavedView


def list_request_templates() -> QuerySet[RequestTemplate]:
    """Requests a user can file, in menu order."""
    approvers = RequestTemplate.approvers.through.objects.filter(requesttemplate_id=OuterRef("pk"))
    return (
        RequestTemplate.objects.select_related("category")
        .annotate(is_approval_required=Exists(approvers))
        .filter(is_active=True)
        .order_by("sort_order", "name", "id")
    )


def list_saved_views(*, viewer: Any) -> QuerySet[TicketSavedView]:
    return TicketSavedView.objects.filter(user=viewer).order_by("name", "id")


def get_saved_view(view_id: int, *, viewer: Any) -> TicketSavedView:
    view = list_saved_views(viewer=viewer).filter(pk=view_id).first()
    if view is None:
        raise RecordNotFoundError(f"Saved view {view_id} not found.")
    return view
