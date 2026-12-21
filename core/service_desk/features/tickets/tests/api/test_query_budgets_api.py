"""Query budgets for the service desk lists, item reads and lookups (PRF-2, query-performance section 2).

Each read runs a fixed number of queries with three or more rows, each with its related rows, so a page never runs
one query per item (N+1). The first request warms per-process caches (settings, permissions) before counting.
"""

import pytest
from django.core.files.uploadedfile import SimpleUploadedFile

from core.service_desk.models import (
    CannedResponse,
    ServiceDeskTeam,
    TicketCategory,
    TicketLabel,
    TicketPriority,
    TicketStatus,
    TicketStatusTransition,
)

API = "/api/service-desk"
TICKETS = f"{API}/tickets"
ROWS = 3


def _ticket(client, setup, subject="Budget"):
    body = {"subject": subject, "description": "Desc", "category_id": setup["category"].id}
    res = client.post(TICKETS, body, format="json")
    assert res.status_code == 201, res.content
    return res.json()["data"]["key"]


def _within(client, path, budget, django_assert_num_queries, params=None, rows=ROWS):
    client.get(path, params or {})
    with django_assert_num_queries(budget):
        res = client.get(path, params or {})
    assert res.status_code == 200, res.content
    data = res.json()["data"]
    if isinstance(data, list):
        assert len(data) >= rows, data
    return data


@pytest.fixture
def busy_ticket(service_desk_setup, agent_client, agent_user):
    """A ticket with three comments, three attachments and three links, each with its author or target."""
    key = _ticket(agent_client, service_desk_setup)
    ids = {"comments": [], "attachments": [], "links": []}
    for idx in range(ROWS):
        res = agent_client.post(f"{TICKETS}/{key}/comments", {"body": f"Note {idx}"}, format="json")
        ids["comments"].append(res.json()["data"]["id"])
        upload = SimpleUploadedFile(f"f{idx}.txt", b"abc", content_type="text/plain")
        res = agent_client.post(f"{TICKETS}/{key}/attachments", {"file": upload}, format="multipart")
        ids["attachments"].append(res.json()["data"]["id"])
        other = _ticket(agent_client, service_desk_setup, f"Other {idx}")
        res = agent_client.post(
            f"{TICKETS}/{key}/links", {"target_key": other, "link_type": "relates_to"}, format="json"
        )
        assert res.status_code == 201, res.content
        ids["links"].append(res.json()["data"]["id"])
    return key, ids


@pytest.fixture
def configuration(service_desk_setup, agent_user):
    """Three or more rows in every admin list, with their related rows."""
    previous = None
    for idx in range(ROWS):
        team = ServiceDeskTeam.objects.create(name=f"Team {idx}", code=f"team-{idx}", lead=agent_user)
        team.members.add(agent_user)
        TicketLabel.objects.create(name=f"budget-{idx}")
        CannedResponse.objects.create(title=f"Reply {idx}", body="Hi {{requester_name}}", team=team)
        TicketCategory.objects.create(
            name=f"Category {idx}", code=f"category-{idx}", default_team=team, default_assignee=agent_user
        )
        TicketPriority.objects.create(
            name=f"Priority {idx}", rank=50 + idx, response_target_minutes=60, resolution_target_minutes=600
        )
        status = TicketStatus.objects.create(name=f"Budget status {idx}", system_state="active", sort_order=50 + idx)
        if previous is not None:
            TicketStatusTransition.objects.create(from_status=previous, to_status=status)
        TicketStatusTransition.objects.create(from_status=status, to_status=service_desk_setup["status_open"])
        previous = status
    return service_desk_setup


@pytest.mark.django_db
class TestTicketReadBudgets:
    def test_ticket_list(self, busy_ticket, agent_client, django_assert_num_queries):
        _within(agent_client, TICKETS, 4, django_assert_num_queries)

    @pytest.mark.parametrize(("path", "budget"), [("comments", 10), ("activity", 10), ("links", 10)])
    def test_ticket_sub_lists(self, path, budget, busy_ticket, agent_client, django_assert_num_queries):
        key, _ = busy_ticket
        _within(agent_client, f"{TICKETS}/{key}/{path}", budget, django_assert_num_queries)

    @pytest.mark.parametrize(("kind", "budget"), [("comments", 2), ("attachments", 2), ("links", 2)])
    def test_ticket_child_items(self, kind, budget, busy_ticket, agent_client, django_assert_num_queries):
        key, ids = busy_ticket
        _within(agent_client, f"{TICKETS}/{key}/{kind}/{ids[kind][-1]}", budget, django_assert_num_queries)

    def test_canned_responses_rendered_for_a_ticket(
        self, busy_ticket, configuration, agent_client, django_assert_num_queries
    ):
        key, _ = busy_ticket
        CannedResponse.objects.bulk_create(CannedResponse(title=f"All {idx}", body="Hi") for idx in range(ROWS))
        _within(agent_client, f"{API}/canned-responses", 11, django_assert_num_queries, {"ticket": key})


@pytest.mark.django_db
class TestConfigurationReadBudgets:
    @pytest.mark.parametrize(
        ("path", "budget"),
        [
            ("categories", 2),
            ("priorities", 2),
            ("statuses", 2),
            ("admin/transitions", 2),
            ("teams", 3),
            ("labels", 2),
            ("admin/canned-responses", 2),
        ],
    )
    def test_admin_lists(self, path, budget, configuration, admin_client, django_assert_num_queries):
        _within(admin_client, f"{API}/{path}", budget, django_assert_num_queries)

    @pytest.mark.parametrize(
        ("path", "model", "budget"),
        [
            ("teams", ServiceDeskTeam, 2),
            ("labels", TicketLabel, 1),
            ("admin/canned-responses", CannedResponse, 1),
        ],
    )
    def test_admin_items(self, path, model, budget, configuration, admin_client, django_assert_num_queries):
        record = model.objects.order_by("-pk").first()
        _within(admin_client, f"{API}/{path}/{record.pk}", budget, django_assert_num_queries)

    def test_label_options(self, configuration, admin_client, django_assert_num_queries):
        _within(admin_client, f"{API}/labels/options", 1, django_assert_num_queries, {"q": "budget"})
