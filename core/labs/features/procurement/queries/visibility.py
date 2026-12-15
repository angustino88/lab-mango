"""Which requisitions a person may see (the read side of ``application.collaboration.requisition_access``).

Every list of requisitions, or of things belonging to them (receipts, outstanding lines, summaries), filters
through ``visible_requisitions`` so no screen shows more than the requisition itself would.
"""

from django.db.models import Exists, OuterRef, Q

from core.labs.features.procurement.exceptions import RequisitionNotFound
from core.labs.models import Requisition, RequisitionApproval, RequisitionCollaborator, RequisitionStatus
from core.users.public import LabsPermission, has_permission


def requisition_visibility_q(actor, *, prefix: str = "") -> Q | None:
    """Filter for the requisitions ``actor`` may see; ``None`` means every requisition.

    ``prefix`` is the path to the requisition from the filtered model (e.g. ``"requisition__"``). ``actor=None``
    (an API key the endpoint already admitted) sees everything, as machine reads did before.
    """
    if actor is None:
        return None
    if not getattr(actor, "pk", None) or not actor.is_active:
        return Q(pk__in=[])
    if actor.is_superuser or has_permission(actor, LabsPermission.PROCUREMENT_VIEW_ALL):
        return None
    pk = f"{prefix}pk" if prefix else "pk"
    shared = RequisitionCollaborator.objects.filter(requisition_id=OuterRef(pk), user_id=actor.pk)
    asked = RequisitionApproval.objects.filter(requisition_id=OuterRef(pk), approvers=actor.pk)
    visible = Q(**{f"{prefix}creator_id": actor.pk, f"{prefix}creator__is_active": True}) | Q(Exists(shared))
    visible |= Q(Exists(asked))
    if has_permission(actor, LabsPermission.PROCUREMENT_RECEIVE):
        visible |= ~Q(**{f"{prefix}status": RequisitionStatus.DRAFT})
    return visible


def visible_requisitions(queryset, actor, *, prefix: str = ""):
    """``queryset`` narrowed to what ``actor`` may see (see ``requisition_visibility_q``)."""
    visible = requisition_visibility_q(actor, prefix=prefix)
    return queryset if visible is None else queryset.filter(visible)


def requisition_for_access(*, requisition_id: int | None = None, requisition_item_id: int | None = None):
    """The requisition a URL points at (directly or through one of its lines), for the access check."""
    requisitions = Requisition.objects.select_related("creator")
    if requisition_id is not None:
        requisitions = requisitions.filter(pk=requisition_id)
    elif requisition_item_id is not None:
        requisitions = requisitions.filter(items__pk=requisition_item_id)
    else:
        raise RequisitionNotFound("Requisition not found.")
    requisition = requisitions.first()
    if requisition is None:
        raise RequisitionNotFound("Requisition not found.")
    return requisition


__all__ = ["requisition_for_access", "requisition_visibility_q", "visible_requisitions"]
