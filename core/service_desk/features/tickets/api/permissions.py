"""Permission classes for Service Desk API views."""

from rest_framework.permissions import BasePermission
from rest_framework.request import Request
from rest_framework.views import APIView

from core.service_desk.features.tickets.application.policies import (
    is_service_desk_admin,
    is_service_desk_agent,
)


class IsServiceDeskAdmin(BasePermission):
    """Allows access only to service desk administrators."""

    def has_permission(self, request: Request, view: APIView) -> bool:
        return bool(request.user and request.user.is_authenticated and is_service_desk_admin(request.user))


class IsServiceDeskAgent(BasePermission):
    """Allows access to service desk agents and administrators."""

    def has_permission(self, request: Request, view: APIView) -> bool:
        return bool(request.user and request.user.is_authenticated and is_service_desk_agent(request.user))


class IsServiceDeskRequester(BasePermission):
    """Allows access to any authenticated requester."""

    def has_permission(self, request: Request, view: APIView) -> bool:
        return bool(request.user and request.user.is_authenticated)
