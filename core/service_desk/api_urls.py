"""URL module aggregator for the service_desk app."""

from django.urls import include, path

urlpatterns = [
    path("service-desk/", include("core.service_desk.features.tickets.urls")),
]

__all__ = ("urlpatterns",)
