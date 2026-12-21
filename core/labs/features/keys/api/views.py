"""Key locker HTTP adapters; each handler validates input and calls one command or selector."""

from collections.abc import Callable
from typing import Any
from uuid import UUID

from drf_spectacular.extensions import OpenApiAuthenticationExtension
from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import OpenApiParameter
from rest_framework.authentication import BaseAuthentication
from rest_framework.permissions import BasePermission
from rest_framework.response import Response

from core.common.api.api_views import AppListAPIView
from core.common.api.pagination import PageNumberQuerySerializer
from core.common.domain.errors import BadRequest
from core.labs.features.base import CommandAPIView, operation
from core.labs.features.base.access import KEY_BOOKING_ACCESS, KEY_INVENTORY_ACCESS, KEY_OPERATIONS_ACCESS
from core.labs.features.keys.application import (
    AssignKeyInput,
    CancelKeyBookingInput,
    CheckOutKeyInput,
    CloseKeyLoanInput,
    CreateKeyBookingInput,
    CreateKeyLockerInput,
    IdempotentWriteResult,
    ResolveObservationInput,
    UpdateKeyInput,
    assign_key,
    booking_policy,
    can_manage_keys,
    cancel_key_booking,
    check_out_key,
    close_key_loan,
    create_key_booking,
    create_key_locker,
    receive_device_webhook,
    resolve_device_observation,
    run_idempotent_key_write,
    update_key,
)
from core.labs.features.keys.queries import (
    get_key_booking,
    get_key_device_observation,
    get_key_loan,
    get_key_locker_board,
    get_lab_key,
    get_written_key_booking,
    list_key_bookings,
    list_key_device_observations,
    list_key_devices,
    list_key_events,
    list_key_loans,
    list_key_lockers,
)
from core.labs.models.keys import KeyLoanCloseReason

from .serializers import (
    KeyBookingCreateSerializer,
    KeyBookingListQuerySerializer,
    KeyBookingPolicySerializer,
    KeyBookingSerializer,
    KeyDeviceEventBatchSerializer,
    KeyDeviceObservationListQuerySerializer,
    KeyDeviceObservationResolveSerializer,
    KeyDeviceObservationSerializer,
    KeyDeviceReceiptSerializer,
    KeyDeviceSerializer,
    KeyEventListQuerySerializer,
    KeyEventSerializer,
    KeyLoanCreateSerializer,
    KeyLoanListQuerySerializer,
    KeyLoanSerializer,
    KeyLockerBoardQuerySerializer,
    KeyLockerBoardSerializer,
    KeyLockerCreateSerializer,
    KeyLockerSerializer,
    LabKeyCreateSerializer,
    LabKeySerializer,
    LabKeyUpdateSerializer,
)

IDEMPOTENCY_KEY = OpenApiParameter(
    name="Idempotency-Key",
    type=OpenApiTypes.UUID,
    location=OpenApiParameter.HEADER,
    required=False,
    description=(
        "Optional UUID. A repeat with the same key and body replays the first successful response for 24 hours "
        "(Idempotency-Replayed: true); the same key with another body returns 422 idempotency_key_reuse."
    ),
)


class KeyAPIView(CommandAPIView):
    """Key locker endpoint base (see core/labs/features/keys/docs/spec.md)."""

    permission_classes = KEY_BOOKING_ACCESS
    schema_tags = ("Keys",)

    def idempotent(self, *, operation: str, target: dict[str, Any], command: Callable[[], Any], project) -> Response:
        """Run ``command``; with an Idempotency-Key header a repeat returns the first response unchanged."""
        key = _idempotency_key(self.request)
        if key is None:
            return self._execute(command, project=project)

        def project_response(result: Any) -> tuple[int, dict[str, Any]]:
            response = self.respond(project(result))
            return response.status_code, response.data

        return self._execute(
            lambda: run_idempotent_key_write(
                actor=self.request.user,
                operation=operation,
                key=key,
                request_values=target,
                write=command,
                project_response=project_response,
            ),
            project=self._replayable,
        )

    def _replayable(self, result: IdempotentWriteResult) -> Response:
        response = self._add_created_location(Response(result.response_body, status=result.status_code))
        if result.replayed:
            response["Idempotency-Replayed"] = "true"
        return response


def _idempotency_key(request) -> str | None:
    raw = request.headers.get("Idempotency-Key")
    if raw is None:
        return None
    try:
        if len(raw) > 64:
            raise ValueError
        return str(UUID(raw))
    except ValueError, AttributeError:
        raise BadRequest("Idempotency-Key must be a UUID.", code="invalid_idempotency_key") from None


