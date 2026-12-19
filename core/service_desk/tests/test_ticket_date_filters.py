"""Ticket list date and enum filters (audit F15, F16; ADR 003).

Each date pair is a half-open window: ``<field>_after`` keeps rows at or after the bound and
``<field>_before`` keeps rows strictly before it. A date-only value means midnight in the server
time zone. Blank, malformed, naive, equal and reversed bounds are 400; so are unknown enum values.
"""

from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

import pytest
from django.conf import settings

from core.service_desk.models import Ticket

TICKETS = "/api/service-desk/tickets"
LOCAL = ZoneInfo(settings.TIME_ZONE)


def _ticket(client, setup, subject):
    res = client.post(
        TICKETS, {"subject": subject, "description": "Desc", "category_id": setup["category"].id}, format="json"
    )
    assert res.status_code == 201, res.content
    return res.json()["data"]["key"]


def _keys(res):
    assert res.status_code == 200, res.content
    return {row["key"] for row in res.json()["data"]}


def _bad(res, field, code):
    assert res.status_code == 400, res.content
    error = res.json()["error"]
    fields = {item["field"]: item["code"] for item in error["details"]}
    assert fields.get(field) == code, error
    return error


@pytest.fixture
def dated(service_desk_setup, agent_client):
    """Three tickets created at local midnight on 1, 2 and 3 Dec 2026."""
    keys = {}
    for day in (1, 2, 3):
        key = _ticket(agent_client, service_desk_setup, f"Day {day}")
        Ticket.objects.filter(key=key).update(created_at=datetime(2026, 12, day, tzinfo=LOCAL))
        keys[day] = key
    return keys


@pytest.mark.django_db
class TestHalfOpenWindows:
    def test_before_is_exclusive(self, dated, agent_client):
        res = agent_client.get(TICKETS, {"created_after": "2026-12-01", "created_before": "2026-12-03"})
        assert _keys(res) == {dated[1], dated[2]}

    def test_after_is_inclusive_and_bounds_are_independent(self, dated, agent_client):
        assert _keys(agent_client.get(TICKETS, {"created_after": "2026-12-02"})) == {dated[2], dated[3]}
        assert _keys(agent_client.get(TICKETS, {"created_before": "2026-12-02"})) == {dated[1]}

    def test_datetime_bounds_are_instants(self, dated, agent_client):
        midnight_utc = datetime(2026, 12, 2, tzinfo=LOCAL).astimezone(ZoneInfo("UTC"))
        exact = midnight_utc.strftime("%Y-%m-%dT%H:%M:%SZ")
        later = (midnight_utc + timedelta(seconds=1)).strftime("%Y-%m-%dT%H:%M:%SZ")
        assert _keys(agent_client.get(TICKETS, {"created_before": exact})) == {dated[1]}
        assert _keys(agent_client.get(TICKETS, {"created_before": later})) == {dated[1], dated[2]}

    def test_other_pairs_use_the_same_window(self, dated, agent_client):
        Ticket.objects.filter(key=dated[2]).update(
            updated_at=datetime(2026, 12, 5, tzinfo=LOCAL), resolution_due_at=datetime(2026, 12, 6, tzinfo=LOCAL)
        )
        assert dated[2] not in _keys(agent_client.get(TICKETS, {"updated_before": "2026-12-05"}))
        assert dated[2] in _keys(
            agent_client.get(TICKETS, {"updated_after": "2026-12-05", "updated_before": "2026-12-06"})
        )
        assert _keys(
            agent_client.get(TICKETS, {"resolution_due_after": "2026-12-06", "resolution_due_before": "2026-12-07"})
        ) == {dated[2]}


@pytest.mark.django_db
class TestInvalidBounds:
    @pytest.mark.parametrize("pair", ["created", "updated", "resolution_due"])
    def test_equal_and_reversed_bounds_fail_on_before(self, pair, service_desk_setup, agent_client):
        for after, before in (("2026-12-02", "2026-12-02"), ("2026-12-03", "2026-12-02")):
            res = agent_client.get(TICKETS, {f"{pair}_after": after, f"{pair}_before": before})
            _bad(res, f"{pair}_before", "invalid_range")

    @pytest.mark.parametrize("pair", ["created", "updated", "resolution_due"])
    def test_blank_bounds_are_rejected(self, pair, service_desk_setup, agent_client):
        _bad(agent_client.get(f"{TICKETS}?{pair}_before="), f"{pair}_before", "blank")

    @pytest.mark.parametrize("value", ["2026-02-30", "2026-12-02T10:00:00", "02/12/2026", "2026-12-02 10:00Z"])
    def test_malformed_or_naive_values_are_rejected(self, value, service_desk_setup, agent_client):
        _bad(agent_client.get(TICKETS, {"created_after": value}), "created_after", "invalid_format")

    def test_repeated_bound_is_rejected(self, service_desk_setup, agent_client):
        res = agent_client.get(f"{TICKETS}?created_after=2026-12-01&created_after=2026-12-02")
        assert res.status_code == 400, res.content


@pytest.mark.django_db
class TestEnumFilters:
    @pytest.mark.parametrize(
        "param", ["system_state", "ticket_type", "source", "impact", "urgency", "resolution_code"]
    )
    def test_unknown_enum_value_is_400(self, param, service_desk_setup, agent_client):
        _bad(agent_client.get(TICKETS, {param: "not-a-value"}), param, "invalid_choice")

    def test_known_enum_value_filters(self, service_desk_setup, agent_client):
        key = _ticket(agent_client, service_desk_setup, "Enum")
        Ticket.objects.filter(key=key).update(impact="1")
        assert key in _keys(agent_client.get(TICKETS, {"impact": "1"}))
        assert key not in _keys(agent_client.get(TICKETS, {"impact": "3"}))
