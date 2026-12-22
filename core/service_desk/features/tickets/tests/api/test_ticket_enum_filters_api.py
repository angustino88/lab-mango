"""Ticket list enum filters (audit F15): an unknown value is a 400, not an empty page (QRY-1).

The date windows (audit F16) are main's ``<field>_gte`` / ``<field>_lt`` filters and are not changed here.
"""

import pytest

from core.service_desk.models import Ticket

TICKETS = "/api/service-desk/tickets"


def _ticket(client, setup, subject):
    res = client.post(
        TICKETS, {"subject": subject, "description": "Desc", "category_id": setup["category"].id}, format="json"
    )
    assert res.status_code == 201, res.content
    return res.json()["data"]["key"]


def _keys(res):
    assert res.status_code == 200, res.content
    return {row["key"] for row in res.json()["data"]}


@pytest.mark.django_db
class TestEnumFilters:
    @pytest.mark.parametrize(
        "param", ["system_state", "ticket_type", "source", "impact", "urgency", "resolution_code"]
    )
    def test_unknown_enum_value_is_400(self, param, service_desk_setup, agent_client):
        res = agent_client.get(TICKETS, {param: "not-a-value"})
        assert res.status_code == 400, res.content
        error = res.json()["error"]
        assert {item["field"]: item["code"] for item in error["details"]}.get(param) == "invalid_choice", error

    def test_known_enum_value_filters(self, service_desk_setup, agent_client):
        key = _ticket(agent_client, service_desk_setup, "Enum")
        Ticket.objects.filter(key=key).update(impact="1")
        assert key in _keys(agent_client.get(TICKETS, {"impact": "1"}))
        assert key not in _keys(agent_client.get(TICKETS, {"impact": "3"}))
