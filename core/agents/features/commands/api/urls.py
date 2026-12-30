"""Routes for agent commands: operator routes under /api/agents, signed agent routes under /agent."""

from django.urls import path

from .views import (
    AgentCommandCancelAPIView,
    AgentCommandClaimAPIView,
    AgentCommandDetailAPIView,
    AgentCommandKeysAPIView,
    AgentCommandListCreateAPIView,
    AgentCommandReportAPIView,
)

urlpatterns = [
    path("api/agents/<int:agent_id>/commands", AgentCommandListCreateAPIView.as_view(), name="agent-command-list"),
    path(
        "api/agents/<int:agent_id>/commands/<uuid:command_id>",
        AgentCommandDetailAPIView.as_view(),
        name="agent-command-detail",
    ),
    path(
        "api/agents/<int:agent_id>/commands/<uuid:command_id>/actions/cancel",
        AgentCommandCancelAPIView.as_view(),
        name="agent-command-cancel",
    ),
    path("agent/commands/actions/claim", AgentCommandClaimAPIView.as_view(), name="agent-command-claim"),
    path(
        "agent/commands/<uuid:command_id>/actions/report",
        AgentCommandReportAPIView.as_view(),
        name="agent-command-report",
    ),
    path("agent/command-keys", AgentCommandKeysAPIView.as_view(), name="agent-command-keys"),
]
