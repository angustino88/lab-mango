"""Cases found in review: states that used to fail with a 500, lose data or tell nobody."""

from __future__ import annotations

import io
import struct
import threading
import zlib
from datetime import date, datetime, timedelta

import pytest
from django.db import close_old_connections, transaction
from django.utils import timezone
from PIL import Image

from core.common.domain.errors import DomainError
from core.labs.features.equipment.application import PlaceEquipmentInput, place_equipment
from core.labs.features.five_s_audit import application, queries
from core.labs.features.five_s_audit.application import photos as photo_commands
from core.labs.features.five_s_audit.application.access import five_s_actor
from core.labs.features.five_s_audit.application.audits import lock_audit
from core.labs.features.five_s_audit.application.photo_files import process_photo
from core.labs.features.five_s_audit.exceptions import (
    AnswersMissingError,
    FiveSAuditClosedError,
    FiveSAuditOpenError,
    FiveSPermissionDeniedError,
    FiveSTemplateInUseError,
    InvalidFiveSAuditTransitionError,
    InvalidMarkupError,
    InvalidPhotoError,
    TemplateNotPublishedError,
    UnsupportedPhotoTypeError,
)
from core.labs.features.five_s_audit.tests.application.test_audits import start, submittable
from core.labs.features.five_s_audit.tests.application.test_fixes import after_photo, raise_fix
from core.labs.features.five_s_audit.tests.application.test_hints import hint, overdue_unit_in
from core.labs.features.five_s_audit.tests.application.test_schedules import schedule
from core.labs.features.five_s_audit.tests.application.test_templates import checks, new_template
from core.labs.features.five_s_audit.tests.factories import (
    jpeg_bytes,
    make_bench,
    make_room,
    make_station,
    make_user,
    photo_upload,
    seed_template,
)
from core.labs.models.auditing.five_s import FiveSAudit, FiveSFix, FiveSPhoto, FiveSSchedule
from core.websocket.models import Notification

pytestmark = pytest.mark.django_db


def submit(audit, actor):
    return application.submit_audit(application.SubmitAuditInput(audit_id=audit.pk), actor=actor)


def send_back(audit, actor):
    return application.review_audit(
        application.ReviewAuditInput(audit_id=audit.pk, decision="return", comment="Recheck"), actor=actor
    )


class TestSendBack:
    def test_sending_back_while_a_newer_audit_is_open_is_a_conflict_naming_it(self, operator, room):
        audit = submittable(operator, room)
        submit(audit, operator)
        newer = start(operator, room)

        with pytest.raises(FiveSAuditOpenError) as raised:
            send_back(audit, make_user("coord"))

        assert raised.value.details == {"open_audit_id": str(newer.pk)}
        audit.refresh_from_db()
        assert (audit.status, audit.returned_count) == ("submitted", 0)


@pytest.mark.django_db(transaction=True)
def test_a_new_audit_does_not_wait_for_the_lock_on_the_previous_one():
    """The new audit refers to the previous one; waiting for its lock would deadlock with a send-back."""
    seed_template()
    room, auditor = make_room(), make_user("coord")
    previous = submittable(auditor, room)
    submit(previous, auditor)
    started = []

    def run():
        try:
            started.append(start(auditor, room))
        finally:
            close_old_connections()

    with transaction.atomic():
        lock_audit(previous.pk, actor=five_s_actor(auditor))
        thread = threading.Thread(target=run)
        thread.start()
        thread.join(timeout=10)
        finished_under_lock = not thread.is_alive()
    thread.join(timeout=30)

    assert finished_under_lock
    assert started[0].previous_audit_id == previous.pk


@pytest.mark.django_db(transaction=True)
def test_send_back_and_a_new_start_at_once_leave_one_open_audit():
    seed_template()
    room, auditor, reviewer, other = make_room(), make_user("coord"), make_user("coord"), make_user("coord")
    audit = submittable(auditor, room)
    submit(audit, auditor)
    barrier = threading.Barrier(2)
    outcomes = []

    def run(command):
        close_old_connections()
        try:
            barrier.wait(timeout=10)
            command()
            outcomes.append("ok")
        except Exception as exc:  # noqa: BLE001 - the test asserts the exact type below
            outcomes.append(type(exc).__name__)
        finally:
            close_old_connections()

    threads = [
        threading.Thread(target=run, args=(lambda: send_back(audit, reviewer),)),
        threading.Thread(target=run, args=(lambda: start(other, room),)),
    ]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=30)

    assert sorted(outcomes) == ["FiveSAuditOpenError", "ok"]
    assert FiveSAudit.objects.filter(target_room=room, status__in=["scheduled", "in_progress"]).count() == 1


