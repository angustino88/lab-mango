"""Application write commands for laboratory analytics."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from typing import Any

from django.db import IntegrityError, transaction
from django.utils import timezone

from core.common.db.transactions import constraint_name
from core.labs.models import (
    AnalyticsSource,
    LaboratoryVisitEvent,
    StorageQuotaMeasurement,
)

_STORAGE_IDENTITY_CONSTRAINT = "labs_storage_measurement_identity_uniq"


@dataclass(frozen=True)
class RecordStorageQuotaInput:
    """Input parameters for capturing storage quota measurements."""

    account_identifier: str
    used_gibibytes: Decimal
    quota_gibibytes: Decimal
    computer_identifier: str = ""
    account_display_name: str = ""
    source: str = AnalyticsSource.COLLECTOR
    source_account_identifier: str = ""
    measured_at: datetime | None = None


@dataclass(frozen=True, slots=True)
class StorageQuotaMeasurementItem:
    """One account's storage measurement within an agent batch."""

    account_identifier: str
    used_gibibytes: Decimal
    quota_gibibytes: Decimal
    account_display_name: str = ""
    source_account_identifier: str = ""


@dataclass(frozen=True, slots=True)
class RecordStorageQuotaBatchInput:
    """Batch of storage quota measurements captured by a computer agent at one timestamp."""

    computer_identifier: str
    measured_at: datetime
    measurements: tuple[StorageQuotaMeasurementItem, ...]
    source: str = AnalyticsSource.COLLECTOR


@dataclass(frozen=True, slots=True)
class StorageQuotaBatchResult:
    """Outcome of recording an agent storage quota batch."""

    recorded: int
    duplicates: int
    measured_at: datetime


@dataclass(frozen=True)
class RecordFacilityVisitInput:
    """Input parameters for recording a laboratory access visit event."""

    facility_identifier: str = ""
    occurred_at: datetime | None = None
    source: str = AnalyticsSource.APPLICATION
    external_reference: str = ""


@transaction.atomic
def record_storage_quota_measurement(
    input_data: RecordStorageQuotaInput,
    *,
    actor: Any = None,
) -> StorageQuotaMeasurement:
    """Record a point-in-time storage quota measurement."""
    measurement = StorageQuotaMeasurement.objects.create(
        measured_at=input_data.measured_at or timezone.now(),
        account_identifier=input_data.account_identifier,
        account_display_name=input_data.account_display_name,
        computer_identifier=input_data.computer_identifier,
        used_gibibytes=input_data.used_gibibytes,
        quota_gibibytes=input_data.quota_gibibytes,
        source=input_data.source or AnalyticsSource.COLLECTOR,
        source_account_identifier=input_data.source_account_identifier,
    )
    return measurement


@transaction.atomic
def record_storage_quota_batch(
    input_data: RecordStorageQuotaBatchInput,
    *,
    actor: Any = None,
) -> StorageQuotaBatchResult:
    """Idempotently record a batch of storage quota measurements for one computer and timestamp.

    Race guard and idempotency: PostgreSQL unique constraint ``labs_storage_measurement_identity_uniq``
    on ``(computer_identifier, account_identifier, measured_at, source)``; each insert runs inside a
    savepoint so a duplicate or concurrent retry is counted as a duplicate without aborting the batch.
    """
    source = input_data.source or AnalyticsSource.COLLECTOR
    recorded = 0
    duplicates = 0
    for item in input_data.measurements:
        try:
            with transaction.atomic():
                StorageQuotaMeasurement.objects.create(
                    measured_at=input_data.measured_at,
                    account_identifier=item.account_identifier.strip(),
                    account_display_name=item.account_display_name.strip(),
                    computer_identifier=input_data.computer_identifier.strip(),
                    used_gibibytes=item.used_gibibytes,
                    quota_gibibytes=item.quota_gibibytes,
                    source=source,
                    source_account_identifier=item.source_account_identifier.strip(),
                )
            recorded += 1
        except IntegrityError as error:
            if constraint_name(error) != _STORAGE_IDENTITY_CONSTRAINT:
                raise
            duplicates += 1
    return StorageQuotaBatchResult(
        recorded=recorded,
        duplicates=duplicates,
        measured_at=input_data.measured_at,
    )


@transaction.atomic
def record_facility_visit(
    input_data: RecordFacilityVisitInput,
    *,
    actor: Any = None,
) -> LaboratoryVisitEvent:
    """Record a physical or remote laboratory access visit event."""
    visitor = actor if getattr(actor, "is_authenticated", False) else None
    event = LaboratoryVisitEvent.objects.create(
        occurred_at=input_data.occurred_at or timezone.now(),
        source=input_data.source or AnalyticsSource.APPLICATION,
        external_reference=input_data.external_reference or "",
        visitor=visitor,
        facility_identifier=input_data.facility_identifier or "",
    )
    return event


__all__ = [
    "RecordFacilityVisitInput",
    "RecordStorageQuotaBatchInput",
    "RecordStorageQuotaInput",
    "StorageQuotaBatchResult",
    "StorageQuotaMeasurementItem",
    "record_facility_visit",
    "record_storage_quota_batch",
    "record_storage_quota_measurement",
]
