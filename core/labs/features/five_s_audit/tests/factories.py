"""Test data for the 5S audit: targets, users with roles, and photo files."""

from __future__ import annotations

import importlib
import io
from datetime import datetime
from itertools import count

from django.core.files.uploadedfile import SimpleUploadedFile
from PIL import Image

from core.labs.models.auditing.five_s import FiveSTemplate
from core.labs.models.resource.bench.bench import Bench
from core.labs.models.resource.location.room import Room
from core.labs.models.resource.location.station import Station
from tests.factories import UserFactory, grant_labs_role

_SEQ = count(1)
SEED_TEMPLATE_CODES = {"room": "ee-lab-room", "station": "ee-lab-bench", "bench": "ee-lab-bench"}


def make_user(role: str | None = None, *, username: str | None = None):
    user = UserFactory(username=username or f"five-s-user-{next(_SEQ)}")
    if role:
        grant_labs_role(user, role)
    return user


def make_room(owner=None, **values) -> Room:
    n = next(_SEQ)
    return Room.objects.create(sku=values.pop("sku", f"5S-R{n}"), name=values.pop("name", f"Room {n}"), owner=owner)


def make_station(room: Room | None = None, owner=None) -> Station:
    n = next(_SEQ)
    return Station.objects.create(sku=f"5S-S{n}", name=f"Station {n}", room=room, owner=owner)


def make_bench(station: Station | None = None, owner=None) -> Bench:
    n = next(_SEQ)
    return Bench.objects.create(sku=f"5S-B{n}", name=f"Bench {n}", setup_location=station, owner=owner)


def seed_template(kind: str = "room") -> FiveSTemplate:
    """The migration-seeded template for one kind of target; re-seeded when a transactional test flushed the database."""
    found = FiveSTemplate.objects.filter(code=SEED_TEMPLATE_CODES[kind]).first()
    if found is None:
        from django.apps import apps

        seed = importlib.import_module("core.labs.migrations.0001_initial")
        seed.seed_five_s_templates(apps, None)
        found = FiveSTemplate.objects.get(code=SEED_TEMPLATE_CODES[kind])
    return found


def jpeg_bytes(
    *,
    size: tuple[int, int] = (64, 48),
    color: tuple[int, int, int] = (200, 30, 30),
    taken: datetime | None = None,
    offset: str | None = None,
    gps: bool = False,
) -> bytes:
    """A small JPEG, optionally with EXIF DateTimeOriginal, OffsetTimeOriginal and a GPS block."""
    image = Image.new("RGB", size, color)
    exif = Image.Exif()
    if taken is not None or offset is not None:
        ifd = exif.get_ifd(0x8769)
        if taken is not None:
            ifd[36867] = taken.strftime("%Y:%m:%d %H:%M:%S")
        if offset is not None:
            ifd[36881] = offset
    if gps:
        gps_ifd = exif.get_ifd(0x8825)
        gps_ifd[1] = "N"
        gps_ifd[2] = (10.0, 45.0, 0.0)
    buffer = io.BytesIO()
    image.save(buffer, format="JPEG", exif=exif.tobytes())
    return buffer.getvalue()


def photo_upload(content: bytes | None = None, name: str = "IMG_0001.JPG", **kwargs) -> SimpleUploadedFile:
    return SimpleUploadedFile(
        name, content if content is not None else jpeg_bytes(**kwargs), content_type="image/jpeg"
    )
