from django.core.exceptions import ObjectDoesNotExist
from django.db import IntegrityError
from django.urls import path
from drf_spectacular.utils import extend_schema
from rest_framework import serializers as s
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from core.common.domain.errors import Conflict

from .application import execute
from .contracts import KeyOverview
from .queries import overview


class KeyCommand(s.Serializer):
    fields_needed = {
        "locker": "name location count",
        "assign": "slot code name category",
        "book": "slot start end",
        "cancel": "slot booking",
        "checkout": "slot",
        "return": "slot loan",
        "toggle": "slot enabled",
    }
    action = s.CharField(help_text=", ".join(fields_needed))
    request_id = s.UUIDField()
    name = s.CharField(max_length=100, required=False)
    location = s.CharField(max_length=120, required=False)
    count = s.IntegerField(min_value=1, max_value=500, required=False)
    slot = s.IntegerField(min_value=1, required=False)
    code = s.CharField(max_length=50, required=False)
    category = s.CharField(max_length=40, required=False)
    start = s.DateTimeField(required=False)
    end = s.DateTimeField(required=False)
    due = s.DateTimeField(required=False)
    booking = s.IntegerField(min_value=1, required=False)
    loan = s.IntegerField(min_value=1, required=False)
    holder = s.CharField(max_length=150, required=False)
    enabled = s.BooleanField(required=False)

    def validate(self, attrs):
        if attrs["action"] not in self.fields_needed:
            raise s.ValidationError("Unknown key action.")
        required = self.fields_needed[attrs["action"]].split()
        if attrs["action"] == "checkout":
            required += ["booking"] if "booking" in attrs else ["holder", "due"]
        if set(attrs) != set(required + ["action", "request_id"]):
            raise s.ValidationError("Check required fields.")
        return attrs


class Keys(APIView):
    permission_classes = [IsAuthenticated]

    @extend_schema(responses={200: KeyOverview}, tags=["Keys"])
    def get(self, request):
        return Response(KeyOverview(overview(request.user)).data)

    @extend_schema(request=KeyCommand, responses={204: None}, tags=["Keys"])
    def post(self, request):
        command = KeyCommand(data=request.data)
        command.is_valid(raise_exception=True)
        try:
            execute(request.user, command.validated_data)
        except ObjectDoesNotExist as exc:
            raise Conflict("Record unavailable. Refresh and try again.") from exc
        except IntegrityError as exc:
            if getattr(exc.__cause__, "sqlstate", None) not in ("23505", "23P01"):
                raise
            raise Conflict("Conflicting reservation, slot or identifier.") from exc
        return Response(status=204)


urlpatterns = [path("keys", Keys.as_view(), name="keys")]
