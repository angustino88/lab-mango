"""Read-only procurement collection queries."""

from dataclasses import dataclass
from datetime import date
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.db.models import (
    BooleanField,
    Case,
    Count,
    DecimalField,
    Exists,
    ExpressionWrapper,
    F,
    OuterRef,
    Q,
    QuerySet,
    Subquery,
    Sum,
    Value,
    When,
)
from django.db.models.functions import Coalesce
from django.utils import timezone

from core.common.queries.text_search import text_search_q
from core.labs.features.procurement.queries.date_ranges import window_q
from core.labs.features.procurement.queries.receiving import with_receiving_progress
from core.labs.features.procurement.queries.visibility import visible_requisitions
from core.labs.models import (
    Department,
    Group,
    Requisition,
    RequisitionCollaborator,
    RequisitionItem,
    RequisitionItemResource,
    RequisitionPriority,
    RequisitionStatus,
    RequisitionTransaction,
    SourcingChannel,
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


# Still waiting for goods: sent or ordered (a submitted company request may already be delivering).
AWAITING_STATUSES = (RequisitionStatus.SUBMITTED, RequisitionStatus.ORDERED)
REQUISITION_ORDERINGS = {
    "-request_date": ("-request_date", "-pk"),
    "request_date": ("request_date", "pk"),
    "needed_by_date": (F("needed_by_date").asc(nulls_last=True), "pk"),
    "-needed_by_date": (F("needed_by_date").desc(nulls_last=True), "-pk"),
    "-updated": ("-modified", "-pk"),
}


def overdue_q(today: date | None = None) -> Q:
    """Late: still awaiting goods after the needed-by date, or a received loan kept past its return date."""
    today = today or timezone.localdate()
    return Q(status__in=AWAITING_STATUSES, needed_by_date__lt=today) | Q(
        sourcing_channel=SourcingChannel.LOAN, status=RequisitionStatus.RECEIVED, loan_return_date__lt=today
    )


def is_requisition_overdue(requisition: Requisition, today: date | None = None) -> bool:
    """Python twin of ``overdue_q`` for one loaded requisition (detail views)."""
    today = today or timezone.localdate()
    if requisition.status in AWAITING_STATUSES and requisition.needed_by_date is not None:
        return requisition.needed_by_date < today
    return bool(
        requisition.sourcing_channel == SourcingChannel.LOAN
        and requisition.status == RequisitionStatus.RECEIVED
        and requisition.loan_return_date is not None
        and requisition.loan_return_date < today
    )


def requisition_number_q(token: str, *, path: str = "pk") -> Q:
    """A token that is a requisition number (RQN-000042 or 42) also matches that requisition."""
    digits = token.upper().removeprefix("RQN-")
    if digits.isdigit() and len(digits) <= 18:
        return Q(**{path: int(digits)})
    return Q(pk__in=[])


def _search_q(term: str) -> Q:
    """Number (RQN-000042 or 42), supplier, company references, notes or any line description.

    Uses the shared matcher (QRY-7, audit E-24): every word must match one of these, and a bare number matches
    whole numbers only.
    """

    def also(token: str) -> Q:
        lines = RequisitionItem.objects.filter(requisition=OuterRef("pk")).filter(
            text_search_q(token, ("description",))
        )
        return Q(Exists(lines)) | requisition_number_q(token)

    return text_search_q(term, ("supplier", "purchase_order_number", "company_request_number", "notes"), also=also)


def _scoped_requisitions(
    *,
    actor,
    shared_with=None,
    search: str = "",
    source_department: int | None = None,
    source_group: int | None = None,
    source_user: int | None = None,
) -> QuerySet[Requisition]:
    requisitions = visible_requisitions(Requisition.objects.all(), actor)
    if source_user is not None:
        requisitions = requisitions.filter(source_user_id=source_user)
    if source_department is not None:
        requisitions = requisitions.filter(source_department_id=source_department)
    if source_group is not None:
        requisitions = requisitions.filter(source_group_id=source_group)
    if shared_with is not None:
        requisitions = requisitions.filter(collaborators__user=shared_with)
    if search.strip():
        requisitions = requisitions.filter(_search_q(search))
    return requisitions


def list_requisitions(
    *,
    actor,
    shared_with=None,
    status: str | None = None,
    search: str = "",
    overdue: bool = False,
    ordering: str = "-request_date",
    source_department: int | None = None,
    source_group: int | None = None,
    source_user: int | None = None,
    request_date_after: date | None = None,
    request_date_before: date | None = None,
    needed_by_date_after: date | None = None,
    needed_by_date_before: date | None = None,
) -> QuerySet[Requisition]:
    """The requisition register, filtered on the server so the page count, tabs and totals agree.

    Only what ``actor`` may see (``visible_requisitions``; ``None`` for an admitted API key). ``shared_with``
    keeps only requisitions the person was invited to collaborate on; ``overdue`` keeps late ones (see
    ``overdue_q``); ``source_department`` / ``source_group`` / ``source_user`` keep internal transfers from that source. Each row
    carries ``item_count`` and ``is_overdue``. ``request_date_after`` / ``request_date_before`` and
    ``needed_by_date_after`` / ``needed_by_date_before`` keep requisitions whose request or needed-by date lies in
    ``[after, before)``; a requisition with no needed-by date is outside any needed-by window.
    """
    requisitions = _scoped_requisitions(
        actor=actor,
        shared_with=shared_with,
        search=search,
        source_department=source_department,
        source_group=source_group,
        source_user=source_user,
    )
    if status:
        requisitions = requisitions.filter(status=status)
    requisitions = requisitions.filter(
        window_q("request_date", request_date_after, request_date_before),
        window_q("needed_by_date", needed_by_date_after, needed_by_date_before),
    )
    late = overdue_q()
    if overdue:
        requisitions = requisitions.filter(late)
    return (
        requisitions.annotate(
            item_count=Count("items", distinct=True),
            is_overdue=ExpressionWrapper(late, output_field=BooleanField()),
        )
        .select_related("source_department", "source_group", "source_user")
        .prefetch_related("items")
        .order_by(*REQUISITION_ORDERINGS.get(ordering, REQUISITION_ORDERINGS["-request_date"]))
    )


@dataclass(frozen=True)
class RequisitionRegisterSummary:
    """Figures over every requisition matching the scope and search (not one page), for the register tabs/KPIs."""

    total_count: int
    status_counts: dict[str, int]
    overdue_count: int
    awaiting_delivery_count: int
    supplier_count: int
    line_count: int
    # currency -> estimated amount (agreed total, else the sum of the lines), cancelled requisitions excluded.
    estimated_totals: dict[str, Decimal]


def summarize_requisitions(
    *,
    actor,
    shared_with=None,
    search: str = "",
    source_department: int | None = None,
    source_group: int | None = None,
    source_user: int | None = None,
    request_date_after: date | None = None,
    request_date_before: date | None = None,
    needed_by_date_after: date | None = None,
    needed_by_date_before: date | None = None,
) -> RequisitionRegisterSummary:
    """Summary over the same scope and ``[after, before)`` date windows as ``list_requisitions``."""
    requisitions = _scoped_requisitions(
        actor=actor,
        shared_with=shared_with,
        search=search,
        source_department=source_department,
        source_group=source_group,
        source_user=source_user,
    ).filter(
        window_q("request_date", request_date_after, request_date_before),
        window_q("needed_by_date", needed_by_date_after, needed_by_date_before),
    )
    status_counts = {
        row["status"]: row["count"]
        for row in requisitions.order_by().values("status").annotate(count=Count("pk", distinct=True))
    }
    lines_value = (
        RequisitionItem.objects.filter(requisition=OuterRef("pk"))
        .order_by()
        .values("requisition")
        .annotate(total=Sum(F("quantity") * F("unit_price")))
        .values("total")
    )
    money = DecimalField(max_digits=16, decimal_places=2)
    estimated = (
        requisitions.exclude(status=RequisitionStatus.CANCELLED)
        .order_by()
        .annotate(
            estimate=Case(
                When(total_amount__gt=0, then=F("total_amount")),
                default=Coalesce(
                    Subquery(lines_value, output_field=money), Value(Decimal("0.00"), output_field=money)
                ),
                output_field=money,
            )
        )
        .values("currency")
        .annotate(total=Sum("estimate"))
    )
    return RequisitionRegisterSummary(
        total_count=sum(status_counts.values()),
        status_counts=status_counts,
        overdue_count=requisitions.filter(overdue_q()).values("pk").distinct().count(),
        awaiting_delivery_count=sum(status_counts.get(value, 0) for value in AWAITING_STATUSES),
        supplier_count=requisitions.exclude(supplier="")
        .order_by()
        .values_list("supplier", flat=True)
        .distinct()
        .count(),
        line_count=RequisitionItem.objects.filter(requisition__in=requisitions.values("pk")).count(),
        estimated_totals={row["currency"]: row["total"] or Decimal("0.00") for row in estimated},
    )


def list_requisition_collaborators(*, requisition_id: int) -> QuerySet[RequisitionCollaborator]:
    # Raises Requisition.DoesNotExist (mapped to 404) when the requisition is missing.
    Requisition.objects.get(pk=requisition_id)
    return (
        RequisitionCollaborator.objects.filter(requisition_id=requisition_id)
        .select_related("user", "invited_by")
        .order_by("user__username", "pk")
    )


def list_collaborator_candidates(*, requisition_id: int, search: str = "", limit: int = 20):
    """Active people who may raise requisitions and could be invited: not the creator, not already invited."""
    requisition = Requisition.objects.only("pk", "creator_id").get(pk=requisition_id)
    candidates = users_with_permission(LabsPermission.PROCUREMENT_REQUEST).exclude(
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
    "SourceUnit",
    "list_source_people",
    "list_source_units",
    "AWAITING_STATUSES",
    "REQUISITION_ORDERINGS",
    "RequisitionRegisterSummary",
    "is_requisition_overdue",
    "overdue_q",
    "summarize_requisitions",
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


@dataclass(frozen=True)
class SourceUnit:
    """An active department an internal transfer can come from, with its active groups."""

    id: int
    name: str
    groups: tuple[tuple[int, str], ...]


def list_source_units() -> list[SourceUnit]:
    """Active departments with their active groups, by name: the choices for a transfer's source unit."""
    groups: dict[int, list[tuple[int, str]]] = {}
    for group_id, name, department_id in (
        Group.objects.filter(active=True, department__isnull=False)
        .order_by("name", "pk")
        .values_list("pk", "name", "department_id")
    ):
        groups.setdefault(department_id, []).append((group_id, name))
    return [
        SourceUnit(id=pk, name=name, groups=tuple(groups.get(pk, ())))
        for pk, name in Department.objects.filter(active=True).order_by("name", "pk").values_list("pk", "name")
    ]


def list_source_people(*, search: str = "", limit: int = 20) -> list:
    """Active Lab Mango users a transfer can come from (at most ``limit`` matches, by name). Returns users.

    A search term is required and email is never matched, so the people directory cannot be listed or probed by
    address (audit E-03).
    """
    term = search.strip()
    if not term:
        return []
    people = (
        get_user_model()
        .objects.filter(is_active=True)
        .filter(
            Q(username__icontains=term)
            | Q(display_name__icontains=term)
            | Q(first_name__icontains=term)
            | Q(last_name__icontains=term)
        )
    )
    return list(people.order_by("display_name", "username")[:limit])
