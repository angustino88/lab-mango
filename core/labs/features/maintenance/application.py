"""Maintenance commands: record a service event and attach its certificate.

Race guards: the ``service_record_unique_event`` constraint (resource, kind, ``performed_at``) makes a repeated or
concurrent create meet the first row, mapped to ``ServiceRecordExists``. Attaching a certificate locks the record row;
a second attach meets ``CertificateAlreadyAttached``. Certificate files are written to storage before any transaction
and deleted again when the write is refused, so no database lock is held during a storage call.
"""

import os
import uuid
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any

from django.core.exceptions import ObjectDoesNotExist, ValidationError
from django.core.files.storage import default_storage
from django.db import IntegrityError, transaction
from django.utils import timezone

from core.common.domain.errors import DetailMessage
from core.labs.models import ResourceServiceRecord

from .exceptions import CertificateAlreadyAttached, ServiceRecordExists
from .queries import RESOURCE_MODELS, get_resource

NOTES_MAX_LENGTH = 2000
# Clock difference allowed between the browser and the server for "now".
FUTURE_TOLERANCE = timedelta(minutes=5)
MAX_CERTIFICATE_BYTES = 10 * 1024 * 1024
CERTIFICATE_SIGNATURES = {
    ".pdf": (b"%PDF-",),
    ".png": (b"\x89PNG\r\n\x1a\n",),
    ".jpg": (b"\xff\xd8\xff",),
    ".jpeg": (b"\xff\xd8\xff",),
}
CERTIFICATE_CONTENT_TYPES = {
    ".pdf": "application/pdf",
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
}
CERTIFICATE_DIRECTORY = "service_certificates"


@dataclass(frozen=True, slots=True)
class RecordServiceInput:
    resource_type: str
    resource_id: int
    kind: str
    performed_at: datetime
    result: str = ResourceServiceRecord.Result.PASS
    next_due_at: datetime | None = None
    vendor: str = ""
    certificate_no: str = ""
    notes: str = ""


@dataclass(frozen=True, slots=True)
class AttachCertificateInput:
    service_record_id: int
    file: Any  # an uploaded file: ``name``, ``size``, ``read()``, ``seek()``


def _validate(command: RecordServiceInput) -> None:
    errors = {}
    if command.resource_type not in RESOURCE_MODELS:
        errors["resource_type"] = f"Select one of: {', '.join(RESOURCE_MODELS)}."
    if command.kind not in ResourceServiceRecord.Kind.values:
        errors["kind"] = "Select calibration, inspection, maintenance or safety_test."
    if command.result not in ResourceServiceRecord.Result.values:
        errors["result"] = "Select pass, fail, adjusted or unknown."
    if command.performed_at > timezone.now() + FUTURE_TOLERANCE:
        errors["performed_at"] = "A service cannot be recorded in the future."
    if command.next_due_at is not None and command.next_due_at <= command.performed_at:
        errors["next_due_at"] = "The next due date must be after the service date."
    if len(command.notes or "") > NOTES_MAX_LENGTH:
        errors["notes"] = f"Use at most {NOTES_MAX_LENGTH} characters."
    if errors:
        raise ValidationError(errors)


def _actor_user(actor):
    """The person to stamp; API-key callers (``None``) leave ``performed_by`` empty."""
    return actor if getattr(actor, "is_authenticated", False) else None


def record_service(command: RecordServiceInput, *, actor) -> ResourceServiceRecord:
    """Record a calibration, inspection, maintenance or safety test of a room, station, bench or equipment unit.

    ``performed_by`` is the person recording it; outside work is named in ``vendor``.
    """
    _validate(command)
    try:
        resource = get_resource(resource_type=command.resource_type, resource_id=command.resource_id)
    except ObjectDoesNotExist as error:
        raise ValidationError({"resource_id": f"No {command.resource_type} with this id."}) from error
    record = ResourceServiceRecord.for_new_resource(
        resource,
        kind=command.kind,
        performed_at=command.performed_at,
        next_due_at=command.next_due_at,
        performed_by=_actor_user(actor),
        vendor=(command.vendor or "").strip(),
        result=command.result,
        certificate_no=(command.certificate_no or "").strip(),
        notes=(command.notes or "").strip(),
    )
    record.full_clean(exclude=("resource_content_type", "certificate"), validate_constraints=False)
    try:
        with transaction.atomic():
            record.save(actor=actor)
    except IntegrityError as error:
        if getattr(getattr(error.__cause__, "diag", None), "constraint_name", None) != "service_record_unique_event":
            raise
        existing = (
            ResourceServiceRecord.objects.filter(
                resource_content_type=record.resource_content_type,
                resource_object_id=record.resource_object_id,
                kind=record.kind,
                performed_at=record.performed_at,
            )
            .values_list("pk", flat=True)
            .first()
        )
        raise ServiceRecordExists(
            details={
                "service_records": {
                    str(existing): DetailMessage(
                        f"Service record {existing} already records it.", "service_record_exists"
                    )
                }
            }
        ) from error
    return record


def _certificate_extension(upload) -> str:
    """Validate type, size and magic bytes of a certificate upload; return its extension."""
    extension = os.path.splitext(getattr(upload, "name", "") or "")[1].lower()
    if extension not in CERTIFICATE_SIGNATURES:
        raise ValidationError({"file": "Upload a PDF, PNG or JPEG file."})
    size = getattr(upload, "size", None)
    if size is None or size > MAX_CERTIFICATE_BYTES:
        raise ValidationError({"file": f"Files are limited to {MAX_CERTIFICATE_BYTES // (1024 * 1024)} MB."})
    if size == 0:
        raise ValidationError({"file": "The file is empty."})
    upload.seek(0)
    head = upload.read(16)
    upload.seek(0)
    if not head.startswith(CERTIFICATE_SIGNATURES[extension]):
        raise ValidationError({"file": f"The file content does not match its '{extension}' extension."})
    return extension


def attach_certificate(command: AttachCertificateInput, *, actor) -> ResourceServiceRecord:
    """Attach the certificate or report file to a record that has none."""
    extension = _certificate_extension(command.file)
    if (
        ResourceServiceRecord.objects.filter(pk=command.service_record_id)
        .exclude(certificate="")
        .exclude(certificate__isnull=True)
        .exists()
    ):
        raise CertificateAlreadyAttached()
    ResourceServiceRecord.objects.get(pk=command.service_record_id)  # 404 before anything is stored
    # A random name: the stored path reveals nothing and cannot be guessed from the record.
    stored = default_storage.save(f"{CERTIFICATE_DIRECTORY}/{uuid.uuid4().hex}{extension}", command.file)
    try:
        with transaction.atomic():
            record = ResourceServiceRecord.objects.select_for_update().get(pk=command.service_record_id)
            if record.certificate:
                raise CertificateAlreadyAttached()
            record.certificate.name = stored
            record.save(actor=actor, update_fields=["certificate", "modified", "last_modified_by"])
    except BaseException:
        default_storage.delete(stored)
        raise
    return record


__all__ = [
    "CERTIFICATE_CONTENT_TYPES",
    "MAX_CERTIFICATE_BYTES",
    "AttachCertificateInput",
    "RecordServiceInput",
    "attach_certificate",
    "record_service",
]
