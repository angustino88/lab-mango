"""Connections between units: constraints, the commands, and every way a unit leaves its place."""

import threading
from datetime import timedelta

import pytest
from django.contrib.auth import get_user_model
from django.db import IntegrityError, close_old_connections, connection, transaction
from django.utils import timezone

from core.common.db.transactions import constraint_name
from core.common.domain.errors import ValidationFailed
from core.labs.features.benches.application import delete_bench, force_delete_bench
from core.labs.features.equipment.application import (
    ChangeLifecycleInput,
    DeleteEquipmentInput,
    ForceDeleteEquipmentInput,
    HandOverEquipmentInput,
    HandOverReservationInput,
    LendEquipmentBatchInput,
    PlaceEquipmentInput,
    RemovePlacementInput,
    ReserveEquipmentBatchInput,
    UnassignEquipmentInput,
    change_lifecycle,
    close_placements_for_location,
    delete_equipment,
    force_delete_equipment,
    hand_over_equipment,
    hand_over_reservation,
    lend_equipment_batch,
    place_equipment,
    remove_placement,
    reserve_equipment_batch,
    unassign_equipment,
)
from core.labs.features.equipment.application.connections import (
    ConnectEquipmentInput,
    connect_equipment,
    disconnect_equipment,
    update_connection,
)
from core.labs.features.equipment.exceptions import (
    EquipmentAlreadyConnected,
    EquipmentConnectionEnded,
    EquipmentConnectionReversed,
    EquipmentInUse,
    EquipmentNotConnectable,
)
from core.labs.models import (
    Bench,
    Equipment,
    EquipmentConnection,
    EquipmentPlacement,
    ResourceChangeLog,
    Room,
    Station,
    StationType,
)
from core.labs.models.resource.equipment.connection import EquipmentConnectionEndReason
from tests.factories import create_computing_equipment

User = get_user_model()


def _unit(name, **target):
    unit = create_computing_equipment(sku=f"CON-{name}", name=name)
    if target:
        place_equipment(PlaceEquipmentInput(equipment_id=unit.pk, **target), actor=None)
    return unit


def _connect(source, target, connection_type="power", **labels):
    return connect_equipment(
        ConnectEquipmentInput(source_id=source.pk, target_id=target.pk, connection_type=connection_type, **labels),
        actor=None,
    )


@pytest.fixture
def lab(db):
    room = Room.objects.create(sku="CON-R", name="Room")
    station = Station.objects.create(sku="CON-S", name="Rack", room=room, rack_units=20)
    benches = [Bench.objects.create(sku=f"CON-B{n}", name=f"BN-00{n}") for n in (1, 2)]
    return {"room": room, "station": station, "bench": benches[0], "other_bench": benches[1]}


@pytest.fixture
def pair(lab):
    """A power supply in the rack that feeds an ECU on the bench."""
    psu = _unit("PSU", station_id=lab["station"].pk, rack_unit=1, rack_unit_height=1, rack_face="front")
    ecu = _unit("ECU", bench_id=lab["bench"].pk)
    return psu, ecu, _connect(psu, ecu)


# Constraints -----------------------------------------------------------------------------------------


@pytest.mark.django_db
@pytest.mark.parametrize(
    ("change", "constraint"),
    [
        ({"same_unit": True}, "equipment_connection_two_units"),
        ({"connection_type": "telepathy"}, "equipment_connection_type_valid"),
        ({"end_reason": "removed"}, "equipment_connection_end_reason"),
        ({"ended": timedelta(0)}, "equipment_connection_end_reason"),
        ({"ended": timedelta(0), "end_reason": "unknown"}, "equipment_connection_end_reason"),
        ({"ended": timedelta(days=-1), "end_reason": "removed"}, "equipment_connection_end_after"),
        ({}, "one_active_equipment_connection"),
    ],
)
def test_database_refuses_impossible_rows(pair, change, constraint):
    psu, ecu, existing = pair
    values = {"source": psu, "target": ecu, "connection_type": "power", "connected_at": timezone.now(), **change}
    if values.pop("same_unit", False):
        values["target"] = psu
    if (ended := values.pop("ended", None)) is not None:
        values["disconnected_at"] = values["connected_at"] + ended
    with pytest.raises(IntegrityError) as error, transaction.atomic():
        EquipmentConnection.objects.create(**values)
    assert constraint_name(error.value) == constraint


# Connect, edit, disconnect ---------------------------------------------------------------------------


