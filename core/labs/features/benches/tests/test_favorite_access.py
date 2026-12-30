"""Who may star a bench: everyone who reads the dashboard, each for themselves only."""

import pytest
from rest_framework.test import APIClient

from core.labs.models import BenchFavorite
from tests.factories import BenchFactory, UserFactory, grant_labs_role

pytestmark = pytest.mark.django_db

DASHBOARD_URL = "/api/labs/dashboard"


def _client(user=None):
    client = APIClient()
    if user is not None:
        client.force_authenticate(user=user)
    return client


def _url(bench):
    return f"/api/labs/benches/{bench.pk}/actions/favorite"


@pytest.mark.parametrize("role", ["member", "coord", "admin"])
def test_every_labs_role_stars_and_unstars_a_bench(role):
    user = grant_labs_role(UserFactory(), role)
    bench = BenchFactory()
    client = _client(user)

    added = client.post(_url(bench))
    assert added.status_code == 200, added.content
    assert client.post(_url(bench)).status_code == 200  # starring twice keeps one star
    assert BenchFavorite.objects.filter(user=user, bench=bench).count() == 1
    [row] = client.get(DASHBOARD_URL, {"q": bench.sku}).json()["data"]
    assert row["is_favorite"] is True

    assert client.delete(_url(bench)).status_code == 204
    assert not BenchFavorite.objects.filter(user=user, bench=bench).exists()


def test_a_star_belongs_to_the_caller_only():
    bench = BenchFactory()
    other = UserFactory()
    BenchFavorite.objects.create(user=other, bench=bench)
    client = _client(grant_labs_role(UserFactory(), "member"))

    assert client.delete(_url(bench)).status_code == 204

    assert BenchFavorite.objects.filter(user=other, bench=bench).exists()


@pytest.mark.parametrize(("signed_in", "expected"), [(False, 401), (True, 403)])
def test_without_a_labs_role_nobody_stars_a_bench(signed_in, expected):
    bench = BenchFactory()
    client = _client(UserFactory() if signed_in else None)

    assert client.post(_url(bench)).status_code == expected
    assert client.delete(_url(bench)).status_code == expected
    assert not BenchFavorite.objects.exists()


def test_starring_an_unknown_bench_is_404_for_a_lab_member():
    client = _client(grant_labs_role(UserFactory(), "member"))

    assert client.post("/api/labs/benches/999999/actions/favorite").status_code == 404


def test_a_lab_member_still_cannot_change_a_bench():
    bench = BenchFactory()
    client = _client(grant_labs_role(UserFactory(), "member"))

    assert client.get(f"/api/labs/benches/{bench.pk}").status_code == 403
    assert client.patch(f"/api/labs/benches/{bench.pk}", {"name": "Renamed"}, format="json").status_code == 403
    assert client.delete(f"/api/labs/benches/{bench.pk}").status_code == 403
