"""nginx serves only upload folders whose files pages show by URL; everything else under /media/ is 404.

The regular expressions are read from the real template. Each FileField of the project must be listed below, so a new
upload folder is private until someone decides otherwise.
"""

import re
from pathlib import Path

import pytest
from django.apps import apps
from django.db import models

from config.settings import base
from core.infrastructure.storage.uploads import ResourceImageUploadPath
from core.labs.features.procurement.application.receiving import MAX_DOCUMENT_BYTES

TEMPLATE = Path(base.__file__).resolve().parents[2] / "nginx" / "templates" / "default.conf.template"
HEX = "0123456789abcdef0123456789abcdef"

PUBLIC = [
    f"/media/resources/room/u_1_20261229_{HEX}.jpg",
    f"/media/resources/user/u_1_20261229_{HEX}.webp",
    f"/media/resources/power-supply/u_1_20261229_{HEX}_aB3dE5f.png",
    f"/media/visual_models/{HEX}.glb",
]
PRIVATE = [
    "/media/",
    "/media/resources/",
    "/media/resources/room/",
    f"/media/five_s/photos/2026/12/{HEX}.jpg",
    f"/media/five_s/reference/2026/12/{HEX}.jpg",
    "/media/service_certificates/report.pdf",
    "/media/service_certificates/report.jpg",
    "/media/rdp_file/host.rdp",
    f"/media/procurement/documents/2026/12/{HEX}.pdf",
    f"/media/service_desk/attachments/2026/12/29/{HEX}_x.png",
    f"/media/resources/license/u_1_{HEX}.png",
    f"/media/resources/License/u_1_{HEX}.png",
    "/media/other/x.png",
    "/media/other/x.glb",
    # active content and file types nobody uploads there
    "/media/resources/room/x.svg",
    "/media/resources/room/x.html",
    "/media/resources/room/x.html.png",
    "/media/visual_models/x.html",
    "/media/visual_models/x.svg",
    # nginx decodes and normalises first; these must not match even if it did not
    "/media/resources/../five_s/photos/x.jpg",
    "/media/resources/../../etc/x.png",
    "/media/resources/.hidden/x.png",
    "/media/resources//license/x.png",
    "/x/media/resources/room/x.png",
    # the end of the name decides
    "/media/resources/room/x.png.html",
    "/media/visual_models/x.glb.html",
]


def _media_locations() -> dict[str, str]:
    """Location expression -> block body, for every location that mentions /media/."""
    text = TEMPLATE.read_text(encoding="utf-8")
    blocks = re.findall(r"^    location (.+?) \{\n(.*?)^    \}", text, re.MULTILINE | re.DOTALL)
    return {expression: body for expression, body in blocks if "/media" in expression}


def _served(path: str) -> bool:
    patterns = [re.fullmatch(r'~ "(.+)"', expression) for expression in _media_locations()]
    return any(re.search(match.group(1), path) for match in patterns if match)


def test_everything_under_media_is_404_by_default():
    assert _media_locations()["/media/"].split() == ["return", "404;"]


def test_only_expected_media_locations_exist():
    # Any other form (a prefix, "=", "^~", "~*") would need its own checks here.
    others = [e for e in _media_locations() if e != "/media/" and not e.startswith('~ "^/media/')]
    assert not others
    assert len(_media_locations()) == 3


@pytest.mark.parametrize("path", PUBLIC)
def test_shown_uploads_are_served(path):
    assert _served(path)


@pytest.mark.parametrize("path", PRIVATE)
def test_other_uploads_are_not_served(path):
    assert not _served(path)


def test_served_uploads_cannot_run_as_active_content():
    for expression, body in _media_locations().items():
        if expression == "/media/":
            continue
        assert "add_header X-Content-Type-Options nosniff always;" in body
        assert "add_header Content-Security-Policy \"default-src 'none'; sandbox\" always;" in body
        assert "default_type application/octet-stream;" in body
        assert "disable_symlinks on;" in body
        assert 'add_header Cache-Control "private, ' in body  # no shared cache may keep them
        assert not re.search(r"svg|html|xml|autoindex", re.sub(r"\s", "", body))


def test_no_other_location_reads_uploads():
    text = TEMPLATE.read_text(encoding="utf-8")
    assert re.findall(r"\b(?:root|alias)\s+(\S+);", text) == ["/static/", "/srv/uploads", "/srv/uploads"]


def test_nginx_accepts_the_largest_upload_with_its_multipart_envelope():
    (limit,) = re.findall(r"client_max_body_size (\d+)M;", TEMPLATE.read_text(encoding="utf-8"))
    assert int(limit) * 1024 * 1024 >= MAX_DOCUMENT_BYTES + 512 * 1024


def test_every_upload_field_is_classified():
    """A new FileField must be added here, and to the allowlist only when its files may be public."""
    private = {"five_s_photo", "five_s_reference", "procurement", "service_certificates", "rdp_file", "service_desk"}
    found = set()
    for model in apps.get_models():
        for field in model._meta.get_fields():
            if not isinstance(field, models.FileField):
                continue
            upload_to = field.upload_to
            if isinstance(upload_to, ResourceImageUploadPath):
                found.add("resources")
            elif callable(upload_to):
                found.add(getattr(upload_to, "__name__").removesuffix("_upload_path"))
            else:
                found.add(str(upload_to).split("/")[0])
    assert found == private | {"resources", "visual_models"}