def _bookings_for_response(booking):
    return get_written_key_booking(booking_id=booking.pk)


class KeyLockerListCreateAPIView(AppListAPIView, KeyAPIView):
    """List key lockers (Labs roles) or add one with its numbered slots (lab operators)."""

    permission_classes = KEY_INVENTORY_ACCESS
    get_contract = operation(
        "KeyLockerList", KeyLockerSerializer, many=True, query=PageNumberQuerySerializer, paginated=True
    )
    post_contract = operation(
        "KeyLockerCreate",
        KeyLockerSerializer,
        request=KeyLockerCreateSerializer,
        created=True,
        forbidden=True,
        parameters=[IDEMPOTENCY_KEY],
    )

    def handle_get(self, request, **kwargs):
        _, error = self.validate_query()
        if error is not None:
            return error
        return self.list_response_sync(list_key_lockers())

    def handle_post(self, request, **kwargs):
        serializer, error = self.validate_request()
        if error is not None:
            return error
        assert serializer is not None
        data = CreateKeyLockerInput(**serializer.validated_data)
        return self.idempotent(
            operation="create_locker",
            target={"input": serializer.validated_data},
            command=lambda: create_key_locker(actor=request.user, data=data),
            project=lambda locker: list_key_lockers().get(pk=locker.pk),
        )


class KeyLockerBoardAPIView(KeyAPIView):
    """One locker's slots, keys, open checkouts and reservations up to `days` ahead. Names of holders and owners are shown only to operators and the person concerned."""

    get_contract = operation("KeyLockerBoard", KeyLockerBoardSerializer, query=KeyLockerBoardQuerySerializer)

    def handle_get(self, request, locker_id, **kwargs):
        query, error = self.validate_query()
        if error is not None:
            return error
        return self._execute(
            lambda: get_key_locker_board(
                actor=request.user,
                locker_id=locker_id,
                can_manage=can_manage_keys(request.user),
                days=(query or {}).get("days", 14),
            )
        )


class LabKeyCreateAPIView(KeyAPIView):
    """Assign a key to an empty slot (lab operators). The code is stored upper case and must be unique."""

    permission_classes = KEY_OPERATIONS_ACCESS
    post_contract = operation(
        "LabKeyCreate",
        LabKeySerializer,
        request=LabKeyCreateSerializer,
        created=True,
        forbidden=True,
        parameters=[IDEMPOTENCY_KEY],
    )

    def handle_post(self, request, **kwargs):
        serializer, error = self.validate_request()
        if error is not None:
            return error
        assert serializer is not None
        data = AssignKeyInput(**serializer.validated_data)
        return self.idempotent(
            operation="assign_key",
            target={"input": serializer.validated_data},
            command=lambda: assign_key(actor=request.user, data=data),
            project=lambda key: key,
        )


class LabKeyDetailAPIView(KeyAPIView):
    """Read or change a key (lab operators). Disabling a key with upcoming reservations needs `cancel_bookings: true`."""

    permission_classes = KEY_OPERATIONS_ACCESS
    get_contract = operation("LabKeyDetail", LabKeySerializer)
    patch_contract = operation("LabKeyUpdate", LabKeySerializer, request=LabKeyUpdateSerializer, forbidden=True)

    def handle_get(self, request, key_id, **kwargs):
        return self._execute(lambda: get_lab_key(key_id=key_id))

    def handle_patch(self, request, key_id, **kwargs):
        serializer, error = self.validate_request(partial=True)
        if error is not None:
            return error
        assert serializer is not None
        data = UpdateKeyInput(key_id=key_id, **serializer.validated_data)
        return self._execute(lambda: update_key(actor=request.user, data=data))


class KeyBookingListCreateAPIView(AppListAPIView, KeyAPIView):
    """List your key reservations (`scope=all` for operators) or reserve a key for yourself."""

    get_contract = operation(
        "KeyBookingList", KeyBookingSerializer, many=True, query=KeyBookingListQuerySerializer, paginated=True
    )
    post_contract = operation(
        "KeyBookingCreate",
        KeyBookingSerializer,
        request=KeyBookingCreateSerializer,
        created=True,
        parameters=[IDEMPOTENCY_KEY],
    )

    def handle_get(self, request, **kwargs):
        query, error = self.validate_query()
        if error is not None:
            return error
        query = query or {}
        return self.list_response_sync(
            list_key_bookings(
                actor=request.user,
                can_manage=can_manage_keys(request.user),
                everyone=query.get("scope") == "all",
                include_past=query.get("include_past", False),
            )
        )

    def handle_post(self, request, **kwargs):
        serializer, error = self.validate_request()
        if error is not None:
            return error
        assert serializer is not None
        data = CreateKeyBookingInput(**serializer.validated_data)
        return self.idempotent(
            operation="create_booking",
            target={"input": serializer.validated_data},
            command=lambda: create_key_booking(actor=request.user, data=data),
            project=_bookings_for_response,
        )