def test_starting_a_submitted_audit_is_a_conflict(operator, room):
    audit = submittable(operator, room)
    submit(audit, operator)
    with pytest.raises(InvalidFiveSAuditTransitionError):
        application.begin_audit(audit.pk, actor=operator)


class TestPrintingAScheduledSheet:
    def scheduled(self, admin, operator, room):
        schedule(admin, room, rotation=[operator])
        application.tick_schedules()
        return FiveSAudit.objects.get(target_room=room)

    def test_printing_starts_the_audit_so_it_never_expires(self, admin, operator, room):
        audit = self.scheduled(admin, operator, room)

        printed = application.mark_sheet_printed(audit.pk, actor=operator)

        assert printed.status == "in_progress"
        assert printed.entry_mode == "paper"
        assert printed.started_at is not None and printed.sheet_printed_at is not None
        assert printed.conducted_date is None
        later = timezone.localdate() + timedelta(days=30)
        assert application.tick_schedules(today=later).expired == 0

    @pytest.mark.usefixtures("every_hint_on_the_room_checklist")
    def test_hints_are_refreshed_when_a_scheduled_audit_starts(self, admin, operator, room):
        audit = self.scheduled(admin, operator, room)
        overdue_unit_in(room, "5S-LATE-1")

        printed = application.mark_sheet_printed(audit.pk, actor=operator)

        assert hint(printed, "calibration") == ("1 unit here is past the calibration date.", 4)

    @pytest.mark.usefixtures("every_hint_on_the_room_checklist")
    def test_hints_are_refreshed_at_a_reprint_but_the_first_print_time_stays(self, operator, room):
        audit = start(operator, room, entry_mode="paper")
        first = application.mark_sheet_printed(audit.pk, actor=operator).sheet_printed_at
        overdue_unit_in(room, "5S-LATE-2")

        again = application.mark_sheet_printed(audit.pk, actor=operator)

        assert again.sheet_printed_at == first
        assert hint(again, "calibration")[1] == 4


class TestAfterPhotos:
    def test_one_photo_can_show_two_fixes_done(self, operator, room):
        owner = make_user("member")
        audit = start(operator, room)
        first, second = raise_fix(audit, operator, owner), raise_fix(audit, operator, owner, title="Second")

        after_photo(first, owner)
        added = after_photo(second, owner)

        assert added.fix_id == second.pk
        done = application.complete_fix(application.CompleteFixInput(fix_id=second.pk), actor=owner)
        assert done.status == "done"

    def test_a_file_already_on_the_audit_still_counts_as_the_after_photo(self, operator, room):
        audit = start(operator, room)
        fix = raise_fix(audit, operator, operator)
        application.add_photo(
            application.AddPhotoInput(audit_id=audit.pk, file=photo_upload(color=(1, 2, 3))), actor=operator
        )

        added = after_photo(fix, operator, color=(1, 2, 3))

        assert (added.kind, added.fix_id) == ("after", fix.pk)

    def test_the_same_after_photo_twice_on_one_fix_is_kept_once(self, operator, room):
        fix = raise_fix(start(operator, room), operator, operator)
        assert after_photo(fix, operator).pk == after_photo(fix, operator).pk
        assert FiveSPhoto.objects.filter(fix=fix).count() == 1


