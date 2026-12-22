"""Reference photos (phase 4): set by the owner or a manager, replaced not overwritten."""

from __future__ import annotations

import pytest

from core.labs.features.five_s_audit import application, queries
from core.labs.features.five_s_audit.exceptions import FiveSPermissionDeniedError, PhotoTooLargeError
from core.labs.features.five_s_audit.tests.application.test_audits import start
from core.labs.features.five_s_audit.tests.factories import make_room, make_user, photo_upload
from core.labs.models.auditing.five_s import FiveSReferencePhoto

pytestmark = pytest.mark.django_db


def set_photo(actor, room, **kwargs):
    return application.set_reference_photo(
        application.SetReferencePhotoInput(
            target_kind="room", target_id=room.pk, file=photo_upload(**kwargs), caption="After the clean-up"
        ),
        actor=actor,
    )


def test_a_manager_sets_and_replaces_the_reference_photo(admin, room):
    first = set_photo(admin, room, color=(10, 10, 200))
    assert (first.caption, first.content_type, first.uploaded_by) == ("After the clean-up", "image/jpeg", admin)
    assert first.width == 64

    second = set_photo(admin, room, color=(200, 200, 10))

    first.refresh_from_db()
    assert first.replaced_at is not None
    assert queries.current_reference_photo("room", room.pk) == second
    assert FiveSReferencePhoto.objects.filter(target_room=room).count() == 2


def test_the_owner_may_set_it_but_another_operator_may_not(operator):
    owner = make_user("member", username="room-owner")
    room = make_room(owner=owner)
    assert set_photo(owner, room).target_room_id == room.pk
    with pytest.raises(FiveSPermissionDeniedError):
        set_photo(operator, room)


def test_an_oversized_file_is_refused_and_nothing_is_kept(admin, room, settings):
    settings.FIVE_S_PHOTO_MAX_BYTES = 100
    with pytest.raises(PhotoTooLargeError):
        set_photo(admin, room)
    assert not FiveSReferencePhoto.objects.exists()


def test_reading_it_needs_an_operator_the_owner_or_the_auditor(admin, operator, room):
    set_photo(admin, room)
    member = make_user("member", username="curious")
    with pytest.raises(FiveSPermissionDeniedError):
        queries.get_reference_photo(actor=member, target_kind="room", target_id=room.pk)
    assert queries.get_reference_photo(actor=operator, target_kind="room", target_id=room.pk) is not None


def test_no_photo_reads_as_none(operator):
    room = make_room()
    assert queries.get_reference_photo(actor=operator, target_kind="room", target_id=room.pk) is None
    assert start(operator, room).pk
