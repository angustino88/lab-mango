"""``lab-efficiency`` is bench utilization: one row per bench, the official working hours it was occupied.

Definition: ``docs/proposals/finance-and-lab-analytics.md`` section 5.3. A computer reports its sessions through its
agent, and each session belongs to the bench the computer stood on at login.
"""

from datetime import datetime, timedelta

import pytest
from django.utils import timezone

from core.labs.features.analytics.public import get_bench_efficiency_rankings
from tests.factories import BenchFactory, ComputingEquipmentFactory, LabSessionLogFactory

pytestmark = pytest.mark.django_db


def _at(hour: float) -> datetime:
    """Monday 2 March 2026 in the lab."""
    return datetime(2026, 3, 2, tzinfo=timezone.get_default_timezone()) + timedelta(hours=hour)


def _session(bench, computer, start: float, end: float, *, active: float | None = None, booking_code: str = "") -> None:
    LabSessionLogFactory(
        bench=bench,
        computing_equipment=computer,
        login_time=_at(start),
        logout_time=_at(end),
        active_duration_seconds=(end - start if active is None else active) * 3600,
        booking_code=booking_code,
    )


def _rows(start: float = 9, end: float = 17, **kwargs) -> list[dict]:
    return get_bench_efficiency_rankings(window_start=_at(start), window_end=_at(end), **kwargs)


def test_two_computers_on_one_bench_occupy_it_once():
    bench = BenchFactory(name="Bench B")
    pc1, pc2 = ComputingEquipmentFactory(name="PC1"), ComputingEquipmentFactory(name="PC2")
    _session(bench, pc2, 10, 12.5, active=2.0, booking_code="BK-1")
    _session(bench, pc1, 9, 11, active=1.5, booking_code="BK-1")

    # 09:00-12:30 is occupied: 3.5 of 8 official hours. One booking, used on both computers.
    assert _rows() == [
        {
            "name": "Bench B",
            "lab_name": "Bench B",
            "computer_name": "PC1, PC2",
            "efficiency": 0.44,
            "duration": 3.5,
            "booking": 1,
        }
    ]


def test_sessions_inside_a_longer_one_add_nothing():
    bench = BenchFactory()
    for start, end in ((9, 15), (10, 11), (12, 14)):
        _session(bench, ComputingEquipmentFactory(), start, end)

    assert [row["duration"] for row in _rows()] == [6.0]


def test_time_between_sessions_is_not_occupied():
    bench, computer = BenchFactory(), ComputingEquipmentFactory()
    _session(bench, computer, 9, 10)
    _session(bench, computer, 15, 16)

    assert [row["duration"] for row in _rows()] == [2.0]


def test_a_bench_is_occupied_while_someone_is_logged_in_even_when_idle():
    _session(BenchFactory(), ComputingEquipmentFactory(), 9, 13, active=0.5)

    assert [(row["duration"], row["efficiency"]) for row in _rows()] == [(4.0, 0.5)]


def test_only_occupied_time_inside_the_window_counts():
    bench = BenchFactory()
    _session(bench, ComputingEquipmentFactory(), 7, 11)
    _session(bench, ComputingEquipmentFactory(), 10, 20)

    assert [(row["duration"], row["efficiency"]) for row in _rows(9, 13)] == [(4.0, 1.0)]


def test_only_official_working_hours_count():
    bench, computer = BenchFactory(), ComputingEquipmentFactory()
    _session(bench, computer, 7, 11, booking_code="MORNING")
    _session(bench, computer, 16, 20, booking_code="AFTERNOON")
    _session(bench, ComputingEquipmentFactory(name="Evening PC"), 21, 23, booking_code="EVENING")

    # 09:00-11:00 and 16:00-17:00 of the eight working hours; the evening adds no booking and no computer.
    assert [(r["duration"], r["efficiency"], r["booking"], r["computer_name"]) for r in _rows(0, 24)] == [
        (3.0, 0.38, 2, computer.name)
    ]


def test_a_login_left_open_over_the_weekend_counts_only_its_working_hours():
    _session(BenchFactory(), ComputingEquipmentFactory(), 4 * 24 + 16, 7 * 24 + 10)  # Friday 16:00 to Monday 10:00

    # Two weeks have 80 working hours: one was used on Friday and one on Monday.
    assert [(row["duration"], row["efficiency"]) for row in _rows(0, 14 * 24)] == [(2.0, 0.03)]


def test_full_use_of_the_working_hours_is_one():
    _session(BenchFactory(), ComputingEquipmentFactory(), 0, 7 * 24)

    assert [(row["duration"], row["efficiency"]) for row in _rows(0, 7 * 24)] == [(40.0, 1.0)]


def test_a_bench_used_only_outside_working_hours_has_no_row():
    _session(BenchFactory(), ComputingEquipmentFactory(), 17, 22)
    _session(BenchFactory(), ComputingEquipmentFactory(), 5 * 24 + 9, 5 * 24 + 17)  # Saturday

    assert _rows(0, 7 * 24) == []
    assert _rows(5 * 24, 7 * 24) == []  # a weekend has no working hours to divide by


def test_two_benches_with_one_name_stay_apart():
    for hours in (1, 2):
        _session(BenchFactory(name="HIL"), ComputingEquipmentFactory(), 9, 9 + hours)

    assert [(row["name"], row["duration"]) for row in _rows()] == [("HIL", 2.0), ("HIL", 1.0)]


def test_a_computer_moved_to_another_bench_counts_for_each_bench_it_stood_on():
    computer = ComputingEquipmentFactory(name="PC1")
    _session(BenchFactory(name="Old"), computer, 9, 10)
    _session(BenchFactory(name="New"), computer, 11, 14)

    assert [(row["name"], row["computer_name"], row["duration"]) for row in _rows()] == [
        ("New", "PC1", 3.0),
        ("Old", "PC1", 1.0),
    ]


def test_computers_on_no_bench_keep_a_row_each():
    for name, hours in (("PC1", 2), ("PC2", 1)):
        _session(None, ComputingEquipmentFactory(name=name), 9, 9 + hours)

    assert [(row["name"], row["computer_name"], row["duration"]) for row in _rows()] == [
        ("No bench", "PC1", 2.0),
        ("No bench", "PC2", 1.0),
    ]


def test_computers_that_are_not_linked_are_told_apart_by_host_name():
    for host in ("host-a", "host-b"):
        LabSessionLogFactory(
            bench=None, computing_equipment=None, host_name=host, login_time=_at(9), logout_time=_at(10)
        )

    assert [row["computer_name"] for row in _rows()] == ["host-a", "host-b"]


def test_order_and_top_rank_benches_with_equal_ones_by_name():
    for name, hours in (("A", 1), ("B", 1), ("C", 3)):
        _session(BenchFactory(name=name), ComputingEquipmentFactory(), 9, 9 + hours)

    assert [row["name"] for row in _rows()] == ["C", "A", "B"]
    assert [row["name"] for row in _rows(sort_order="asc")] == ["A", "B", "C"]
    assert [row["name"] for row in _rows(top_n=1)] == ["C"]


def test_query_count_does_not_grow_with_benches(django_assert_num_queries):
    for _ in range(3):
        _session(BenchFactory(), ComputingEquipmentFactory(), 9, 10)

    with django_assert_num_queries(1):
        assert len(_rows()) == 3
