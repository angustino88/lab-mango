"""Photo commands: capture time, re-encode (metadata dropped), P-numbering, dedupe, limits and markup (AC3, AC13)."""

from __future__ import annotations

import io
import threading
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

import pytest
from django.db import close_old_connections
from django.utils import timezone
from PIL import Image

from core.labs.features.five_s_audit import application
from core.labs.features.five_s_audit.exceptions import (
    FiveSAuditClosedError,
    FiveSPermissionDeniedError,
    InvalidMarkupError,
    InvalidPhotoError,
    PhotoTooLargeError,
    UnsupportedPhotoTypeError,
)
from core.labs.features.five_s_audit.tests.factories import (
    jpeg_bytes,
    make_room,
    make_user,
    photo_upload,
    seed_template,
)
from core.labs.models.auditing.five_s import FiveSPhoto

pytestmark = pytest.mark.django_db
LAB_TZ = ZoneInfo("Asia/Ho_Chi_Minh")


def start(actor, room, entry_mode="paper"):
    return application.start_audit(
        application.StartAuditInput(
            template_id=seed_template().pk, entry_mode=entry_mode, target_kind="room", target_id=room.pk
        ),
        actor=actor,
    )


def add(audit, actor, upload, **values):
    return application.add_photo(application.AddPhotoInput(audit_id=audit.pk, file=upload, **values), actor=actor)


def test_exif_capture_time_with_offset_is_kept_and_gps_is_dropped(operator, room):
    audit = start(operator, room)
    taken = datetime(2026, 12, 20, 9, 15, 0)

    added = add(audit, operator, photo_upload(taken=taken, offset="+02:00", gps=True))

    photo = added.photo
    assert photo.taken_at_source == "exif"
    assert photo.taken_at == taken.replace(tzinfo=ZoneInfo("Etc/GMT-2"))
    assert photo.original_format == "jpeg"
    with photo.file.open("rb") as stored:
        image = Image.open(io.BytesIO(stored.read()))
        exif = image.getexif()
    assert image.format == "JPEG"
    assert not exif.get_ifd(0x8825)  # no GPS
    assert not exif.get_ifd(0x8769)  # no capture block either: all metadata is dropped


def test_exif_without_offset_uses_the_lab_time_zone(operator, room):
    audit = start(operator, room)
    taken = datetime(2026, 12, 20, 9, 15, 0)
    photo = add(audit, operator, photo_upload(taken=taken)).photo
    assert photo.taken_at == taken.replace(tzinfo=LAB_TZ)


def test_without_exif_the_file_time_then_the_upload_time_is_used(operator, room):
    audit = start(operator, room)
    client_time = timezone.now() - timedelta(hours=3)
    from_client = add(audit, operator, photo_upload(color=(1, 1, 1)), client_modified_at=client_time).photo
    from_upload = add(audit, operator, photo_upload(color=(2, 2, 2))).photo
    assert (from_client.taken_at_source, from_client.taken_at) == ("client", client_time)
    assert from_upload.taken_at_source == "upload"


def test_photos_are_numbered_by_capture_time_and_renumbered_after_a_delete(operator, room):
    audit = start(operator, room)
    base = datetime(2026, 12, 20, 9, 0, 0)
    late = add(audit, operator, photo_upload(taken=base + timedelta(minutes=30), color=(3, 0, 0))).photo
    early = add(audit, operator, photo_upload(taken=base, color=(0, 3, 0))).photo
    middle = add(audit, operator, photo_upload(taken=base + timedelta(minutes=10), color=(0, 0, 3))).photo

    numbers = dict(FiveSPhoto.objects.filter(audit=audit).values_list("pk", "sequence"))
    assert numbers == {early.pk: 1, middle.pk: 2, late.pk: 3}

    application.delete_photo(middle.pk, actor=operator)

    numbers = dict(FiveSPhoto.objects.filter(audit=audit, deleted_at__isnull=True).values_list("pk", "sequence"))
    assert numbers == {early.pk: 1, late.pk: 2}


def test_the_same_file_is_attached_once(operator, room):
    audit = start(operator, room)
    content = jpeg_bytes(color=(5, 6, 7))
    first = add(audit, operator, photo_upload(content))
    again = add(audit, operator, photo_upload(content, name="copy.jpg"))
    assert again.existing is True and again.photo.pk == first.photo.pk
    assert FiveSPhoto.objects.filter(audit=audit).count() == 1


def test_assigning_a_photo_to_an_answer_and_marking_it_up(operator, room):
    audit = start(operator, room)
    photo = add(audit, operator, photo_upload()).photo
    answer = audit.answers.first()
    markup = [{"type": "circle", "x": 0.2, "y": 0.3, "w": 0.1, "h": 0.1, "color": "#ff3b30"}]

    updated = application.update_photo(
        application.UpdatePhotoInput(photo_id=photo.pk, answer_id=answer.pk, kind="before", markup=markup),
        actor=operator,
    )

    assert (updated.answer_id, updated.kind, updated.markup) == (answer.pk, "before", markup)
    cleared = application.update_photo(application.UpdatePhotoInput(photo_id=photo.pk, answer_id=None), actor=operator)
    assert cleared.answer_id is None


