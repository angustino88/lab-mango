"""Stable business errors of the maintenance feature."""

from core.common.domain.errors import Conflict


class ServiceRecordExists(Conflict):
    """The same service (resource, kind, ``performed_at``) is already recorded (``service_record_unique_event``).

    One ``details`` entry, field ``service_records.<id>``, names the existing record; nothing was written.
    """

    code = "service_record_exists"
    default_message = "This service is already recorded for this resource at this time."


class CertificateAlreadyAttached(Conflict):
    """The record already has a certificate; it is kept (phase A has no replace or delete)."""

    code = "service_record_certificate_exists"
    default_message = "This service record already has a certificate."


__all__ = ["CertificateAlreadyAttached", "ServiceRecordExists"]
