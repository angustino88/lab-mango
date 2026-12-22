import pytest

from core.labs.features.five_s_audit.tests.factories import make_room, make_user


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