class TestPhotoUploadSafety:
    def test_someone_who_may_not_add_photos_is_refused_before_the_file_is_decoded(
        self, operator, member, room, monkeypatch
    ):
        audit = start(operator, make_room(owner=member))
        decoded = []
        monkeypatch.setattr(photo_commands, "process_photo", lambda *a, **k: decoded.append(1))

        with pytest.raises(FiveSPermissionDeniedError):
            application.add_photo(application.AddPhotoInput(audit_id=audit.pk, file=photo_upload()), actor=member)

        assert decoded == []

    @pytest.mark.parametrize("kind", ["png_bad_chunk", "png_bad_zlib", "webp_cut", "jpeg_cut_exif", "gif_header"])
    def test_a_damaged_file_is_refused_not_a_server_error(self, operator, room, kind):
        buffer = io.BytesIO()
        if kind.startswith("png"):
            Image.effect_noise((64, 64), 90).save(buffer, "PNG")
            raw = bytearray(buffer.getvalue())
            at = raw.index(b"IDAT")
            if kind == "png_bad_chunk":
                raw[at : at + 4] = b"\x00\x01\x02\x03"
            else:
                size = struct.unpack(">I", raw[at - 4 : at])[0]
                raw[at + 4 : at + 4 + size] = b"\xff" * size
                raw[at + 4 + size : at + 8 + size] = struct.pack(">I", zlib.crc32(bytes(raw[at : at + 4 + size])))
        elif kind == "webp_cut":
            Image.effect_noise((64, 64), 90).convert("RGB").save(buffer, "WEBP")
            raw = bytearray(buffer.getvalue()[:200])
        elif kind == "jpeg_cut_exif":
            raw = bytearray(jpeg_bytes(taken=datetime(2026, 1, 1))[:40])
        else:
            raw = bytearray(b"\x89PNG\r\n\x1a\n" + b"\x00" * 40)
        audit = start(operator, room)

        with pytest.raises(DomainError) as raised:
            application.add_photo(
                application.AddPhotoInput(audit_id=audit.pk, file=photo_upload(bytes(raw))), actor=operator
            )

        assert raised.value.code in {"invalid_file", "unsupported_media_type"}

    @pytest.mark.parametrize("mode", ["CMYK", "I;16", "P", "LA", "1", "RGBA"])
    def test_unusual_colour_modes_are_stored_as_jpeg(self, operator, room, mode):
        source = Image.new("RGB", (20, 20), (200, 20, 20))
        image = Image.new("I;16", (20, 20), 40000) if mode == "I;16" else source.convert(mode)
        buffer = io.BytesIO()
        image.save(buffer, "JPEG" if mode == "CMYK" else "PNG")
        audit = start(operator, room)

        photo = application.add_photo(
            application.AddPhotoInput(audit_id=audit.pk, file=photo_upload(buffer.getvalue())), actor=operator
        ).photo

        with Image.open(photo.file) as stored:
            assert (stored.format, stored.mode) == ("JPEG", "RGB")
            if mode == "I;16":  # 40000 of 65535 is mid grey, not clipped to white
                assert all(140 <= value <= 170 for value in stored.convert("L").tobytes())

    def test_a_nonsense_exif_year_falls_back_to_the_upload_time(self, operator, room):
        class YearOne(datetime):
            def strftime(self, _):
                return "0001:01:01 00:00:00"

        audit = start(operator, room)
        photo = application.add_photo(
            application.AddPhotoInput(audit_id=audit.pk, file=photo_upload(jpeg_bytes(taken=YearOne(2026, 1, 1)))),
            actor=operator,
        ).photo
        assert photo.taken_at_source == "upload"


class TestMarkup:
    def test_an_arrow_may_point_up_and_left(self):
        arrow = {"type": "arrow", "x": 0.6, "y": 0.5, "w": -0.4, "h": -0.2, "color": "#ff3b30"}
        assert photo_commands.validate_markup([arrow]) == [arrow]

    @pytest.mark.parametrize(
        "shape",
        [
            {"type": "arrow", "x": 0.2, "y": 0.5, "w": -0.4, "h": 0},
            {"type": "rect", "x": 0.6, "y": 0.5, "w": -0.4, "h": 0.1},
        ],
    )
    def test_shapes_stay_on_the_photo(self, shape):
        with pytest.raises(InvalidMarkupError):
            photo_commands.validate_markup([shape])


class TestSubmitAndReviewers:
    def test_an_audit_with_every_check_not_applicable_is_not_scored_poor(self, operator, room):
        audit = submittable(operator, room)
        audit.answers.update(score=None, not_applicable=True)
        with pytest.raises(AnswersMissingError):
            submit(audit, operator)

    @pytest.mark.parametrize("owned", [True, False])
    def test_someone_who_can_review_is_told_when_the_owner_cannot(self, owned):
        owner = make_user("member")
        coordinator = make_user("coord")
        auditor = owner if owned else make_user("coord")
        audit = submittable(auditor, make_room(owner=owner if owned else None))

        submit(audit, auditor)

        told = set(
            Notification.objects.filter(action_path=f"/five-s/audits/{audit.pk}/report").values_list(
                "target_user_id", flat=True
            )
        )
        assert coordinator.pk in told and auditor.pk not in told

    def test_switching_to_direct_entry_sets_the_walk_date(self, operator, room):
        audit = start(operator, room, entry_mode="paper")
        updated = application.update_audit(
            application.UpdateAuditInput(audit_id=audit.pk, entry_mode="live"), actor=operator
        )
        assert updated.conducted_date == timezone.localdate()


