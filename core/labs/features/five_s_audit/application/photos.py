"""Photo commands: add (EXIF capture time, re-encode, P-numbering), assign or mark up, and delete.

The stored file is written before the transaction (no storage call while a row lock is held); a file whose
row never commits is an orphan for the purge command.
"""

from __future__ import annotations

import re
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import IO, Any

from django.conf import settings
from django.core.files.base import ContentFile
from django.db import IntegrityError, transaction
from django.db.models import QuerySet
from django.utils import timezone

from core.labs.features.five_s_audit.application.access import five_s_actor
from core.labs.features.five_s_audit.application.audits import ensure_in_progress, lock_audit, photo_time_mismatch
from core.labs.features.five_s_audit.application.fixes import lock_fix
from core.labs.features.five_s_audit.application.photo_files import MIN_CAPTURE_YEAR, process_photo
from core.labs.features.five_s_audit.application.policies import (
    FiveSActor,
    ensure_can_add_after_photo,
    ensure_can_change_photo,
    ensure_can_delete_photo,
    ensure_can_enter,
)
from core.labs.features.five_s_audit.exceptions import (
    FiveSAnswerNotFoundError,
    FiveSFixClosedError,
    FiveSFixNotFoundError,
    FiveSPhotoNotFoundError,
    InvalidMarkupError,
)
from core.labs.models.auditing.five_s import (
    FiveSAnswer,
    FiveSAudit,
    FiveSFixStatus,
    FiveSPhoto,
    FiveSPhotoKind,
    FiveSTakenAtSource,
)

MAX_MARKUP_SHAPES = 20
_EDGE_TOLERANCE = 0.001  # rounding of the client's coordinates
MARKUP_TYPES = frozenset({"circle", "arrow", "rect"})
_COLOR = re.compile(r"^#[0-9a-fA-F]{6}$")
_UNSAFE_FILENAME = re.compile(r"[\\/\x00-\x1f]")
UPLOAD_KINDS = (FiveSPhotoKind.OVERVIEW, FiveSPhotoKind.BEFORE, FiveSPhotoKind.GENERAL, FiveSPhotoKind.AFTER)
#: Kinds a photo can be switched to while the audit is entered (after photos belong to a fix).
AUDIT_PHOTO_KINDS = (FiveSPhotoKind.OVERVIEW, FiveSPhotoKind.BEFORE, FiveSPhotoKind.GENERAL)
_UNSET: Any = object()
_DEDUPE_CONSTRAINTS = frozenset({"five_s_photo_original_uniq", "five_s_photo_after_original_uniq"})


@dataclass(frozen=True, slots=True)
class AddPhotoInput:
    audit_id: int
    file: IO[bytes]
    kind: str = FiveSPhotoKind.GENERAL
    answer_id: int | None = None
    fix_id: int | None = None
    client_modified_at: datetime | None = None
    original_filename: str = ""
    caption: str = ""
    markup: list[dict[str, Any]] = field(default_factory=list)


@dataclass(frozen=True, slots=True)
class AddedPhoto:
    photo: FiveSPhoto
    existing: bool = False


@dataclass(frozen=True, slots=True)
class UpdatePhotoInput:
    photo_id: int
    answer_id: Any = _UNSET
    kind: str | None = None
    caption: str | None = None
    markup: list[dict[str, Any]] | None = None


