"""Every /api/labs/ route follows the Labs access policy (core/labs/features/base/access.py).

* No Labs role: nothing.
* Plain Labs user: reads the dashboard and the leaderboard (never writes there); reads and writes bench
  bookings (own bookings are enforced per object).
* Plain Labs user also reads the organisation lookups (departments, groups) other screens need
  (equipment R9, owner decision 2026-11-10).
* Coordinator and admin: everything, except the admin-only areas and the finance routes below.
* Finance (expenses and finance reports): only Lab Coordinators and Lab Administrators who also hold the Lab Finance
  extra role; a Lab Member's extra role counts for nothing (owner decision 2026-12-16).
* Admin only: the data workbook import, template download included (owner decision 2026-11-16).
* Plain Labs user also reads the booking bench picker (benches/booking-choices), which the booking screen
  needs (owner decision 2026-11-17).
* Plain Labs user stars and unstars benches for themselves on the dashboard; they still cannot read or change the
  bench register (owner decision 2026-12-23).
* Plain Labs user reads and writes 5S audits: owners self-audit their own room, station or bench, enforced per
  audit (5S decision D2, docs/proposals/five-s-audit.md).

The test walks the URL configuration, so a new Labs route that is not covered fails here.
"""

import itertools

import pytest
from django.contrib.auth.models import Group
from django.urls import get_resolver
from django.urls.resolvers import URLPattern, URLResolver
from rest_framework.test import APIClient, APIRequestFactory

from core.labs.features.base.access import FINANCE_ACCESS, ORGANIZATION_ACCESS
from core.users.models import URSGroup
from tests.factories import UserFactory

pytestmark = pytest.mark.django_db

MEMBER_READ_FEATURES = ("dashboard", "leaderboard", "bench_bookings", "five_s_audit")
MEMBER_WRITE_FEATURES = ("bench_bookings", "five_s_audit")
ADMIN_ONLY_FEATURES = ("workbook_import",)
MEMBER_READ_ROUTES = (
    "api/labs/benches/booking-choices",
    "api/labs/benches/<int:bench_id>/layout",
    "api/labs/stations/<int:station_id>/storage-layout",
    "api/labs/dashboard/rooms/<int:resource_id>/layout",
    "api/labs/rooms/<int:room_id>/dcim-topology",
    # Room scene for the 3D view: readers approved by the owner 2026-12-04 (devices hidden from them).
    "api/labs/telemetry/rooms/<int:room_id>/scene",
)
MEMBER_WRITE_ROUTES: tuple[str, ...] = (
    # The dashboard star: a personal bookmark, not a change to the bench.
    "api/labs/benches/<int:bench_id>/actions/favorite",
)
_factory = APIRequestFactory()
_URS_IDS = itertools.count(880000)


def _walk(patterns, prefix=""):
    for pattern in patterns:
        if isinstance(pattern, URLResolver):
            yield from _walk(pattern.url_patterns, prefix + str(pattern.pattern))
        elif isinstance(pattern, URLPattern):
            yield prefix + str(pattern.pattern), pattern.callback


def _labs_views():
    views = {}
    for route, callback in _walk(get_resolver().url_patterns):
        if route.startswith("api/labs/"):
            view_class = getattr(callback, "view_class", None) or getattr(callback, "cls", None)
            views.setdefault(view_class, route)
    return views


def _feature(view_class) -> str:
    parts = view_class.__module__.split(".")
    return parts[3] if parts[:3] == ["core", "labs", "features"] else view_class.__module__


def _user(username, role=None, *, extra_labs_roles=()):
    user = UserFactory(username=username, extra_labs_roles=list(extra_labs_roles))
    if role:
        group = Group.objects.create(name=f"access-policy-{username}")
        URSGroup.objects.create(group=group, urs_group_id=next(_URS_IDS), labs_role=role)
        user.groups.add(group)
    return user


def _permits(view_class, user, method) -> bool:
    request = getattr(_factory, method.lower())("/")
    request.user = user
    view = view_class()
    return all(permission.has_permission(request, view) for permission in view.get_permissions())


