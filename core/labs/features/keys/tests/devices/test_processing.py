"""Reconciling device reports with reservations and custody (application layer)."""

import json
from datetime import timedelta

import pytest
from django.utils.dateparse import parse_datetime

from core.labs.features.keys.application import (
    ResolveObservationInput,
    process_device_observations,
    resolve_device_observation,
    store_device_events,
)
from core.labs.features.keys.application.adapters import SimulatorAdapter
from core.labs.features.keys.exceptions import KeyDeviceDisabled, KeyObservationNotInReview, KeyPermissionDenied
from core.labs.models.keys import (
    KeyBooking,
    KeyDeviceMode,
    KeyDeviceObservation,
    KeyEvent,
    KeyLoan,
    KeyObservationStatus,
)

pytestmark = pytest.mark.django_db


def feed(device, *items):
    events = list(SimulatorAdapter().parse_webhook(body=json.dumps({"events": list(items)}).encode()))
    stored = store_device_events(device_id=device.pk, events=events)
    process_device_observations(device_id=device.pk)
    return stored


def last(device):
    return KeyDeviceObservation.objects.filter(device=device).order_by("-id").first()


def book(key, owner, start, end):
    return KeyBooking.objects.create(key=key, owner=owner, starts_at=start, ends_at=end)


class TestRemoval:
    def test_booked_person_opens_the_loan_from_the_reservation(self, device, key, member, at, event):
        booking = book(key, member, at(minutes=5), at(hours=2))
        feed(device, event(occurred_at=at()))
        observation = last(device)
        assert (observation.status, observation.outcome) == ("applied", "opened_from_booking")
        loan = KeyLoan.objects.get(key=key, closed_at__isnull=True)
        assert (loan.booking, loan.holder, loan.due_at) == (booking, member, booking.ends_at)
        assert observation.loan == loan
        audit = KeyEvent.objects.get(action="checked_out")
        assert audit.actor is None and audit.actor_name == "Locker Main cabinet"
        assert audit.details["source"] == "device"

    def test_outside_the_early_pickup_window_needs_review(self, device, key, member, at, event):
        book(key, member, at(hours=1), at(hours=2))
        feed(device, event(occurred_at=at()))
        observation = last(device)
        assert (observation.status, observation.outcome) == ("needs_review", "no_reservation")
        loan = KeyLoan.objects.get(key=key, closed_at__isnull=True)
        assert loan.booking is None and loan.holder == member
        assert loan.due_at == at() + timedelta(minutes=1)

    def test_unknown_person_still_records_custody(self, device, key, at, event):
        feed(device, event(person="U-404", occurred_at=at()))
        assert last(device).outcome == "unknown_person"
        loan = KeyLoan.objects.get(key=key, closed_at__isnull=True)
        assert loan.holder is None and loan.holder_name == "Unidentified (Main cabinet)"

    @pytest.mark.parametrize(
        ("changes", "outcome"),
        [({"slot": "P99"}, "unknown_slot"), ({"tag": "T-404"}, "unknown_tag"), ({"tag": "T-2"}, "wrong_slot")],
    )
    def test_unmapped_identifiers_need_review_without_custody(self, device, event, changes, outcome):
        feed(device, event(**changes))
        assert (last(device).status, last(device).outcome) == ("needs_review", outcome)
        assert not KeyLoan.objects.exists()

    def test_slot_alone_identifies_the_key_when_no_tag_is_sent(self, device, key, member, at, event):
        book(key, member, at(), at(hours=1))
        feed(device, event(tag="", occurred_at=at()))
        assert last(device).outcome == "opened_from_booking"

    def test_repeat_by_the_same_holder_is_already_recorded(self, device, key, member, at, event):
        book(key, member, at(), at(hours=1))
        feed(device, event(occurred_at=at()), event(occurred_at=at(minutes=1)))
        assert last(device).outcome == "already_recorded"
        assert KeyLoan.objects.count() == 1

    def test_removal_while_out_to_someone_else_needs_review(self, device, key, operator, at, event):
        KeyLoan.objects.create(key=key, holder=operator, holder_name="Olga", checked_out_at=at(), due_at=at(hours=1))
        feed(device, event(occurred_at=at(minutes=1)))
        assert (last(device).status, last(device).outcome) == ("needs_review", "already_out")