class TestCancelledAudit:
    def test_cancelling_an_audit_closes_its_open_fixes(self, operator, room):
        owner = make_user("member")
        audit = start(operator, room)
        fix = raise_fix(audit, operator, owner)

        application.cancel_audit(application.CancelAuditInput(audit_id=audit.pk), actor=operator)

        fix = FiveSFix.objects.get(pk=fix.pk)
        assert fix.status == "cancelled"
        assert list(fix.events.values_list("event", flat=True)) == ["raised", "cancelled"]

    def test_a_done_fix_of_a_cancelled_audit_cannot_be_reopened(self, operator, room):
        owner = make_user("member")
        audit = start(operator, room)
        fix = raise_fix(audit, operator, owner)
        after_photo(fix, owner)
        application.complete_fix(application.CompleteFixInput(fix_id=fix.pk), actor=owner)
        application.cancel_audit(application.CancelAuditInput(audit_id=audit.pk), actor=operator)

        with pytest.raises(FiveSAuditClosedError):
            application.reopen_fix(application.FixCommentInput(fix_id=fix.pk, comment="No"), actor=operator)


class TestScheduleDates:
    def test_a_monthly_schedule_returns_to_the_31st_after_february(self, admin, operator, room):
        created = schedule(admin, room, start=date(2027, 1, 31), cadence="monthly", lead_days=0, rotation=[operator])
        due = []
        for today in (date(2027, 1, 31), date(2027, 2, 28), date(2027, 3, 31)):
            application.tick_schedules(today=today)
            FiveSAudit.objects.filter(schedule_id=created.pk, status="scheduled").update(
                status="cancelled", cancelled_at=timezone.now()
            )
            due.append(FiveSSchedule.objects.get(pk=created.pk).next_due_date)
        assert due == [date(2027, 2, 28), date(2027, 3, 31), date(2027, 4, 30)]

    def test_a_long_paused_schedule_starts_with_the_current_period(self, admin, operator, room, settings):
        settings.FIVE_S_SCHEDULED_EXPIRY_DAYS = 14
        today = timezone.localdate()
        created = schedule(admin, room, start=today - timedelta(days=45), rotation=[operator])

        application.tick_schedules(today=today)

        audit = FiveSAudit.objects.get(schedule_id=created.pk)
        assert audit.due_date == today - timedelta(days=3)
        assert application.tick_schedules(today=today).expired == 0

    def test_a_period_already_past_expiry_is_skipped_without_an_audit(self, admin, operator, room, settings):
        settings.FIVE_S_SCHEDULED_EXPIRY_DAYS = 14
        today = date(2027, 6, 25)
        created = schedule(admin, room, start=date(2027, 6, 1), cadence="monthly", rotation=[operator])

        assert application.tick_schedules(today=today).created == 0

        assert not FiveSAudit.objects.filter(schedule_id=created.pk).exists()
        assert FiveSSchedule.objects.get(pk=created.pk).next_due_date == date(2027, 7, 1)