def test_every_labs_route_follows_the_policy():
    views = _labs_views()
    assert len(views) > 50, "Labs URL configuration was not found"
    no_role = _user("policy-none")
    plain = _user("policy-plain", "member")
    coordinator = _user("policy-coord", "coord")
    admin = _user("policy-admin", "admin")
    finance = _user("policy-finance", "coord", extra_labs_roles=["finance"])
    member_finance = _user("policy-member-finance", "member", extra_labs_roles=["finance"])
    problems = []
    for view_class, route in sorted(views.items(), key=lambda item: item[1]):
        feature = _feature(view_class)
        methods = [m.upper() for m in ("get", "post", "put", "patch", "delete") if hasattr(view_class, f"handle_{m}")]
        read = "GET" in methods
        writes = [m for m in methods if m != "GET"]
        if read:
            expected_plain = (
                feature in MEMBER_READ_FEATURES
                or route in MEMBER_READ_ROUTES
                or view_class.permission_classes == ORGANIZATION_ACCESS
            )
            if _permits(view_class, no_role, "GET"):
                problems.append(f"{route}: no-role user can read")
            if _permits(view_class, plain, "GET") is not expected_plain:
                problems.append(f"{route}: plain user read should be {expected_plain}")
            if view_class.permission_classes == FINANCE_ACCESS:
                if _permits(view_class, coordinator, "GET") or _permits(view_class, admin, "GET"):
                    problems.append(f"{route}: a coordinator or admin without Lab Finance can read finance")
                if _permits(view_class, member_finance, "GET"):
                    problems.append(f"{route}: a Lab Member's finance role counts")
                if not _permits(view_class, finance, "GET"):
                    problems.append(f"{route}: Lab Finance coordinator cannot read")
            elif feature in ADMIN_ONLY_FEATURES:
                if _permits(view_class, coordinator, "GET"):
                    problems.append(f"{route}: coordinator can read an admin-only area")
                if not _permits(view_class, admin, "GET"):
                    problems.append(f"{route}: admin cannot read")
            elif not _permits(view_class, coordinator, "GET"):
                problems.append(f"{route}: coordinator cannot read")
        if feature in MEMBER_READ_FEATURES and feature not in MEMBER_WRITE_FEATURES:
            writes = ["POST", "PUT", "PATCH", "DELETE"]  # read-only areas: deny even unimplemented writes
        for method in writes:
            if _permits(view_class, no_role, method):
                problems.append(f"{route}: no-role user can {method}")
            member_writes = feature in MEMBER_WRITE_FEATURES or route in MEMBER_WRITE_ROUTES
            if not member_writes and _permits(view_class, plain, method):
                problems.append(f"{route}: plain user can {method}")
            if feature in ADMIN_ONLY_FEATURES and _permits(view_class, coordinator, method):
                problems.append(f"{route}: coordinator can {method} in an admin-only area")
    assert not problems, "Labs access policy violations:\n" + "\n".join(problems)


def test_plain_user_sees_dashboard_but_not_benches_or_equipment():
    client = APIClient()
    client.force_authenticate(user=_user("policy-http-plain", "member"))

    assert client.get("/api/labs/dashboard/summary").status_code == 200
    assert client.get("/api/labs/benches").status_code == 403
    assert client.get("/api/labs/equipment").status_code == 403


def test_coordinator_sees_benches():
    client = APIClient()
    client.force_authenticate(user=_user("policy-http-coord", "coord"))

    assert client.get("/api/labs/benches").status_code == 200


@pytest.mark.parametrize("enabled, expected", [(True, 200), (False, 401)])
def test_api_key_access_follows_the_setting(settings, enabled, expected):
    from rest_framework_api_key.models import APIKey

    settings.API_KEY_ACCESS_ENABLED = enabled
    _, key = APIKey.objects.create_key(name="policy-test-key")
    client = APIClient()
    client.credentials(HTTP_AUTHORIZATION=f"Api-Key {key}")

    assert client.get("/api/labs/dashboard/summary").status_code == expected
