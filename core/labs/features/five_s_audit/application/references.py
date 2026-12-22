"""Reference photos (phase 4): how a room, station or bench should look, for the "matches its reference" check.

The target's owner or a 5S manager sets it. The file goes through the same pipeline as audit photos (sniffed,
size-capped, re-encoded to JPEG without metadata) and is written before the transaction; replacing a photo keeps
the old row so past reports still show what the auditor compared against.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from typing import IO, Any

from django.conf import settings
from django.core.files.base import ContentFile
from django.db import transaction
from django.utils import timezone

from core.labs.features.five_s_audit.application.access import five_s_actor
from core.labs.features.five_s_audit.application.photo_files import process_photo
from core.labs.features.five_s_audit.exceptions import FiveSPermissionDeniedError
from core.labs.features.five_s_audit.queries.targets import get_target
from core.labs.models.auditing.five_s import FiveSReferencePhoto


@dataclass(frozen=True, slots=True)
class SetReferencePhotoInput:
    target_kind: str
    target_id: int
    file: IO[bytes]
    caption: str = ""


def _storage():
    return FiveSReferencePhoto._meta.get_field("file").storage


def set_reference_photo(command: SetReferencePhotoInput, *, actor: Any) -> FiveSReferencePhoto:
    facts = five_s_actor(actor)
    target = get_target(command.target_kind, command.target_id)
    if not (facts.can_manage or getattr(target, "owner_id", None) == facts.user_id):
        raise FiveSPermissionDeniedError("Only the place's owner or a 5S manager can set its reference photo.")
    processed = process_photo(
        command.file,
        max_bytes=int(getattr(settings, "FIVE_S_PHOTO_MAX_BYTES", 15 * 1024 * 1024)),
        default_tz=settings.TIME_ZONE,
        accept_heif=bool(getattr(settings, "FIVE_S_ACCEPT_HEIF", True)),
    )
    now = timezone.now()
    storage_key = f"five_s/reference/{now:%Y}/{now:%m}/{uuid.uuid4().hex}.jpg"
    stored = _storage().save(storage_key, ContentFile(processed.content))
    field = f"target_{command.target_kind}"
    try:
        with transaction.atomic():
            type(target).objects.select_for_update().filter(pk=target.pk).first()
            # One moment ends the old photo and starts the new one, so an audit submitted now always shows one of them.
            changed_at = timezone.now()
            FiveSReferencePhoto.objects.filter(**{field: target}, replaced_at__isnull=True).update(
                replaced_at=changed_at
            )
            photo = FiveSReferencePhoto(
                target_kind=command.target_kind,
                storage_key=stored,
                content_type="image/jpeg",
                size=len(processed.content),
                sha256=processed.sha256,
                width=processed.width,
                height=processed.height,
                caption=command.caption.strip()[:255],
                uploaded_by=actor,
                created=changed_at,
            )
            setattr(photo, field, target)
            photo.file.name = stored
            photo.save()
    except BaseException:
        _storage().delete(stored)
        raise
    return FiveSReferencePhoto.objects.select_related("uploaded_by").get(pk=photo.pk)


__all__ = ["SetReferencePhotoInput", "set_reference_photo"]
