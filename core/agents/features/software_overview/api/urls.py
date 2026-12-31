"""Operator route of the software overview."""

from django.urls import path

from .views import SoftwareOverviewAPIView

urlpatterns = [path("api/software-overview", SoftwareOverviewAPIView.as_view(), name="software-overview")]