def test_connecting_again_returns_the_same_connection(pair):
    psu, ecu, first = pair
    assert _connect(psu, ecu).pk == first.pk
    assert EquipmentConnection.objects.count() == 1
    # Another output of the same supply is another connection.
    assert _connect(psu, ecu, source_port="CH2").pk != first.pk


def test_connecting_again_with_another_note_is_a_conflict(pair):
    psu, ecu, _ = pair
    with pytest.raises(EquipmentAlreadyConnected):
        _connect(psu, ecu, note="Another note")


def test_the_other_direction_is_a_conflict_only_for_the_same_type(pair):
    psu, ecu, _ = pair
    with pytest.raises(EquipmentConnectionReversed):
        _connect(ecu, psu)
    with pytest.raises(EquipmentConnectionReversed):
        _connect(ecu, psu, source_port="1", target_port="2")
    assert _connect(ecu, psu, "serial").pk


def test_a_connection_needs_two_known_units(lab, pair):
    psu, ecu, _ = pair
    with pytest.raises(ValidationFailed) as same:
        _connect(psu, psu)
    assert set(same.value.details or {}) == {"target_id"}
    delete_equipment(DeleteEquipmentInput(equipment_id=(gone := _unit("GONE")).pk), actor=None)
    with pytest.raises(ValidationFailed) as unknown:
        _connect(gone, ecu)
    assert set(unknown.value.details or {}) == {"source_id"}


@pytest.mark.parametrize("place", ["nowhere", "note"])
def test_a_unit_without_a_known_place_cannot_be_connected(lab, place):
    ecu = _unit("ECU", bench_id=lab["bench"].pk)
    lost = _unit("SOMEWHERE", **({"location_note": "With a colleague"} if place == "note" else {}))
    with pytest.raises(EquipmentNotConnectable):
        _connect(lost, ecu)


def test_one_of_the_units_must_be_on_a_bench(lab):
    in_room = _unit("A", room_id=lab["room"].pk)
    in_rack = _unit("B", station_id=lab["station"].pk)
    with pytest.raises(EquipmentNotConnectable):
        _connect(in_room, in_rack)
    on_bench = _unit("C", bench_id=lab["bench"].pk)
    assert _connect(in_room, on_bench).pk
    assert _connect(on_bench, _unit("D", bench_id=lab["other_bench"].pk)).pk


def test_editing_changes_labels_only_and_keeps_them_unique(pair):
    psu, ecu, first = pair
    user = User.objects.create_user(username="con-editor")
    second = _connect(psu, ecu, source_port="CH2")
    changed = update_connection(second.pk, {"cable_label": " P-12 ", "note": "Red"}, actor=user)
    assert (changed.cable_label, changed.note, changed.source_port) == ("P-12", "Red", "CH2")
    assert changed.last_modified_by == user
    with pytest.raises(EquipmentAlreadyConnected):
        update_connection(second.pk, {"source_port": ""}, actor=user)
    second.refresh_from_db()
    assert second.source_port == "CH2"


def test_disconnecting_twice_keeps_the_first_end(pair):
    psu, ecu, first = pair
    ended = disconnect_equipment(first.pk, actor=None)
    assert ended.end_reason == EquipmentConnectionEndReason.REMOVED
    assert disconnect_equipment(first.pk, actor=None).disconnected_at == ended.disconnected_at
    with pytest.raises(EquipmentConnectionEnded):
        update_connection(first.pk, {"note": "Too late"}, actor=None)
    assert _connect(psu, ecu).pk != first.pk  # it can be plugged in again


# A unit leaves its place -----------------------------------------------------------------------------


def _to_another_bench(lab, unit):
    place_equipment(PlaceEquipmentInput(equipment_id=unit.pk, bench_id=lab["other_bench"].pk), actor=None)


def _to_a_room(lab, unit):
    place_equipment(PlaceEquipmentInput(equipment_id=unit.pk, room_id=lab["room"].pk), actor=None)


def _to_a_note(lab, unit):
    place_equipment(PlaceEquipmentInput(equipment_id=unit.pk, location_note="Cupboard"), actor=None)


def _off_its_place(lab, unit):
    remove_placement(RemovePlacementInput(equipment_id=unit.pk), actor=None)


MOVES = [_to_another_bench, _to_a_room, _to_a_note, _off_its_place]


