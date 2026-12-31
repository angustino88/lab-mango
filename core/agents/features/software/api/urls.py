"""Routes of the software feature: operator routes under /api, the signed agent route under /agent."""

from django.urls import path

from .views import (
    AgentSoftwareAPIView,
    AgentSoftwareReportAPIView,
    SoftwareCatalogAPIView,
    SoftwareComputerListAPIView,
    SoftwarePackageDetailAPIView,
    SoftwarePackageListAPIView,
)

urlpatterns = [
    path("api/software-packages", SoftwarePackageListAPIView.as_view(), name="software-package-list"),
    path("api/software-packages/<int:pk>", SoftwarePackageDetailAPIView.as_view(), name="software-package-detail"),
    path("api/software-computers", SoftwareComputerListAPIView.as_view(), name="software-computer-list"),
    path("api/software-catalog", SoftwareCatalogAPIView.as_view(), name="software-catalog"),
    path("api/agents/<int:agent_id>/software", AgentSoftwareAPIView.as_view(), name="agent-software"),
    path("agent/software", AgentSoftwareReportAPIView.as_view(), name="agent-software-report"),
]
