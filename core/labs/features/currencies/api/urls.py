"""URL configuration for the currencies HTTP API."""

from django.urls import path

from .views import CurrencyOptionsAPIView

urlpatterns = [
    path("currencies", CurrencyOptionsAPIView.as_view(), name="currency-options"),
]