@pytest.mark.parametrize("move", MOVES)
@pytest.mark.parametrize("end", ["source", "target"])
def test_moving_either_unit_ends_the_connection(lab, pair, move, end):
    psu, ecu, first = pair
    move(lab, psu if end == "source" else ecu)
    first.refresh_from_db()
    assert first.disconnected_at is not None
    assert first.end_reason == EquipmentConnectionEndReason.UNIT_MOVED


def test_unassigning_a_unit_ends_its_connection_and_says_who(lab, pair):
    _, ecu, first = pair
    user = User.objects.create_user(username="con-mover")
    unassign_equipment(UnassignEquipmentInput(equipment_id=ecu.pk), actor=user)
    first.refresh_from_db()
    assert (first.end_reason, first.last_modified_by) == (EquipmentConnectionEndReason.UNIT_MOVED, user)


def test_a_loan_ends_the_connection(lab, pair):
    psu, _, first = pair
    borrower = User.objects.create_user(username="con-borrower")
    hand_over_equipment(
        HandOverEquipmentInput(
            equipment_id=psu.pk, borrower_id=borrower.pk, due_at=timezone.now() + timedelta(days=1)
        ),
        actor=None,
    )
    first.refresh_from_db()
    assert first.end_reason == EquipmentConnectionEndReason.UNIT_MOVED


@pytest.mark.parametrize("state", ["retired", "lost"])
def test_a_unit_that_leaves_the_inventory_ends_the_connection(lab, pair, state):
    psu, _, first = pair
    change_lifecycle(ChangeLifecycleInput(equipment_id=psu.pk, lifecycle_state=state, reason="Broken."), actor=None)
    first.refresh_from_db()
    assert first.end_reason == EquipmentConnectionEndReason.UNIT_GONE


def test_changes_within_the_same_place_keep_the_connection(lab, pair):
    psu, ecu, first = pair
    place_equipment(
        PlaceEquipmentInput(
            equipment_id=psu.pk, station_id=lab["station"].pk, rack_unit=5, rack_unit_height=1, rack_face="rear"
        ),
        actor=None,
    )
    place_equipment(PlaceEquipmentInput(equipment_id=psu.pk, station_id=lab["station"].pk), actor=None)
    place_equipment(
        PlaceEquipmentInput(equipment_id=ecu.pk, bench_id=lab["bench"].pk, location_note="Left side"), actor=None
    )
    first.refresh_from_db()
    assert first.disconnected_at is None


def test_only_the_moved_units_connections_end(lab, pair):
    psu, ecu, fed = pair
    pc = _unit("PC", bench_id=lab["bench"].pk)
    debug = _connect(pc, ecu, "debug")
    _to_a_room(lab, pc)
    fed.refresh_from_db()
    debug.refresh_from_db()
    assert fed.disconnected_at is None
    assert debug.disconnected_at is not None


@pytest.mark.parametrize("target", ["bench", "station"])
def test_closing_a_place_ends_the_connections_of_its_units(lab, pair, target):
    _, _, first = pair
    with transaction.atomic():
        close_placements_for_location(**{f"{target}_id": lab[target].pk}, actor=None)
    first.refresh_from_db()
    assert first.end_reason == EquipmentConnectionEndReason.UNIT_MOVED


def test_force_deleting_the_bench_ends_the_connections(lab, pair):
    _, _, first = pair
    admin = User.objects.create_user(username="con-admin")
    force_delete_bench(bench_id=lab["bench"].pk, actor=admin, reason="Dismantled", confirm=True)
    first.refresh_from_db()
    assert first.end_reason == EquipmentConnectionEndReason.UNIT_MOVED


# Deleting a unit -------------------------------------------------------------------------------------


def test_a_connected_unit_in_a_rack_is_not_deleted_by_accident(lab, pair):
    psu, _, first = pair
    with pytest.raises(EquipmentInUse) as error:
        delete_equipment(DeleteEquipmentInput(equipment_id=psu.pk), actor=None)
    assert error.value.details == {"blockers": ["connection"]}
    disconnect_equipment(first.pk, actor=None)
    delete_equipment(DeleteEquipmentInput(equipment_id=psu.pk), actor=None)


def test_force_deleting_a_place_logs_the_connections_it_ended(lab, pair):
    actor = User.objects.create_user(username="closer")
    force_delete_bench(bench_id=lab["bench"].pk, reason="Bench is scrapped", actor=actor)
    log = ResourceChangeLog.objects.get(field_name="force_delete")
    assert log.new_value["released"] == {"equipment": 1, "bookings": 0, "connections": 1}


