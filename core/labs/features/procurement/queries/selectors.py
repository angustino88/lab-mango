"""Read-only procurement collection queries."""

from django.db.models import Count, Q, QuerySet

from core.labs.features.procurement.queries.receiving import with_receiving_progress
from core.labs.models import (
    Requisition,
    RequisitionCollaborator,
    RequisitionItem,
    RequisitionItemResource,
    RequisitionPriority,
    RequisitionTransaction,
)
from core.users.public import LabsPermission, users_with_permission


def get_requisition(*, requisition_id: int) -> Requisition:
    return Requisition.objects.annotate(item_count=Count("items")).filter(pk=requisition_id).get()


def get_requisition_item(*, requisition_id: int, item_id: int) -> RequisitionItem:
    return (
        with_receiving_progress(RequisitionItem.objects.select_related("priority", "requisition"))
        .filter(requisition_id=requisition_id, pk=item_id)
        .get()
    )


def list_requisition_priorities(*, include_inactive: bool = False) -> QuerySet[RequisitionPriority]:
    priorities = RequisitionPriority.objects.all()
    if not include_inactive:
        priorities = priorities.filter(is_active=True)
    return priorities.order_by("-rank", "id")


def list_requisitions(*, shared_with=None) -> QuerySet[Requisition]:
    """All requisitions, or with ``shared_with`` only those the person was invited to collaborate on."""
    requisitions = Requisition.objects.all()
    if shared_with is not None:
        requisitions = requisitions.filter(collaborators__user=shared_with)
    return requisitions.annotate(item_count=Count("items")).prefetch_related("items").order_by("-request_date", "-pk")


def list_requisition_collaborators(*, requisition_id: int) -> QuerySet[RequisitionCollaborator]:
    # Raises Requisition.DoesNotExist (mapped to 404) when the requisition is missing.
    Requisition.objects.get(pk=requisition_id)
    return (
        RequisitionCollaborator.objects.filter(requisition_id=requisition_id)
        .select_related("user", "invited_by")
        .order_by("user__username", "pk")
    )


def list_collaborator_candidates(*, requisition_id: int, search: str = "", limit: int = 20):
    """Active coordinators and administrators who could be invited: not the creator, not already invited."""
    requisition = Requisition.objects.only("pk", "creator_id").get(pk=requisition_id)
    candidates = users_with_permission(LabsPermission.FINANCE_MANAGE).exclude(
        pk__in=RequisitionCollaborator.objects.filter(requisition_id=requisition_id).values("user_id")
    )
    if requisition.creator_id is not None:
        candidates = candidates.exclude(pk=requisition.creator_id)
    term = search.strip()
    if term:
        candidates = candidates.filter(
            Q(username__icontains=term)
            | Q(display_name__icontains=term)
            | Q(first_name__icontains=term)
            | Q(last_name__icontains=term)
            | Q(email__icontains=term)
        )
    return list(candidates.order_by("username")[:limit])


def list_requisition_items(*, requisition_id: int) -> QuerySet[RequisitionItem]:
    # Raises Requisition.DoesNotExist (mapped to 404) when the parent requisition is missing.
    Requisition.objects.get(pk=requisition_id)
    return with_receiving_progress(
        RequisitionItem.objects.filter(requisition_id=requisition_id).select_related("priority", "requisition")
    ).order_by("pk")


def list_requisition_item_resources(*, requisition_item_id: int) -> QuerySet[RequisitionItemResource]:
    RequisitionItem.objects.get(pk=requisition_item_id)
    return (
        RequisitionItemResource.objects.filter(requisition_item_id=requisition_item_id)
        .select_related("resource_type", "requisition_item__requisition")
        .prefetch_related("resource")
        .order_by("pk")
    )


def list_requisition_transactions(*, requisition_id: int) -> QuerySet[RequisitionTransaction]:
    Requisition.objects.get(pk=requisition_id)
    return RequisitionTransaction.objects.filter(requisition_id=requisition_id).order_by("-settled_at", "-pk")


__all__ = [
    "get_requisition",
    "list_collaborator_candidates",
    "list_requisition_collaborators",
    "get_requisition_item",
    "list_requisition_priorities",
    "list_requisition_item_resources",
    "list_requisition_items",
    "list_requisition_transactions",
    "list_requisitions",
]