def validate_markup(markup: Any) -> list[dict[str, Any]]:
    """Shapes in normalized 0-1 coordinates, at most 20; stored as data, never rendered as HTML.

    An arrow runs from ``(x, y)`` to ``(x + w, y + h)``, so its ``w`` and ``h`` are negative when it points left or up.
    """
    if not isinstance(markup, list) or len(markup) > MAX_MARKUP_SHAPES:
        raise InvalidMarkupError(details={"markup": f"Send a list of at most {MAX_MARKUP_SHAPES} shapes."})
    cleaned = []
    for index, shape in enumerate(markup):
        if not isinstance(shape, dict) or shape.get("type") not in MARKUP_TYPES:
            raise InvalidMarkupError(details={"markup": {str(index): "Use a circle, arrow or rect shape."}})
        values: dict[str, Any] = {"type": shape["type"]}
        for key in ("x", "y", "w", "h"):
            number = shape.get(key)
            low = -1 if shape["type"] == "arrow" and key in ("w", "h") else 0
            if isinstance(number, bool) or not isinstance(number, (int, float)) or not low <= number <= 1:
                raise InvalidMarkupError(details={"markup": {str(index): f"{key} must be a number from {low} to 1."}})
            values[key] = float(number)
        if shape["type"] == "arrow" and not all(
            -_EDGE_TOLERANCE <= values[start] + values[delta] <= 1 + _EDGE_TOLERANCE
            for start, delta in (("x", "w"), ("y", "h"))
        ):
            raise InvalidMarkupError(details={"markup": {str(index): "The arrow must end on the photo."}})
        color = shape.get("color", "#ff3b30")
        if not isinstance(color, str) or not _COLOR.match(color):
            raise InvalidMarkupError(details={"markup": {str(index): "color must look like #ff3b30."}})
        values["color"] = color
        extra = set(shape) - {"type", "x", "y", "w", "h", "color"}
        if extra:
            raise InvalidMarkupError(
                details={"markup": {str(index): "Unknown shape keys: " + ", ".join(sorted(extra))}}
            )
        cleaned.append(values)
    return cleaned


def clean_filename(name: str) -> str:
    """Keep only the base name, for display (it helps match camera files); never used as a path."""
    base = (name or "").replace("\\", "/").rsplit("/", 1)[-1]
    return _UNSAFE_FILENAME.sub("", base)[:255]


def renumber_photos(audit_id: int) -> None:
    """P-numbers 1..n by capture time, then file name (call with the audit locked, only while in progress)."""
    photos = list(
        FiveSPhoto.objects.select_for_update()
        .filter(audit_id=audit_id, deleted_at__isnull=True)
        .exclude(kind=FiveSPhotoKind.AFTER)
        .order_by("taken_at", "original_filename", "id")
    )
    wanted = {photo.pk: index for index, photo in enumerate(photos, start=1)}
    if all(photo.sequence == wanted[photo.pk] for photo in photos):
        return
    # Two steps: the partial unique (audit, sequence) is checked per row, so clear before reassigning.
    FiveSPhoto.objects.filter(audit_id=audit_id, sequence__isnull=False).update(sequence=None)
    for photo in photos:
        photo.sequence = wanted[photo.pk]
    FiveSPhoto.objects.bulk_update(photos, ["sequence"])


def _taken_at(exif: datetime | None, client: datetime | None, now: datetime) -> tuple[datetime, str]:
    if exif is not None:
        return exif, FiveSTakenAtSource.EXIF
    if client is not None and client.year >= MIN_CAPTURE_YEAR and client <= now + timedelta(days=1):
        return client, FiveSTakenAtSource.CLIENT
    return now, FiveSTakenAtSource.UPLOAD


def _storage():
    return FiveSPhoto._meta.get_field("file").storage


