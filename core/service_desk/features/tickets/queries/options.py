"""Options selectors strictly conforming to the system /options standard (ADR 002)."""

from typing import Any

from django.contrib.auth import get_user_model
from django.db.models import CharField, F, Q, Value
from django.db.models.functions import Coalesce, NullIf

from core.common.queries.text_search import text_search_q
from core.service_desk.models.category import TicketCategory
from core.service_desk.models.label import TicketLabel
from core.service_desk.models.priority import TicketPriority
from core.service_desk.models.status import TicketStatus
from core.service_desk.models.team import ServiceDeskTeam
from core.users.public import LabsPermission, users_with_permission


def get_category_options(
    *, actor: Any = None, q: str | None = None, search: str | None = None, include_ids: list[int] | None = None
) -> list[dict[str, Any]]:
    """Return active categories formatted as {id, sku, name}."""
    search_term = q or search
    cond = Q(is_active=True)
    if search_term:
        cond &= text_search_q(search_term, ("name",), numbers="prefix")
    if include_ids:
        cond |= Q(pk__in=include_ids)
    return list(
        TicketCategory.objects.filter(cond).annotate(sku=F("code")).values("id", "sku", "name").order_by("name", "id")
    )


def get_priority_options(
    *, actor: Any = None, q: str | None = None, search: str | None = None, include_ids: list[int] | None = None
) -> list[dict[str, Any]]:
    """Return active priorities formatted as {id, sku, name} with sku=NULLIF(code, '')."""
    search_term = q or search
    cond = Q(is_active=True)
    if search_term:
        cond &= text_search_q(search_term, ("name",), numbers="prefix")
    if include_ids:
        cond |= Q(pk__in=include_ids)
    return list(
        TicketPriority.objects.filter(cond)
        .annotate(sku=NullIf(F("code"), Value("")))
        .values("id", "sku", "name")
        .order_by("name", "id")
    )


def get_status_options(
    *,
    actor: Any = None,
    q: str | None = None,
    search: str | None = None,
    system_state: str | None = None,
    include_ids: list[int] | None = None,
) -> list[dict[str, Any]]:
    """Return active statuses formatted as {id, sku, name} with sku=null."""
    search_term = q or search
    cond = Q(is_active=True)
    if system_state:
        cond &= Q(system_state=system_state)
    if search_term:
        cond &= text_search_q(search_term, ("name",), numbers="prefix")
    if include_ids:
        cond |= Q(pk__in=include_ids)
    return list(
        TicketStatus.objects.filter(cond)
        .annotate(sku=Value(None, output_field=CharField()))
        .values("id", "sku", "name")
        .order_by("name", "id")
    )


def get_team_options(
    *, actor: Any = None, q: str | None = None, search: str | None = None, include_ids: list[int] | None = None
) -> list[dict[str, Any]]:
    """Return active teams formatted as {id, sku, name}."""
    search_term = q or search
    cond = Q(is_active=True)
    if search_term:
        cond &= text_search_q(search_term, ("name",), numbers="prefix")
    if include_ids:
        cond |= Q(pk__in=include_ids)
    return list(
        ServiceDeskTeam.objects.filter(cond).annotate(sku=F("code")).values("id", "sku", "name").order_by("name", "id")
    )


def get_label_options(
    *, actor: Any = None, q: str | None = None, search: str | None = None, include_ids: list[int] | None = None
) -> list[dict[str, Any]]:
    """Return labels formatted as {id, sku, name} with sku=null."""
    search_term = q or search
    cond = Q()
    if search_term:
        cond &= text_search_q(search_term, ("name",), numbers="prefix")
    if include_ids:
        cond |= Q(pk__in=include_ids)
    return list(
        TicketLabel.objects.filter(cond)
        .annotate(sku=Value(None, output_field=CharField()))
        .values("id", "sku", "name")
        .order_by("name", "id")
    )


def get_service_desk_people_options(
    *, q: str | None = None, include_ids: list[int] | None = None, is_assignee: bool = False
):
    """Return minimal active-user references for the service desk."""
    users = (
        users_with_permission(LabsPermission.SERVICE_DESK_HANDLE)
        if is_assignee
        else get_user_model().objects.filter(is_active=True)
    )
    people = users.alias(
        option_name=Coalesce(NullIf("display_name", Value("")), NullIf("name", Value("")), "username"),
    )
    match = text_search_q(q, ("option_name", "username"), numbers="prefix") if q else Q(pk__in=[])
    if include_ids:
        match |= Q(pk__in=include_ids)
    return (
        people.filter(match)
        .values("id")
        .annotate(sku=Value(None, output_field=CharField()), name=F("option_name"))
        .order_by("name", "id")
    )
