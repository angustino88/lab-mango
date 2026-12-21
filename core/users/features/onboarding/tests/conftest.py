import pytest
from django.test import Client
from rest_framework_simplejwt.tokens import RefreshToken

from core.users.tests.factories import GroupFactory, URSGroupFactory, UserFactory


def grant_role(user, role: str):
    """Give ``user`` a Labs role through a URS group, as production does."""
    group = GroupFactory(name=f"onboarding-test-{role}")
    URSGroupFactory(group=group, labs_role=role)
    user.groups.add(group)
    return user


def client_for(user) -> Client:
    token = str(RefreshToken.for_user(user).access_token)
    return Client(HTTP_AUTHORIZATION=f"Bearer {token}")


@pytest.fixture
def member(db):
    return grant_role(UserFactory(username="onboarding-member"), "member")


@pytest.fixture
def coordinator(db):
    return grant_role(UserFactory(username="onboarding-coord"), "coord")


@pytest.fixture
def member_client(member):
    return client_for(member)


@pytest.fixture
def coordinator_client(coordinator):
    return client_for(coordinator)