class KeyBookingPolicyAPIView(KeyAPIView):
    """The reservation and checkout limits in force, and whether the caller manages keys."""

    get_contract = operation("KeyBookingPolicy", KeyBookingPolicySerializer)

    def handle_get(self, request, **kwargs):
        return self._execute(lambda: booking_policy(request.user))


class KeyBookingDetailAPIView(KeyAPIView):
    """One reservation; someone else's reservation is 404 unless you operate the lab."""

    get_contract = operation("KeyBookingDetail", KeyBookingSerializer)

    def handle_get(self, request, booking_id, **kwargs):
        return self._execute(
            lambda: get_key_booking(
                actor=request.user, booking_id=booking_id, can_manage=can_manage_keys(request.user)
            )
        )


class KeyBookingCancelActionAPIView(KeyAPIView):
    """Cancel a reservation that is not over and not collected. Repeating it returns the cancelled reservation."""

    post_contract = operation(
        "KeyBookingCancelAction", KeyBookingSerializer, forbidden=True, parameters=[IDEMPOTENCY_KEY]
    )

    def handle_post(self, request, booking_id, **kwargs):
        return self.idempotent(
            operation="cancel_booking",
            target={"booking_id": booking_id},
            command=lambda: cancel_key_booking(actor=request.user, data=CancelKeyBookingInput(booking_id)),
            project=_bookings_for_response,
        )


class KeyLoanListCreateAPIView(AppListAPIView, KeyAPIView):
    """Open key checkouts, or record one (lab operators): against an active reservation, or a walk-in with a holder and return time."""

    permission_classes = KEY_OPERATIONS_ACCESS
    get_contract = operation(
        "KeyLoanList", KeyLoanSerializer, many=True, query=KeyLoanListQuerySerializer, paginated=True
    )
    post_contract = operation(
        "KeyLoanCreate",
        KeyLoanSerializer,
        request=KeyLoanCreateSerializer,
        created=True,
        forbidden=True,
        parameters=[IDEMPOTENCY_KEY],
    )

    def handle_get(self, request, **kwargs):
        query, error = self.validate_query()
        if error is not None:
            return error
        return self.list_response_sync(list_key_loans(open_only=(query or {}).get("open_only", True)))

    def handle_post(self, request, **kwargs):
        serializer, error = self.validate_request()
        if error is not None:
            return error
        assert serializer is not None
        data = CheckOutKeyInput(**serializer.validated_data)
        return self.idempotent(
            operation="check_out",
            target={"input": serializer.validated_data},
            command=lambda: check_out_key(actor=request.user, data=data),
            project=lambda loan: get_key_loan(loan_id=loan.pk),
        )


class _KeyLoanCloseActionAPIView(KeyAPIView):
    permission_classes = KEY_OPERATIONS_ACCESS
    reason: str = ""

    def handle_post(self, request, loan_id, **kwargs):
        return self.idempotent(
            operation=f"close_loan:{self.reason}",
            target={"loan_id": loan_id},
            command=lambda: close_key_loan(actor=request.user, data=CloseKeyLoanInput(loan_id, self.reason)),
            project=lambda loan: get_key_loan(loan_id=loan.pk),
        )


class KeyLoanReturnActionAPIView(_KeyLoanCloseActionAPIView):
    """Record the key back in its slot. A repeat without the same Idempotency-Key returns 409."""

    reason = KeyLoanCloseReason.RETURNED
    post_contract = operation("KeyLoanReturnAction", KeyLoanSerializer, forbidden=True, parameters=[IDEMPOTENCY_KEY])


class KeyLoanMarkLostActionAPIView(_KeyLoanCloseActionAPIView):
    """Close the checkout as lost: the key is disabled and its upcoming reservations are cancelled."""

    reason = KeyLoanCloseReason.LOST
    post_contract = operation("KeyLoanMarkLostAction", KeyLoanSerializer, forbidden=True, parameters=[IDEMPOTENCY_KEY])