@pytest.mark.django_db
def test_force_delete_ends_and_counts_connections(lab, pair):
    psu, ecu, first = pair
    _connect(psu, ecu, source_port="CH2")
    result = force_delete_equipment(ForceDeleteEquipmentInput(equipment_id=psu.pk, reason="Scrapped"), actor=None)
    assert result.released.connections == 2
    first.refresh_from_db()
    assert first.end_reason == EquipmentConnectionEndReason.UNIT_GONE


# Concurrency -----------------------------------------------------------------------------------------


def _wait_until_blocked(count=1):
    """Another session waits for a lock: the race is really happening, not just likely."""
    deadline = timezone.now() + timedelta(seconds=10)
    while timezone.now() < deadline:
        with connection.cursor() as cursor:
            cursor.execute("SELECT pg_stat_clear_snapshot()")  # the view is cached for the whole transaction
            cursor.execute(
                "SELECT count(*) FROM pg_stat_activity WHERE datname = current_database() AND wait_event_type = 'Lock'"
            )
            if cursor.fetchone()[0] >= count:
                return
    raise AssertionError("The other session never waited for a lock.")


def _in_thread(work):
    outcome = []

    def run():
        try:
            outcome.append(work())
        except Exception as error:  # noqa: BLE001 - asserted by the caller
            outcome.append(error)
        finally:
            close_old_connections()
            connection.close()

    thread = threading.Thread(target=run)
    thread.start()
    return thread, outcome


@pytest.fixture
def committed_lab(transactional_db):
    StationType.objects.get_or_create(name="Rack")
    bench = Bench.objects.create(sku="CON-T-B", name="BN-T")
    room = Room.objects.create(sku="CON-T-R", name="Room")
    psu = _unit("T-PSU", room_id=room.pk)
    ecu = _unit("T-ECU", bench_id=bench.pk)
    return {"bench": bench, "room": room, "psu": psu, "ecu": ecu}


@pytest.mark.parametrize("batch", ["loan", "reservation"])
def test_a_batch_that_leaves_locks_all_its_connections_in_id_order(committed_lab, batch):
    """One unit after the other would deadlock with a move of the ECU, which locks both connections in id order."""
    lab = committed_lab
    second = _unit("T-PSU2", room_id=lab["room"].pk)
    low, high = _connect(second, lab["ecu"]), _connect(lab["psu"], lab["ecu"])
    now = timezone.now()
    borrower = User.objects.create_user(username="batch-borrower")
    values = {"equipment_ids": (lab["psu"].pk, second.pk), "borrower_id": borrower.pk}
    if batch == "loan":
        loan = LendEquipmentBatchInput(due_at=now + timedelta(days=1), **values)

        def leave():
            return lend_equipment_batch(loan, actor=None)
    else:
        window = {"starts_at": now + timedelta(minutes=5), "ends_at": now + timedelta(days=1)}
        slip = reserve_equipment_batch(ReserveEquipmentBatchInput(**window, **values), actor=None)

        def leave():
            return hand_over_reservation(HandOverReservationInput(batch_id=slip.pk), actor=None)

    with transaction.atomic():
        EquipmentConnection.objects.select_for_update().get(pk=low.pk)
        thread, outcome = _in_thread(leave)
        _wait_until_blocked()
        assert EquipmentConnection.objects.select_for_update(nowait=True).get(pk=high.pk)
    thread.join()
    assert not isinstance(outcome[0], Exception), outcome
    assert set(EquipmentConnection.objects.values_list("end_reason", flat=True)) == {"unit_moved"}


