"""Leaderboard demo data (tools/stubs/leaderboard.py)."""

from datetime import timedelta

import pytest
from django.test import override_settings
from django.utils import timezone

from core.labs.features.leaderboard.public import compute_leaderboard_lab, compute_leaderboard_persona
from core.labs.models import BenchBooking, LabSessionLog
from tests.factories import BenchBookingFactory, BenchFactory, UserFactory
from tools.stubs import leaderboard

pytestmark = pytest.mark.django_db


def _window():
    end = timezone.now()
    return end - timedelta(days=30), end


@override_settings(DEBUG=True)
def test_seed_feeds_both_leaderboards_with_distinct_profiles():
    counts = leaderboard.seed(days=30)
    start, end = _window()

    people = {row["username"]: row for row in compute_leaderboard_persona(start, end)}
    demo = {name: row for name, row in people.items() if name.startswith(leaderboard.USER_PREFIX)}
    benches = [row for row in compute_leaderboard_lab(start, end) if row["name"].startswith("Demo Bench")]

    assert counts["bookings"] > 0 and counts["sessions"] > 0
    assert len(demo) >= 8
    assert len(benches) == len(leaderboard.BENCHES)
    # The habits show up in the KPIs they were written for.
    assert demo["lbdemo.giang"]["ad_hoc_rate"] > 0.5
    assert demo["lbdemo.dung"]["no_show_bookings"] > demo["lbdemo.binh"]["no_show_bookings"]
    assert demo["lbdemo.hoa"]["active_rate"] < demo["lbdemo.binh"]["active_rate"]
    assert demo["lbdemo.minh"]["early_release_rate"] > demo["lbdemo.nam"]["early_release_rate"]
    assert demo["lbdemo.chi"]["extended_hours_rate"] > 0.5


@override_settings(DEBUG=True)
def test_seed_twice_regenerates_instead_of_duplicating():
    first = leaderboard.seed(days=20, seed_value=1)
    second = leaderboard.seed(days=20, seed_value=1)

    assert (first["bookings"], first["sessions"]) == (second["bookings"], second["sessions"])
    assert BenchBooking.objects.filter(bench__sku__startswith=leaderboard.PREFIX).count() == second["bookings"]
    assert LabSessionLog.objects.filter(agent_id=leaderboard.AGENT_ID).count() == second["sessions"]


@override_settings(DEBUG=True)
def test_clear_touches_only_demo_rows():
    other = BenchBookingFactory(bench=BenchFactory(), requester=UserFactory())
    leaderboard.seed(days=10)

    leaderboard.clear()

    assert not BenchBooking.objects.filter(bench__sku__startswith=leaderboard.PREFIX).exists()
    assert not LabSessionLog.objects.filter(agent_id=leaderboard.AGENT_ID).exists()
    assert BenchBooking.objects.filter(pk=other.pk).exists()


@override_settings(DEBUG=False)
def test_refused_outside_debug():
    with pytest.raises(leaderboard.SeedRefused):
        leaderboard.seed(days=5)
    with pytest.raises(leaderboard.SeedRefused):
        leaderboard.clear()
    assert not BenchBooking.objects.filter(bench__sku__startswith=leaderboard.PREFIX).exists()


@override_settings(DEBUG=True)
def test_refuses_a_urs_managed_account_with_a_demo_name():
    UserFactory(username="lbdemo.an", is_urs_managed=True)
    with pytest.raises(leaderboard.SeedRefused):
        leaderboard.seed(days=5)