def add_photo(command: AddPhotoInput, *, actor: Any) -> AddedPhoto:
    """Attach one photo to an in-progress audit (AC3, AC13).

    The same file (same bytes) is attached once per audit, and an after photo once per fix: a retried or repeated
    upload returns the stored photo (uniques in ``_DEDUPE_CONSTRAINTS``). Many parallel uploads are numbered under the
    audit row lock. Access is checked before the file is decoded and stored, and again under the lock that inserts it.
    """
    facts = five_s_actor(actor)
    if command.kind not in UPLOAD_KINDS:
        raise InvalidMarkupError(details={"kind": "Upload overview, before, general or after photos."})
    if (command.kind == FiveSPhotoKind.AFTER) != (command.fix_id is not None):
        raise InvalidMarkupError(details={"fix_id": "After photos belong to a fix, and only after photos do."})
    markup = validate_markup(command.markup)
    with transaction.atomic():
        _lock_photo_parent(command, facts=facts)
    processed = process_photo(
        command.file,
        max_bytes=int(getattr(settings, "FIVE_S_PHOTO_MAX_BYTES", 15 * 1024 * 1024)),
        default_tz=settings.TIME_ZONE,
        accept_heif=bool(getattr(settings, "FIVE_S_ACCEPT_HEIF", True)),
    )
    now = timezone.now()
    taken_at, source = _taken_at(processed.exif_taken_at, command.client_modified_at, now)
    storage_key = f"five_s/photos/{now:%Y}/{now:%m}/{uuid.uuid4().hex}.jpg"
    stored_name = _storage().save(storage_key, ContentFile(processed.content))
    try:
        added = _insert_photo(
            command,
            actor=actor,
            facts=facts,
            processed=processed,
            stored_name=stored_name,
            taken_at=taken_at,
            source=source,
            markup=markup,
        )
    except BaseException:
        _storage().delete(stored_name)
        raise
    if added.existing:
        _storage().delete(stored_name)
    return added


def _lock_photo_parent(command: AddPhotoInput, *, facts: FiveSActor) -> FiveSAudit:
    """Lock the audit (and the fix of an after photo) and check that the actor may add this photo now."""
    if command.fix_id is not None:
        # After photos (I8): the fix owner adds them while the fix is open, whatever the audit's status.
        audit, fix = lock_fix(command.fix_id, actor=facts)
        if fix.audit_id != command.audit_id:
            raise FiveSFixNotFoundError()
        ensure_can_add_after_photo(facts, fix_owner_id=fix.owner_id)
        if fix.status != FiveSFixStatus.OPEN:
            raise FiveSFixClosedError()
        return audit
    audit = lock_audit(command.audit_id, actor=facts)
    ensure_can_enter(facts, auditor_id=audit.auditor_id)
    ensure_in_progress(audit)
    return audit


def _same_file(command: AddPhotoInput, original_sha256: str) -> QuerySet[FiveSPhoto]:
    """The live photo with the same bytes on the same fix (after photos) or among the audit's own photos."""
    return FiveSPhoto.objects.filter(
        audit_id=command.audit_id, fix_id=command.fix_id, original_sha256=original_sha256, deleted_at__isnull=True
    )


def _insert_photo(
    command: AddPhotoInput,
    *,
    actor: Any,
    facts: Any,
    processed: Any,
    stored_name: str,
    taken_at: datetime,
    source: str,
    markup: list[dict[str, Any]],
) -> AddedPhoto:
    with transaction.atomic():
        audit = _lock_photo_parent(command, facts=facts)
        answer_id = command.answer_id if command.fix_id is None else None
        existing = _same_file(command, processed.original_sha256).first()
        if existing is not None:
            return AddedPhoto(photo=existing, existing=True)
        if answer_id is not None and not FiveSAnswer.objects.filter(pk=answer_id, audit=audit).exists():
            raise FiveSAnswerNotFoundError()
        photo = FiveSPhoto(
            audit=audit,
            answer_id=answer_id,
            fix_id=command.fix_id,
            kind=command.kind,
            storage_key=stored_name,
            original_filename=clean_filename(command.original_filename),
            original_format=processed.original_format,
            content_type="image/jpeg",
            size=len(processed.content),
            sha256=processed.sha256,
            original_sha256=processed.original_sha256,
            width=processed.width,
            height=processed.height,
            taken_at=taken_at,
            taken_at_source=source,
            time_mismatch=photo_time_mismatch(taken_at, audit.conducted_date),
            caption=command.caption.strip()[:255],
            markup=markup,
            uploaded_by=actor,
        )
        photo.file.name = stored_name
        try:
            with transaction.atomic():
                photo.save()
        except IntegrityError as exc:
            constraint = getattr(getattr(exc.__cause__, "diag", None), "constraint_name", None)
            if constraint not in _DEDUPE_CONSTRAINTS:
                raise
            return AddedPhoto(photo=_same_file(command, processed.original_sha256).get(), existing=True)
        if command.fix_id is None:
            renumber_photos(audit.pk)
        photo.refresh_from_db()  # inside the transaction: a row that cannot be read back is not kept
    return AddedPhoto(photo=photo, existing=False)


