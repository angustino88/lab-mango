"""ProjectAutoSchema documents shared problem responses (resp DOC-2) without replacing declared ones."""

from django.urls import path
from drf_spectacular.generators import SchemaGenerator
from drf_spectacular.utils import OpenApiResponse, extend_schema
from rest_framework import serializers
from rest_framework.permissions import BasePermission
from rest_framework.response import Response
from rest_framework.views import APIView


class _RoleCheck(BasePermission):
    def has_permission(self, request, view):
        return False


class _Body(serializers.Serializer):
    name = serializers.CharField()


class _Declared(APIView):
    permission_classes = [_RoleCheck]

    @extend_schema(
        request=_Body,
        responses={200: _Body, 422: OpenApiResponse(description="Feature-specific validation description.")},
    )
    def post(self, request):
        return Response({})


class _Wildcard(APIView):
    permission_classes = [_RoleCheck]

    @extend_schema(request=_Body, responses={200: _Body, "4XX": OpenApiResponse(description="Any client error.")})
    def post(self, request):
        return Response({})


def _responses(view):
    document = SchemaGenerator(patterns=[path("things/<int:pk>", view.as_view())]).get_schema(public=True)
    return document["paths"]["/things/{id}"]["post"]["responses"]


def test_shared_statuses_are_added_and_declared_ones_kept():
    responses = _responses(_Declared)
    assert set(responses) == {"200", "400", "401", "403", "404", "415", "422", "429"}
    assert responses["422"]["description"] == "Feature-specific validation description."
    assert "SEC-10" in responses["429"]["description"]
    assert list(responses) == sorted(responses)


def test_a_declared_status_range_suppresses_the_shared_statuses():
    assert set(_responses(_Wildcard)) == {"200", "4XX"}