class KeyEventListAPIView(AppListAPIView, KeyAPIView):
    """The key audit trail, newest first (lab operators)."""

    permission_classes = KEY_OPERATIONS_ACCESS
    get_contract = operation(
        "KeyEventList", KeyEventSerializer, many=True, query=KeyEventListQuerySerializer, paginated=True
    )

    def handle_get(self, request, **kwargs):
        query, error = self.validate_query()
        if error is not None:
            return error
        return self.list_response_sync(list_key_events(locker_id=(query or {}).get("locker_id")))


class DeviceRequestOnly(BasePermission):
    """The device webhook is called by locker controllers, never by a signed-in person or API key: the request
    is authenticated by its vendor signature in ``receive_device_webhook`` instead."""

    def has_permission(self, request, view) -> bool:
        return not getattr(request.user, "is_authenticated", False)


class DeviceSignatureAuthentication(BaseAuthentication):
    """Marks the device webhook in the schema. It identifies no user: the vendor adapter verifies the signature
    over the raw body inside ``receive_device_webhook``, which needs the device and its secret first."""

    def authenticate(self, request):
        return None


class DeviceSignatureScheme(OpenApiAuthenticationExtension):
    target_class = DeviceSignatureAuthentication
    name = "keyDeviceSignature"

    def get_security_definition(self, auto_schema):
        return {
            "type": "apiKey",
            "in": "header",
            "name": "X-Key-Signature",
            "description": "Vendor-specific request signature; reference format in locker-integration.md.",
        }


class KeyDeviceReportActionAPIView(KeyAPIView):
    """Receive signed reports from one locker controller (machine-to-machine; see docs/locker-integration.md).

    The body format and signature headers belong to the device's vendor adapter; the schema shows the reference
    (simulator) format. Reports are stored before anything acts on them; a redelivered event is counted as a
    duplicate. Any refusal before storing returns 403 ``key_device_rejected`` without saying why.
    """

    authentication_classes = [DeviceSignatureAuthentication]
    permission_classes = [DeviceRequestOnly]
    # The handler passes the raw body to the vendor adapter, so DRF's parsers never run and 415 cannot happen.
    openapi_unreachable_problems = frozenset({"415"})
    post_contract = operation(
        "KeyDeviceReportAction", KeyDeviceReceiptSerializer, request=KeyDeviceEventBatchSerializer, forbidden=True
    )

    def handle_post(self, request, device_id, **kwargs):
        body = request.body
        headers = dict(request.headers.items())
        return self._execute(lambda: receive_device_webhook(device_id=device_id, headers=headers, body=body))


class KeyDeviceListAPIView(AppListAPIView, KeyAPIView):
    """Locker controllers with their mode, last report and queue sizes (lab operators)."""

    permission_classes = KEY_OPERATIONS_ACCESS
    get_contract = operation(
        "KeyDeviceList", KeyDeviceSerializer, many=True, query=PageNumberQuerySerializer, paginated=True
    )

    def handle_get(self, request, **kwargs):
        _, error = self.validate_query()
        if error is not None:
            return error
        return self.list_response_sync(list_key_devices())


class KeyDeviceObservationListAPIView(AppListAPIView, KeyAPIView):
    """Device reports, newest first; ``status=needs_review`` is the reconciliation queue (lab operators)."""

    permission_classes = KEY_OPERATIONS_ACCESS
    get_contract = operation(
        "KeyDeviceObservationList",
        KeyDeviceObservationSerializer,
        many=True,
        query=KeyDeviceObservationListQuerySerializer,
        paginated=True,
    )

    def handle_get(self, request, **kwargs):
        query, error = self.validate_query()
        if error is not None:
            return error
        query = query or {}
        return self.list_response_sync(
            list_key_device_observations(status=query.get("status"), device_id=query.get("device_id"))
        )


class KeyDeviceObservationResolveActionAPIView(KeyAPIView):
    """Close a review item once custody was checked or corrected through the normal checkout commands."""

    permission_classes = KEY_OPERATIONS_ACCESS
    post_contract = operation(
        "KeyDeviceObservationResolveAction",
        KeyDeviceObservationSerializer,
        request=KeyDeviceObservationResolveSerializer,
        forbidden=True,
    )

    def handle_post(self, request, observation_id, **kwargs):
        serializer, error = self.validate_request()
        if error is not None:
            return error
        assert serializer is not None
        data = ResolveObservationInput(observation_id=observation_id, note=serializer.validated_data["note"])
        return self._execute(
            lambda: resolve_device_observation(actor=request.user, data=data),
            project=lambda observation: get_key_device_observation(observation_id=observation.pk),
        )
