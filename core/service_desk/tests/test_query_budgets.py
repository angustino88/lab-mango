"""Query budgets for the service desk lists and lookups (PRF-2, audit F34/F35 follow-up).

Each read is counted with a few rows and with more rows: the number of queries must not grow with the rows,
so a page never runs one query per item (N+1).
"""

import pytest
from django.db import connection
from django.test.utils import CaptureQueriesContext

from core.service_desk.models import TicketLabel

API = "/api/service-desk"
TICKETS = f"{API}/tickets"


def _count(client, path, params=None):
    client.get(path, params or {})  # warm per-process caches (settings, permissions) before counting
    with CaptureQueriesContext(connection) as ctx:
        res = client.get(path, params or {})
    assert res.status_code == 200, res.content
    return len(ctx.captured_queries)


def _ticket(client, setup):
    body = {"subject": "Budget", "description": "Desc", "category_id": setup["category"].id}
    res = client.post(TICKETS, body, format="json")
    assert res.status_code == 201, res.content
    return res.json()["data"]["key"]


def _comment(client, key, n):
    for idx in range(n):
        res = client.post(f"{TICKETS}/{key}/comments", {"body": f"Note {idx}"}, format="json")
        assert res.status_code == 201, res.content


@pytest.mark.django_db
class TestTicketSubListBudgets:
    def test_comments_and_activity_do_not_grow_with_rows(self, service_desk_setup, agent_client):
        key = _ticket(agent_client, service_desk_setup)
        _comment(agent_client, key, 1)
        comments_few = _count(agent_client, f"{TICKETS}/{key}/comments")
        activity_few = _count(agent_client, f"{TICKETS}/{key}/activity")

        _comment(agent_client, key, 6)
        assert _count(agent_client, f"{TICKETS}/{key}/comments") == comments_few
        assert _count(agent_client, f"{TICKETS}/{key}/activity") == activity_few

    def test_ticket_list_does_not_grow_with_rows(self, service_desk_setup, agent_client):
        _ticket(agent_client, service_desk_setup)
        few = _count(agent_client, TICKETS)
        for _ in range(5):
            _ticket(agent_client, service_desk_setup)
        assert _count(agent_client, TICKETS) == few


@pytest.mark.django_db
class TestLookupBudgets:
    def test_label_options_and_admin_labels_do_not_grow_with_rows(self, service_desk_setup, admin_client):
        TicketLabel.objects.create(name="budget-0")
        options_few = _count(admin_client, f"{API}/labels/options", {"q": "budget"})
        admin_few = _count(admin_client, f"{API}/labels")

        TicketLabel.objects.bulk_create(TicketLabel(name=f"budget-{idx}") for idx in range(1, 8))
        assert _count(admin_client, f"{API}/labels/options", {"q": "budget"}) == options_few
        assert _count(admin_client, f"{API}/labels") == admin_few

    @pytest.mark.parametrize("path", ["categories", "priorities", "statuses", "admin/transitions", "teams"])
    def test_admin_lists_stay_within_budget(self, path, service_desk_setup, admin_client):
        # Seeded configuration only; the budget guards against per-row lookups creeping in.
        assert _count(admin_client, f"{API}/{path}") <= 8