@pytest.mark.parametrize("batch", ["loan", "reservation"])
def test_a_batch_locks_its_placements_in_id_order(committed_lab, batch):
    """In the order of the request it would deadlock with deleting the room, which locks placements in id order."""
    lab = committed_lab
    second = _unit("T-PSU2", room_id=lab["room"].pk)
    low, high = (EquipmentPlacement.objects.get(equipment=unit) for unit in (lab["psu"], second))
    assert low.pk < high.pk
    now = timezone.now()
    borrower = User.objects.create_user(username="batch-borrower")
    values = {"equipment_ids": (second.pk, lab["psu"].pk), "borrower_id": borrower.pk}
    if batch == "loan":
        loan = LendEquipmentBatchInput(due_at=now + timedelta(days=1), **values)

        def leave():
            return lend_equipment_batch(loan, actor=None)
    else:
        window = {"starts_at": now + timedelta(minutes=5), "ends_at": now + timedelta(days=1)}
        slip = reserve_equipment_batch(ReserveEquipmentBatchInput(**window, **values), actor=None)
        hand_over = HandOverReservationInput(batch_id=slip.pk, equipment_ids=values["equipment_ids"])

        def leave():
            return hand_over_reservation(hand_over, actor=None)

    with transaction.atomic():
        EquipmentPlacement.objects.select_for_update().get(pk=low.pk)
        thread, outcome = _in_thread(leave)
        _wait_until_blocked()
        assert EquipmentPlacement.objects.select_for_update(nowait=True).get(pk=high.pk)
    thread.join()
    assert not isinstance(outcome[0], Exception), outcome


def _no_connection_without_two_places():
    for row in EquipmentConnection.objects.filter(disconnected_at__isnull=True):
        placed = EquipmentPlacement.objects.filter(
            equipment_id__in=(row.source_id, row.target_id), unassigned_at__isnull=True
        ).count()
        assert placed == 2


@pytest.mark.parametrize("winner", ["move", "bench_deletion"])
def test_connecting_loses_to_a_unit_that_is_leaving(committed_lab, winner):
    lab = committed_lab
    with transaction.atomic():
        if winner == "move":
            unassign_equipment(UnassignEquipmentInput(equipment_id=lab["ecu"].pk), actor=None)
        else:
            Bench.objects.select_for_update().get(pk=lab["bench"].pk)
            close_placements_for_location(bench_id=lab["bench"].pk, actor=None)
        thread, outcome = _in_thread(lambda: _connect(lab["psu"], lab["ecu"]))
        _wait_until_blocked()
    thread.join()
    assert isinstance(outcome[0], EquipmentNotConnectable)
    assert not EquipmentConnection.objects.exists()


@pytest.mark.parametrize("loser", ["move", "bench_deletion"])
def test_a_unit_that_leaves_after_connecting_ends_the_new_connection(committed_lab, loser):
    lab = committed_lab

    def leave():
        if loser == "move":
            return unassign_equipment(UnassignEquipmentInput(equipment_id=lab["ecu"].pk), actor=None)
        with transaction.atomic():
            return close_placements_for_location(bench_id=lab["bench"].pk, actor=None)

    with transaction.atomic():
        created = _connect(lab["psu"], lab["ecu"])
        thread, outcome = _in_thread(leave)
        _wait_until_blocked()
    thread.join()
    assert not isinstance(outcome[0], Exception), outcome
    created.refresh_from_db()
    assert created.end_reason == EquipmentConnectionEndReason.UNIT_MOVED
    _no_connection_without_two_places()


def test_connecting_twice_at_once_makes_one_connection(committed_lab):
    lab = committed_lab
    with transaction.atomic():
        created = _connect(lab["psu"], lab["ecu"])
        thread, outcome = _in_thread(lambda: _connect(lab["psu"], lab["ecu"]))
        _wait_until_blocked()
    thread.join()
    assert outcome[0] == created
    assert EquipmentConnection.objects.count() == 1


def test_opposite_directions_at_once_leave_one_connection_and_no_deadlock(committed_lab):
    lab = committed_lab
    barrier = threading.Barrier(2)

    def connect(source, target):
        barrier.wait()
        return _connect(source, target)

    runs = [
        _in_thread(lambda: connect(lab["psu"], lab["ecu"])),
        _in_thread(lambda: connect(lab["ecu"], lab["psu"])),
    ]
    for thread, _ in runs:
        thread.join()
    kinds = sorted(type(outcome[0]).__name__ for _, outcome in runs)
    assert kinds == ["EquipmentConnection", "EquipmentConnectionReversed"]


def test_a_bench_with_connected_units_is_still_deleted_the_normal_way(lab, pair):
    """The normal delete keeps its own rule for units on the bench; connections add none."""
    _, ecu, first = pair
    unassign_equipment(UnassignEquipmentInput(equipment_id=ecu.pk), actor=None)
    delete_bench(bench_id=lab["bench"].pk, actor=User.objects.create_user(username="con-bench-admin"))
    first.refresh_from_db()
    assert first.disconnected_at is not None


# QA: rules that no test above would notice when broken ------------------------------------------------


