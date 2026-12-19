"""Lines still awaiting delivery across every requisition (Receiving: "Awaiting delivery")."""

from datetime import date

from django.db.models import F, IntegerField, QuerySet
from django.db.models.expressions import ExpressionWrapper
from django.utils import timezone

from core.common.queries.text_search import text_search_q
from core.labs.features.procurement.queries.date_ranges import window_q
from core.labs.features.procurement.queries.receiving import with_receiving_progress
from core.labs.features.procurement.queries.selectors import AWAITING_STATUSES, requisition_number_q
from core.labs.features.procurement.queries.visibility import visible_requisitions, with_receive_access
from core.labs.models import RequisitionItem


def list_outstanding_lines(
    *,
    actor,
    search: str = "",
    overdue: bool = False,
    requisition_id: int | None = None,
    receivable: bool = False,
    needed_by_date_after: date | None = None,
    needed_by_date_before: date | None = None,
) -> QuerySet[RequisitionItem]:
    """Lines of sent or ordered requisitions with units still expected, earliest needed-by date first.

    ``quantity_outstanding`` = ordered - accepted - closed. ``search`` matches the requisition number, supplier,
    company references or the line description; ``overdue`` keeps lines whose requisition is past its needed-by
    date; ``needed_by_date_after`` / ``needed_by_date_before`` keep lines whose requisition's needed-by date lies in
    ``[after, before)`` (a requisition with no needed-by date is outside any window). Only lines of requisitions ``actor`` may see; each row says whether ``actor`` may receive it
    (``can_receive``), and ``receivable`` keeps only those.
    """
    lines = with_receiving_progress(
        visible_requisitions(
            RequisitionItem.objects.filter(requisition__status__in=AWAITING_STATUSES), actor, prefix="requisition__"
        ).select_related("requisition", "priority")
    ).annotate(
        quantity_outstanding=ExpressionWrapper(
            F("quantity") - F("quantity_closed") - F("quantity_accepted"), output_field=IntegerField()
        )
    )
    lines = with_receive_access(
        lines.filter(quantity_outstanding__gt=0), actor, prefix="requisition__", only_receivable=receivable
    )
    if requisition_id is not None:
        lines = lines.filter(requisition_id=requisition_id)
    if overdue:
        lines = lines.filter(requisition__needed_by_date__lt=timezone.localdate())
    lines = lines.filter(window_q("requisition__needed_by_date", needed_by_date_after, needed_by_date_before))
    # The shared matcher (QRY-7, audit E-24); a requisition number also finds its lines.
    lines = lines.filter(
        text_search_q(
            search,
            (
                "description",
                "requisition__supplier",
                "requisition__purchase_order_number",
                "requisition__company_request_number",
            ),
            also=lambda token: requisition_number_q(token, path="requisition_id"),
        )
    )
    return lines.order_by(F("requisition__needed_by_date").asc(nulls_last=True), "requisition_id", "pk")


__all__ = ["list_outstanding_lines"]
