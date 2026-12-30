import pytest

from core.labs.features.five_s_audit.tests.factories import make_room, make_user, seed_template
from core.labs.models.auditing.five_s import FiveSCheck


@pytest.fixture
def operator(db):
    return make_user("coord")


@pytest.fixture
def admin(db):
    return make_user("admin")


@pytest.fixture
def member(db):
    return make_user("member")


@pytest.fixture
def room(db):
    return make_room()


@pytest.fixture
def every_hint_on_the_room_checklist(db):
    """The seeded room checklist has only the "previous fixes" hint; a manager can put the others on any check."""
    checks = FiveSCheck.objects.filter(version__template=seed_template(), auto_source="none").order_by("id")
    for check, source in zip(checks, ("calibration", "trend", "schedule"), strict=False):
        FiveSCheck.objects.filter(pk=check.pk).update(auto_source=source)