def test_connecting_again_with_another_cable_label_is_a_conflict(pair):
    psu, ecu, _ = pair
    with pytest.raises(EquipmentAlreadyConnected):
        _connect(psu, ecu, cable_label="P-02")


def test_a_connection_keeps_who_made_and_who_ended_it(lab, pair):
    _, ecu, _ = pair
    maker, remover = (User.objects.create_user(username=f"con-{name}") for name in ("maker", "remover"))
    pc = _unit("PC", bench_id=lab["bench"].pk)
    made = connect_equipment(
        ConnectEquipmentInput(source_id=pc.pk, target_id=ecu.pk, connection_type="usb"), actor=maker
    )
    ended = disconnect_equipment(made.pk, actor=remover)
    assert (ended.creator, ended.last_modified_by) == (maker, remover)


def test_moving_from_one_rack_to_another_ends_the_connection(lab, pair):
    psu, _, first = pair
    other = Station.objects.create(sku="CON-S2", name="Other rack", room=lab["room"], rack_units=20)
    place_equipment(PlaceEquipmentInput(equipment_id=psu.pk, station_id=other.pk), actor=None)
    first.refresh_from_db()
    assert first.end_reason == EquipmentConnectionEndReason.UNIT_MOVED


def test_moving_from_one_room_to_another_ends_the_connection(lab):
    first = _connect(psu := _unit("PSU", room_id=lab["room"].pk), _unit("ECU", bench_id=lab["bench"].pk))
    other = Room.objects.create(sku="CON-R2", name="Other room")
    place_equipment(PlaceEquipmentInput(equipment_id=psu.pk, room_id=other.pk), actor=None)
    first.refresh_from_db()
    assert first.end_reason == EquipmentConnectionEndReason.UNIT_MOVED


def test_a_change_within_the_same_room_or_bench_keeps_the_connection(lab):
    first = _connect(psu := _unit("PSU", room_id=lab["room"].pk), ecu := _unit("ECU", bench_id=lab["bench"].pk))
    place_equipment(
        PlaceEquipmentInput(equipment_id=psu.pk, room_id=lab["room"].pk, location_note="By the door"), actor=None
    )
    place_equipment(PlaceEquipmentInput(equipment_id=ecu.pk, bench_id=lab["bench"].pk, position=3), actor=None)
    first.refresh_from_db()
    assert first.disconnected_at is None


def test_closing_a_room_ends_the_connections_of_every_unit_in_it(lab):
    ecu = _unit("ECU", bench_id=lab["bench"].pk)
    rows = [_connect(_unit(f"PSU{n}", room_id=lab["room"].pk), ecu) for n in (1, 2)]
    with transaction.atomic():
        close_placements_for_location(room_id=lab["room"].pk, actor=None)
    for row in rows:
        saved = row.modified
        row.refresh_from_db()
        assert row.end_reason == EquipmentConnectionEndReason.UNIT_MOVED
        assert row.modified > saved


def test_an_end_is_never_before_its_start(lab, pair):
    """Two servers' clocks may differ; the constraint must not turn a move or a disconnect into an error."""
    psu, ecu, moved = pair
    ended = _connect(psu, ecu, source_port="CH2")
    ahead = timezone.now() + timedelta(minutes=5)
    EquipmentConnection.objects.update(connected_at=ahead)
    assert disconnect_equipment(ended.pk, actor=None).disconnected_at == ahead
    _to_a_room(lab, psu)
    moved.refresh_from_db()
    assert moved.disconnected_at == ahead


def test_a_connected_unit_is_protected_as_the_target_too(lab):
    """A device in a room that a unit on the bench drives."""
    first = _connect(_unit("PC", bench_id=lab["bench"].pk), device := _unit("DEV", room_id=lab["room"].pk), "usb")
    with pytest.raises(EquipmentInUse) as error:
        delete_equipment(DeleteEquipmentInput(equipment_id=device.pk), actor=None)
    assert error.value.details == {"blockers": ["connection"]}
    first.refresh_from_db()
    assert first.disconnected_at is None


def test_connecting_loses_to_a_room_that_is_deleted(committed_lab):
    lab = committed_lab
    with transaction.atomic():
        Room.objects.select_for_update().get(pk=lab["room"].pk)
        close_placements_for_location(room_id=lab["room"].pk, actor=None)
        thread, outcome = _in_thread(lambda: _connect(lab["psu"], lab["ecu"]))
        _wait_until_blocked()
    thread.join()
    assert isinstance(outcome[0], EquipmentNotConnectable), outcome
    assert not EquipmentConnection.objects.exists()