class TestChecklists:
    def test_a_draft_after_a_thrown_away_one_copies_the_last_version_with_checks(self, admin):
        template = new_template(admin)
        first = template.all_versions[0]
        application.update_draft(
            application.UpdateDraftInput(version_id=first.pk, checks=checks("sort", "shine")), actor=admin
        )
        application.publish_version(first.pk, actor=admin)
        application.retire_version(first.pk, actor=admin)
        thrown = application.create_draft(template.pk, actor=admin)
        application.retire_version(thrown.pk, actor=admin)

        again = application.create_draft(template.pk, actor=admin)

        assert again.checks.count() == 2

    @pytest.mark.parametrize("change", [{"is_active": False}, {"target_kinds": ("bench",)}])
    def test_a_checklist_with_an_active_schedule_keeps_working(self, admin, operator, room, change):
        created = schedule(admin, room, rotation=[operator])
        command = application.UpdateTemplateInput(template_id=created.template_id, **change)

        with pytest.raises(FiveSTemplateInUseError):
            application.update_template(command, actor=admin)

        application.deactivate_schedule(created.pk, actor=admin)
        application.update_template(command, actor=admin)

    def test_a_schedule_cannot_be_switched_on_for_a_checklist_that_is_off(self, admin, operator, room):
        created = schedule(admin, room, rotation=[operator])
        application.deactivate_schedule(created.pk, actor=admin)
        application.update_template(
            application.UpdateTemplateInput(template_id=created.template_id, is_active=False), actor=admin
        )
        with pytest.raises(TemplateNotPublishedError):
            application.update_schedule(
                application.UpdateScheduleInput(schedule_id=created.pk, is_active=True), actor=admin
            )


@pytest.mark.usefixtures("every_hint_on_the_room_checklist")
def test_calibration_hint_counts_units_on_benches_and_stations_under_the_target(operator, room):
    station = make_station(room)
    bench = make_bench(station)
    on_bench = overdue_unit_in(make_room(), "5S-NEST-1")
    place_equipment(PlaceEquipmentInput(equipment_id=on_bench.pk, bench_id=bench.pk), actor=None)
    at_station = overdue_unit_in(make_room(), "5S-NEST-2")
    place_equipment(PlaceEquipmentInput(equipment_id=at_station.pk, station_id=station.pk), actor=None)

    assert hint(start(operator, room), "calibration")[1] == 3
    assert hint(start(operator, station, kind="station"), "calibration")[1] == 3
    assert hint(start(operator, bench, kind="bench"), "calibration")[1] == 4


def test_overview_shows_a_former_auditor_only_their_own_audits(operator):
    owner = make_user("member")
    former = make_user("member")
    room = make_room(owner=former)
    submit(submittable(former, room), former)
    room.owner = owner
    room.save()
    later = submittable(operator, room)
    raise_fix(later, operator, owner)
    later.answers.update(score=3, photo_rule="never")
    submit(later, operator)
    running = start(operator, room)

    row = next(r for r in queries.list_overview(actor=former) if r.target_id == room.pk)
    assert (row.latest_total_pct, row.audit_count, row.open_audit_id, row.open_fix_count) == (100, 1, None, 0)
    seen = next(r for r in queries.list_overview(actor=owner) if r.target_id == room.pk)
    assert (seen.latest_total_pct, seen.open_audit_id, seen.open_fix_count) == (60, running.pk, 1)


def test_a_report_keeps_the_reference_photo_that_was_current_at_submit(admin, room):
    def set_photo(color):
        return application.set_reference_photo(
            application.SetReferencePhotoInput(target_kind="room", target_id=room.pk, file=photo_upload(color=color)),
            actor=admin,
        )

    before = set_photo((1, 1, 1))
    audit = submittable(admin, room)
    assert queries.reference_photo_for(audit) == before
    audit = submit(audit, admin)
    newer = set_photo((2, 2, 2))

    assert queries.reference_photo_for(audit) == before
    assert queries.reference_photo_for(start(admin, room)) == newer


@pytest.mark.django_db(transaction=True)
def test_scheduling_and_switching_off_a_checklist_at_once_never_both_succeed():
    template = seed_template()
    room, admin = make_room(), make_user("admin")
    barrier = threading.Barrier(2)
    outcomes = []

    def run(command):
        close_old_connections()
        try:
            barrier.wait(timeout=10)
            command()
            outcomes.append("ok")
        except DomainError as exc:
            outcomes.append(exc.code)
        finally:
            close_old_connections()

    switch_off = application.UpdateTemplateInput(template_id=template.pk, is_active=False)
    threads = [
        threading.Thread(target=run, args=(lambda: schedule(admin, room),)),
        threading.Thread(target=run, args=(lambda: application.update_template(switch_off, actor=admin),)),
    ]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=30)

    assert len(outcomes) == 2 and outcomes.count("ok") == 1
    assert ({"template_in_use", "template_not_published"} & set(outcomes)) != set()