class TestReturn:
    def test_return_closes_the_open_loan(self, device, key, member, at, event):
        book(key, member, at(), at(hours=1))
        feed(device, event(occurred_at=at()), event("key_returned", occurred_at=at(minutes=30)))
        loan = KeyLoan.objects.get(key=key)
        assert (loan.closed_at, loan.close_reason) == (at(minutes=30), "returned")
        assert last(device).outcome == "closed_loan"
        assert KeyEvent.objects.filter(action="returned").count() == 1

    def test_return_without_a_loan_changes_nothing(self, device, event):
        feed(device, event("key_returned"))
        assert (last(device).status, last(device).outcome) == ("ignored", "already_returned")


class TestModesAndOrdering:
    def test_observe_mode_evaluates_without_changing_custody(self, device, key, member, at, event):
        device.mode = KeyDeviceMode.OBSERVE
        device.save()
        book(key, member, at(), at(hours=1))
        feed(device, event(occurred_at=at()))
        assert (last(device).status, last(device).outcome) == ("observed", "would_opened_from_booking")
        assert not KeyLoan.objects.exists() and not KeyEvent.objects.exists()

    def test_disabled_device_refuses_reports(self, device, event):
        device.mode = KeyDeviceMode.DISABLED
        device.save()
        with pytest.raises(KeyDeviceDisabled):
            feed(device, event())
        assert not KeyDeviceObservation.objects.exists()

    def test_status_reports_change_nothing(self, device, event):
        feed(device, event("door_opened"))
        assert (last(device).status, last(device).outcome) == ("ignored", "no_custody_change")

    def test_reports_apply_in_device_time_order(self, device, key, member, at, event):
        book(key, member, at(), at(hours=1))
        feed(device, event("key_returned", occurred_at=at(minutes=20)), event(occurred_at=at()))
        assert KeyLoan.objects.get(key=key).closed_at == at(minutes=20)

    def test_sequence_gap_and_late_report_need_review(self, device, at, event):
        feed(device, event("door_opened", sequence=10, occurred_at=at()))
        feed(device, event(sequence=12, occurred_at=at(minutes=1)))
        assert (last(device).status, last(device).outcome) == ("needs_review", "sequence_gap")
        feed(device, event("key_returned", sequence=11, occurred_at=at(minutes=2)))
        assert last(device).outcome == "out_of_order"
        device.refresh_from_db()
        assert device.last_sequence == 12
        assert not KeyLoan.objects.exists()


class TestStore:
    def test_redelivery_is_stored_once_and_changed_content_is_a_conflict(self, device, event, at):
        first = event(event_id="same", occurred_at=at())
        assert feed(device, first).stored == 1
        again = feed(device, first)
        assert (again.stored, again.duplicates, again.conflicts) == (0, 1, [])
        changed = feed(device, {**first, "slot": "P02"})
        assert (changed.stored, changed.duplicates, changed.conflicts) == (0, 0, ["same"])
        assert KeyDeviceObservation.objects.count() == 1
        device.refresh_from_db()
        assert device.last_event_at == parse_datetime(first["occurred_at"])


class TestResolve:
    def test_operator_resolves_a_review_item(self, device, operator, event):
        feed(device, event(slot="P99"))
        observation = resolve_device_observation(
            actor=operator, data=ResolveObservationInput(observation_id=last(device).pk, note=" Checked on site ")
        )
        assert observation.status == KeyObservationStatus.RESOLVED
        assert (observation.resolved_by, observation.resolution_note) == (operator, "Checked on site")
        with pytest.raises(KeyObservationNotInReview):
            resolve_device_observation(actor=operator, data=ResolveObservationInput(observation.pk, "again"))

    def test_member_cannot_resolve(self, device, member, event):
        feed(device, event(slot="P99"))
        with pytest.raises(KeyPermissionDenied):
            resolve_device_observation(actor=member, data=ResolveObservationInput(last(device).pk, "x"))