def test_connecting_and_deleting_a_unit_at_once(committed_lab):
    """Whoever comes second sees the first: no active connection to a deleted unit."""
    lab = committed_lab
    with transaction.atomic():
        created = _connect(lab["psu"], lab["ecu"])
        thread, outcome = _in_thread(
            lambda: delete_equipment(DeleteEquipmentInput(equipment_id=lab["psu"].pk), actor=None)
        )
        _wait_until_blocked()
    thread.join()
    assert isinstance(outcome[0], EquipmentInUse), outcome

    disconnect_equipment(created.pk, actor=None)
    with transaction.atomic():
        delete_equipment(DeleteEquipmentInput(equipment_id=lab["psu"].pk), actor=None)
        thread, outcome = _in_thread(lambda: _connect(lab["psu"], lab["ecu"]))
        _wait_until_blocked()
    thread.join()
    assert isinstance(outcome[0], ValidationFailed), outcome
    assert set(outcome[0].details or {}) == {"source_id"}
    assert not EquipmentConnection.objects.filter(disconnected_at__isnull=True).exists()


@pytest.mark.parametrize("table", ["equipment", "placement"])
def test_connecting_locks_the_lower_id_first(committed_lab, table):
    """The order that rules out deadlocks: while it waits for the lower row, the higher one is still free."""
    lab = committed_lab
    model, field = (Equipment, "pk") if table == "equipment" else (EquipmentPlacement, "equipment_id")
    low, high = model.objects.filter(**{f"{field}__in": (lab["psu"].pk, lab["ecu"].pk)}).order_by("pk")
    with transaction.atomic():
        model.objects.select_for_update().get(pk=low.pk)
        # The higher unit is named first, so locking in the order of the request would show.
        thread, outcome = _in_thread(lambda: _connect(lab["ecu"], lab["psu"]))
        _wait_until_blocked()
        assert model.objects.select_for_update(nowait=True).get(pk=high.pk)
    thread.join()
    assert isinstance(outcome[0], EquipmentConnection), outcome


def test_a_move_locks_the_connections_in_id_order(committed_lab):
    """Two units that leave at once may share connections; the same order keeps them from a deadlock."""
    lab = committed_lab
    low, high = (_connect(lab["psu"], lab["ecu"], source_port=port) for port in ("CH1", "CH2"))
    with transaction.atomic():
        EquipmentConnection.objects.select_for_update().get(pk=low.pk)
        thread, outcome = _in_thread(
            lambda: unassign_equipment(UnassignEquipmentInput(equipment_id=lab["ecu"].pk), actor=None)
        )
        _wait_until_blocked()
        assert EquipmentConnection.objects.select_for_update(nowait=True).get(pk=high.pk)
    thread.join()
    assert not isinstance(outcome[0], Exception), outcome
    assert not EquipmentConnection.objects.filter(disconnected_at__isnull=True).exists()


@pytest.mark.parametrize("first", ["disconnect", "move"])
def test_the_first_end_of_a_connection_is_kept(committed_lab, first):
    """A user disconnects while the unit moves: the second one must not overwrite the reason."""
    lab = committed_lab
    created = _connect(lab["psu"], lab["ecu"])

    def disconnect():
        return disconnect_equipment(created.pk, actor=None)

    def move():
        return unassign_equipment(UnassignEquipmentInput(equipment_id=lab["ecu"].pk), actor=None)

    winner, loser = (disconnect, move) if first == "disconnect" else (move, disconnect)
    with transaction.atomic():
        winner()
        thread, outcome = _in_thread(loser)
        _wait_until_blocked()
    thread.join()
    assert not isinstance(outcome[0], Exception), outcome
    created.refresh_from_db()
    assert created.end_reason == ("removed" if first == "disconnect" else "unit_moved")


def test_an_edit_that_waited_for_a_disconnect_is_refused(committed_lab):
    lab = committed_lab
    created = _connect(lab["psu"], lab["ecu"])
    with transaction.atomic():
        disconnect_equipment(created.pk, actor=None)
        thread, outcome = _in_thread(lambda: update_connection(created.pk, {"note": "Too late"}, actor=None))
        _wait_until_blocked()
    thread.join()
    assert isinstance(outcome[0], EquipmentConnectionEnded), outcome
    created.refresh_from_db()
    assert created.note == ""