def exif_photo(*, taken: str, offset: str = "", orientation: int = 1, size=(64, 48)) -> bytes:
    exif = Image.Exif()
    exif[0x0112] = orientation
    ifd = exif.get_ifd(0x8769)
    ifd[36867] = taken
    if offset:
        ifd[36881] = offset
    buffer = io.BytesIO()
    Image.new("RGB", size, (10, 120, 60)).save(buffer, "JPEG", exif=exif.tobytes())
    return buffer.getvalue()


class TestHostileExif:
    def test_a_far_future_capture_time_cannot_make_an_audit_unreadable(self, operator, room):
        audit = start(operator, room, entry_mode="paper")
        fix = raise_fix(audit, operator, make_user("member"))
        content = exif_photo(taken="9999:12:31 23:59:59", offset="-12:00")

        added = application.add_photo(
            application.AddPhotoInput(audit_id=audit.pk, file=photo_upload(content), kind="after", fix_id=fix.pk),
            actor=fix.owner,
        ).photo

        assert added.taken_at_source == "upload"
        assert queries.get_audit(audit.pk, actor=operator).pk == audit.pk

    @pytest.mark.parametrize("offset", ["+24:00", "+99:00", "-23:75"])
    def test_an_impossible_offset_only_loses_the_offset(self, operator, room, offset):
        taken = timezone.localtime() - timedelta(hours=3)
        content = exif_photo(taken=taken.strftime("%Y:%m:%d %H:%M:%S"), offset=offset)

        photo = application.add_photo(
            application.AddPhotoInput(audit_id=start(operator, room).pk, file=photo_upload(content)), actor=operator
        ).photo

        assert photo.taken_at_source == "exif"

    def test_a_rotated_photo_with_any_damaged_exif_byte_is_kept_or_refused_never_an_error(self):
        content = exif_photo(taken="2026:12:01 08:00:00", orientation=6)
        begin = content.index(b"Exif")
        for position in range(begin, begin + 120):
            for value in (0x00, 0x7F, 0xFF):
                damaged = content[:position] + bytes([value]) + content[position + 1 :]
                try:
                    process_photo(io.BytesIO(damaged), max_bytes=10_000_000, default_tz="UTC")
                except InvalidPhotoError, UnsupportedPhotoTypeError:
                    pass

    def test_a_rotated_photo_stands_upright(self):
        done = process_photo(
            io.BytesIO(exif_photo(taken="2026:12:01 08:00:00", orientation=6)), max_bytes=10_000_000, default_tz="UTC"
        )
        assert (done.width, done.height) == (48, 64)


class TestSchedulesOfPlaces:
    def test_a_deleted_place_gets_no_audits_until_it_is_restored(self, admin, operator, room):
        schedule(admin, room, rotation=[operator])
        type(room).all_objects.filter(pk=room.pk).update(deleted_at=timezone.now())
        assert application.tick_schedules().created == 0

        type(room).all_objects.filter(pk=room.pk).update(deleted_at=None)
        assert application.tick_schedules().created == 1

    def test_a_due_date_the_manager_picks_sets_the_day_of_later_months(self, admin, operator, room):
        created = schedule(admin, room, start=date(2027, 1, 15), cadence="monthly", lead_days=0, rotation=[operator])
        application.update_schedule(
            application.UpdateScheduleInput(schedule_id=created.pk, next_due_date=date(2027, 1, 31)), actor=admin
        )
        due = []
        for today in (date(2027, 1, 31), date(2027, 2, 28)):
            application.tick_schedules(today=today)
            created.refresh_from_db()
            due.append(created.next_due_date)
        assert due == [date(2027, 2, 28), date(2027, 3, 31)]


def test_operators_review_when_the_owner_has_left(operator):
    owner, reviewer = make_user("member"), make_user("coord")
    audit = submittable(operator, make_room(owner=owner))
    type(owner).objects.filter(pk=owner.pk).update(is_active=False)
    submit(audit, operator)
    assert Notification.objects.filter(target_user=reviewer, message__startswith="5S audit of").exists()


def test_a_double_click_raises_one_fix_and_tells_the_owner_once(operator, room):
    owner = make_user("member")
    audit = start(operator, room)
    first, second = raise_fix(audit, operator, owner), raise_fix(audit, operator, owner)
    assert first.pk == second.pk
    assert FiveSFix.objects.filter(audit=audit).count() == 1
    assert Notification.objects.filter(target_user=owner).count() == 1
