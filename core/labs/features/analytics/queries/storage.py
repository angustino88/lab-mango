"""Read-only queries for computing asset storage capacity and utilization."""
from __future__ import annotations

from datetime import datetime
from typing import Any

from django.db.models import F
from django.utils import timezone

from core.labs.models import StorageQuotaMeasurement

from ..exceptions import AnalyticsValidationError


def list_storage_quota_measurements(
    *,
    log_date: datetime | None = None,
    top_n: int | None = None,
) -> list[dict[str, Any]]:
    """Retrieve storage quota measurements with calculated utilization metrics.

    ``log_date`` selects one day in the lab (``TIME_ZONE``); without an offset it is lab time already.
    """
    queryset = StorageQuotaMeasurement.objects.all()
    if log_date:
        try:
            day = timezone.localdate(log_date) if timezone.is_aware(log_date) else log_date.date()
        except OverflowError as error:  # the first or last hours of the datetime range have no lab day
            raise AnalyticsValidationError("log_date must be representable in the lab's time zone.") from error
        queryset = queryset.filter(measured_at__date=day)

    # Highest utilization first, so a top-N cut keeps the fullest accounts rather than the latest rows.
    measurements = sorted(queryset, key=lambda item: (-float(item.utilization_percent), -item.pk))
    if top_n is not None and top_n > 0:
        measurements = measurements[:top_n]

    results = []
    for item in measurements:
        results.append({
            "username": item.account_identifier,
            "account_identifier": item.account_identifier,
            "account_display_name": item.account_display_name,
            "computer_identifier": item.computer_identifier,
            "used": float(item.used_gibibytes),
            "used_gibibytes": float(item.used_gibibytes),
            "quota": float(item.quota_gibibytes),
            "quota_gibibytes": float(item.quota_gibibytes),
            "utilization_percent": float(item.utilization_percent),
            "measured_at": item.measured_at,
        })
    return results


def get_exceeded_storage_quotas() -> list[StorageQuotaMeasurement]:
    """Retrieve storage measurements exceeding allocation quota."""
    return list(
        StorageQuotaMeasurement.objects.filter(
            quota_gibibytes__gt=0,
            used_gibibytes__gt=F("quota_gibibytes"),
        )
    )


__all__ = [
    "get_exceeded_storage_quotas",
    "list_storage_quota_measurements",
]