def _lock_photo(photo_id: int, *, actor: Any) -> tuple[Any, Any, FiveSPhoto]:
    """Lock the photo's audit first (feature lock order), then the photo, and check its edit window.

    Audit photos change while the audit is in progress; after photos while their fix is open (by the fix owner).
    """
    facts = five_s_actor(actor)
    row = FiveSPhoto.objects.filter(pk=photo_id, deleted_at__isnull=True).values_list("audit_id", "fix_id").first()
    if row is None:
        raise FiveSPhotoNotFoundError()
    audit_id, fix_id = row
    if fix_id is not None:
        audit, fix = lock_fix(fix_id, actor=facts)
        ensure_can_add_after_photo(facts, fix_owner_id=fix.owner_id)
        if fix.status != FiveSFixStatus.OPEN:
            raise FiveSFixClosedError()
    else:
        audit = lock_audit(audit_id, actor=facts)
        ensure_in_progress(audit)
    photo = FiveSPhoto.objects.select_for_update().filter(pk=photo_id, deleted_at__isnull=True).first()
    if photo is None:
        raise FiveSPhotoNotFoundError()
    return facts, audit, photo


def update_photo(command: UpdatePhotoInput, *, actor: Any) -> FiveSPhoto:
    """Assign a photo to an answer (how paper entry links P-numbers to checks), change its kind, caption or markup."""
    if command.kind is not None and command.kind not in AUDIT_PHOTO_KINDS:
        raise InvalidMarkupError(details={"kind": "Use overview, before or general."})
    markup = validate_markup(command.markup) if command.markup is not None else None
    with transaction.atomic():
        facts, audit, photo = _lock_photo(command.photo_id, actor=actor)
        ensure_can_change_photo(facts, uploader_id=photo.uploaded_by_id)
        fields = []
        if photo.fix_id is not None and (command.answer_id is not _UNSET or command.kind is not None):
            raise InvalidMarkupError(
                details={"kind": "An after photo stays on its fix; change its caption or markup."}
            )
        if command.answer_id is not _UNSET:
            if (
                command.answer_id is not None
                and not FiveSAnswer.objects.filter(pk=command.answer_id, audit=audit).exists()
            ):
                raise FiveSAnswerNotFoundError()
            photo.answer_id = command.answer_id
            fields.append("answer")
        if command.kind is not None:
            photo.kind = command.kind
            fields.append("kind")
        if command.caption is not None:
            photo.caption = command.caption.strip()[:255]
            fields.append("caption")
        if markup is not None:
            photo.markup = markup
            fields.append("markup")
        if fields:
            photo.save(update_fields=[*fields, "modified"])
    return FiveSPhoto.objects.select_related("uploaded_by").get(pk=photo.pk)


def delete_photo(photo_id: int, *, actor: Any) -> None:
    """Soft-delete (``deleted_at``) and renumber the remaining photos while the audit is in progress."""
    with transaction.atomic():
        facts, audit, photo = _lock_photo(photo_id, actor=actor)
        ensure_can_delete_photo(facts, uploader_id=photo.uploaded_by_id)
        FiveSPhoto.objects.filter(pk=photo.pk).update(
            deleted_at=timezone.now(), sequence=None, modified=timezone.now()
        )
        if photo.fix_id is None:
            renumber_photos(audit.pk)


__all__ = [
    "AUDIT_PHOTO_KINDS",
    "MAX_MARKUP_SHAPES",
    "UPLOAD_KINDS",
    "AddPhotoInput",
    "AddedPhoto",
    "UpdatePhotoInput",
    "add_photo",
    "clean_filename",
    "delete_photo",
    "renumber_photos",
    "update_photo",
    "validate_markup",
]
