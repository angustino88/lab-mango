"""Shared service desk fixtures for feature tests (defined once in ``core/service_desk/tests/conftest.py``)."""

from core.service_desk.tests.conftest import (
    admin_client,
    admin_user,
    agent_client,
    agent_user,
    requester_client,
    requester_user,
    service_desk_setup,
)

# Re-exported so pytest finds the fixtures by name in this test tree.
__all__ = [
    "admin_client",
    "admin_user",
    "agent_client",
    "agent_user",
    "requester_client",
    "requester_user",
    "service_desk_setup",
]