@pytest.mark.parametrize(
    "markup",
    [
        [{"type": "polygon", "x": 0, "y": 0, "w": 0, "h": 0}],
        [{"type": "rect", "x": 2, "y": 0, "w": 0, "h": 0}],
        [{"type": "rect", "x": 0, "y": 0, "w": 0, "h": 0, "onclick": "x"}],
        [{"type": "rect", "x": 0, "y": 0, "w": 0, "h": 0}] * 21,
    ],
)
def test_bad_markup_is_refused(operator, room, markup):
    audit = start(operator, room)
    with pytest.raises(InvalidMarkupError):
        add(audit, operator, photo_upload(), markup=markup)


def test_walk_date_change_flags_photos_taken_on_another_day(operator, room):
    audit = start(operator, room)
    now = timezone.localtime()
    old = (now - timedelta(days=5)).replace(tzinfo=None)
    photo = add(audit, operator, photo_upload(taken=old)).photo
    assert photo.time_mismatch is False  # no walk date yet

    application.update_audit(
        application.UpdateAuditInput(audit_id=audit.pk, conducted_date=now.date()), actor=operator
    )

    photo.refresh_from_db()
    assert photo.time_mismatch is True


def test_too_large_photo_is_refused(operator, room, settings):
    settings.FIVE_S_PHOTO_MAX_BYTES = 1000
    audit = start(operator, room)
    with pytest.raises(PhotoTooLargeError):
        add(audit, operator, photo_upload(jpeg_bytes(size=(400, 400))))


def test_a_pdf_named_jpg_is_refused(operator, room):
    audit = start(operator, room)
    with pytest.raises(UnsupportedPhotoTypeError):
        add(audit, operator, photo_upload(b"%PDF-1.7\n%fake\n" * 50, name="scan.jpg"))


def test_a_truncated_jpeg_is_refused(operator, room):
    audit = start(operator, room)
    with pytest.raises((InvalidPhotoError, UnsupportedPhotoTypeError)):
        add(audit, operator, photo_upload(jpeg_bytes()[:200]))


def test_heic_photos_are_read_and_stored_as_jpeg(operator, room):
    from pillow_heif import register_heif_opener

    register_heif_opener()
    buffer = io.BytesIO()
    Image.new("RGB", (40, 30), (20, 120, 20)).save(buffer, format="HEIF")
    audit = start(operator, room)

    photo = add(audit, operator, photo_upload(buffer.getvalue(), name="IMG_0420.HEIC")).photo

    assert photo.original_format == "heif"
    assert photo.content_type == "image/jpeg"


def test_heic_can_be_switched_off(operator, room, settings):
    settings.FIVE_S_ACCEPT_HEIF = False
    header = b"\x00\x00\x00\x18ftypheic\x00\x00\x00\x00mif1heic" + b"\x00" * 64
    audit = start(operator, room)
    with pytest.raises(UnsupportedPhotoTypeError) as raised:
        add(audit, operator, photo_upload(header, name="IMG.HEIC"))
    assert "Most Compatible" in str(raised.value)


def test_photos_are_closed_after_submit_and_members_cannot_add(operator, member, room):
    audit = start(operator, room)
    application.cancel_audit(application.CancelAuditInput(audit_id=audit.pk), actor=operator)
    with pytest.raises(FiveSAuditClosedError):
        add(audit, operator, photo_upload())
    own = make_room(owner=make_user("member"))
    other = start(operator, own)
    with pytest.raises(FiveSPermissionDeniedError):
        add(other, own.owner, photo_upload())


def test_only_the_uploader_deletes(operator, room):
    audit = start(operator, room)
    photo = add(audit, operator, photo_upload()).photo
    with pytest.raises(FiveSPermissionDeniedError):
        application.delete_photo(photo.pk, actor=make_user("coord"))


@pytest.mark.django_db(transaction=True)
def test_parallel_uploads_get_gapless_numbers_in_capture_order():
    operator = make_user("coord")
    room = make_room()
    seed_template()
    audit = start(operator, room)
    base = datetime(2026, 12, 20, 8, 0, 0)
    uploads = [jpeg_bytes(color=(index * 20, 10, 10), taken=base + timedelta(minutes=index)) for index in range(6)]
    barrier = threading.Barrier(len(uploads))
    errors: list[str] = []

    def run(content):
        close_old_connections()
        barrier.wait()
        try:
            add(audit, operator, photo_upload(content))
        except Exception as exc:  # noqa: BLE001 - recorded so the assertion shows it
            errors.append(repr(exc))
        finally:
            close_old_connections()

    threads = [threading.Thread(target=run, args=(content,)) for content in uploads]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()

    assert errors == []
    ordered = list(FiveSPhoto.objects.filter(audit=audit).order_by("taken_at").values_list("sequence", flat=True))
    assert ordered == [1, 2, 3, 4, 5, 6]
