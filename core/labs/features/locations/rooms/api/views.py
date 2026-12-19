"""Room HTTP mapping only; synchronous handlers use AppAPIView's async dispatch."""

from drf_api_contracts import OperationContract, ResponseContract
from rest_framework import status
from rest_framework.response import Response

from core.common.api.filtering import FilterMetadataMixin, FilterMetadataSerializer
from core.common.api.options import SizeClass
from core.common.api.pagination import PageNumberQuerySerializer, with_page_query
from core.labs.features.base.common import OptionsAPIView
from core.labs.features.base.resource_images import ResourceImageAPIView
from core.labs.features.locations.api.schema import operation
from core.labs.features.locations.api.views import LocationAPIView
from core.labs.features.locations.queries import list_room_options
from core.labs.features.locations.rooms.application import room_images, services
from core.labs.features.locations.rooms.queries import selectors
from core.labs.features.locations.rooms.queries.placement import review_room_placement
from core.labs.features.locations.rooms.queries.summaries import get_room_status_summary
from core.labs.models import Room

from .filters import ROOM_FILTERS
from .serializers import (
    RoomCreateSerializer,
    RoomForceDeleteResultSerializer,
    RoomForceDeleteSerializer,
    RoomLifecycleWriteSerializer,
    RoomListQuerySerializer,
    RoomObservationPageQuerySerializer,
    RoomObservationPageSerializer,
    RoomObservationSerializer,
    RoomObservationWriteSerializer,
    RoomOptionsQuerySerializer,
    RoomPlacementReviewQuerySerializer,
    RoomPlacementReviewSerializer,
    RoomSerializer,
    RoomSlotPlaceSerializer,
    RoomSlotReserveSerializer,
    RoomSlotSerializer,
    RoomStatusRecordSerializer,
    RoomStatusSummarySerializer,
    RoomUpdateSerializer,
)


class RoomAPIView(LocationAPIView):
    schema_tags = ("Rooms",)


def _room_projection(room):
    return selectors.get_room(room_id=room.pk)


class RoomStatusSummaryAPIView(RoomAPIView):
    """Count non-deleted resources by their stored lifecycle status."""

    read_cache_namespace = "labs:locations"
    read_cache_ttl = 15
    get_contract = OperationContract(
        success=ResponseContract.success("RoomStatusSummaryData", RoomStatusSummarySerializer),
        bad_request=ResponseContract.bad_request(),
    )

    def handle_get(self, request, **kwargs):
        if request.query_params:
            return self.respond_problem("bad_request", code="invalid_query", detail="This endpoint accepts no query parameters.")
        return self._execute(get_room_status_summary)


class RoomListCreateAPIView(RoomAPIView):
    read_cache_namespace = "labs:locations"
    read_cache_ttl = 15
    get_contract = operation("RoomList", RoomSerializer, query=with_page_query(RoomListQuerySerializer), many=True)
    post_contract = operation("RoomCreate", RoomSerializer, request=RoomCreateSerializer, created=True, idempotent=True)

    def handle_get(self, request, **kwargs):
        filters, error = self.validate_query()
        if error is not None:
            return error
        return self._execute(lambda: ROOM_FILTERS.apply(selectors.list_rooms(), filters))

    def handle_post(self, request, **kwargs):
        return self._idempotent(lambda: self._write(services.create_room, project=_room_projection))


class RoomFiltersAPIView(FilterMetadataMixin, RoomAPIView):
    filter_spec = ROOM_FILTERS
    read_cache_namespace = "labs:locations"
    read_cache_ttl = 600
    get_contract = operation("RoomFilters", FilterMetadataSerializer, query=PageNumberQuerySerializer)


class RoomOptionsAPIView(OptionsAPIView):
    """Selector options for rooms (ADR 002)."""

    query_serializer = RoomOptionsQuerySerializer
    schema_description = (
        "Large room selector: send q or at least one parent filter (building_id, city_id). "
        "include_ids alone does not satisfy this requirement."
    )
    size_class = SizeClass.LARGE
    required_any = ("q", "building_id", "city_id")
    owner = "locations"
    schema_tags = ("Locations",)

    def select(self, *, actor, filters):
        return list_room_options(actor=actor, **filters)


class RoomDetailAPIView(RoomAPIView):
    get_contract = operation("RoomDetail", RoomSerializer)
    put_contract = operation("RoomReplace", RoomSerializer, request=RoomUpdateSerializer, versioned=True)
    patch_contract = operation("RoomUpdate", RoomSerializer, request=RoomUpdateSerializer, versioned=True)
    delete_contract = operation("RoomDelete", None, delete=True, versioned=True)

    def handle_get(self, request, room_id, **kwargs):
        return self._versioned(Room, {"pk": room_id}, lambda: self._execute(lambda: selectors.get_room(room_id=room_id)))

    def handle_put(self, request, room_id, **kwargs):
        return self._versioned(
            Room,
            {"pk": room_id},
            lambda: self._write(services.update_room, lookup={"room_id": room_id}, project=_room_projection),
        )

    def handle_patch(self, request, room_id, **kwargs):
        return self._versioned(
            Room,
            {"pk": room_id},
            lambda: self._write(
                services.update_room, lookup={"room_id": room_id}, partial=True, project=_room_projection
            ),
        )

    def handle_delete(self, request, room_id, **kwargs):
        return self._versioned(
            Room,
            {"pk": room_id},
            lambda: self._execute(lambda: services.delete_room(room_id=room_id, actor=request.user), delete=True),
        )


class RoomSlotListAPIView(RoomAPIView):
    get_contract = operation("RoomSlotList", RoomSlotSerializer, query=PageNumberQuerySerializer, many=True)

    def handle_get(self, request, room_id, **kwargs):
        _, error = self.validate_query()
        if error is not None:
            return error
        return self._execute(lambda: selectors.list_room_slots(room_id=room_id))


class RoomSlotGenerateAPIView(RoomAPIView):
    post_contract = operation("RoomSlotGenerate", RoomSlotSerializer, many=True)

    def handle_post(self, request, room_id, **kwargs):
        return self._execute(
            lambda: services.generate_room_slots(room_id=room_id, actor=request.user),
            project=lambda room: selectors.list_room_slots(room_id=room.pk),
        )


class RoomSlotPlaceAPIView(RoomAPIView):
    """Place slots on the room's floor plan (centre, footprint, turn in mm); the response lists every slot."""

    post_contract = operation("RoomSlotPlace", RoomSlotSerializer, request=RoomSlotPlaceSerializer, many=True)

    def handle_post(self, request, room_id, **kwargs):
        return self._write(
            services.place_room_slots,
            lookup={"room_id": room_id},
            project=lambda room: selectors.list_room_slots(room_id=room.pk),
        )


class RoomSlotReserveAPIView(RoomAPIView):
    """Hold a free slot for a team or project, optionally until a date; find-space skips reserved slots."""

    post_contract = operation("RoomSlotReserve", RoomSlotSerializer, request=RoomSlotReserveSerializer)

    def handle_post(self, request, room_id, slot_id, **kwargs):
        return self._write(services.reserve_room_slot, lookup={"room_id": room_id, "slot_id": slot_id})


class RoomSlotReleaseAPIView(RoomAPIView):
    """End a slot's reservation."""

    post_contract = operation("RoomSlotRelease", RoomSlotSerializer)

    def handle_post(self, request, room_id, slot_id, **kwargs):
        return self._execute(
            lambda: services.release_room_slot(room_id=room_id, slot_id=slot_id, actor=request.user)
        )


class RoomPlacementReviewAPIView(RoomAPIView):
    """Advisory placement review of the room's stations; with ``station_id`` and ``slot_id``, a preview of a move."""

    get_contract = OperationContract(
        query=RoomPlacementReviewQuerySerializer,
        success=ResponseContract.success("RoomPlacementReview", RoomPlacementReviewSerializer),
        bad_request=ResponseContract.bad_request(),
        not_found=ResponseContract.not_found(),
        validation_error=ResponseContract.problem(status.HTTP_422_UNPROCESSABLE_ENTITY),
    )

    def handle_get(self, request, room_id, **kwargs):
        query, error = self.validate_query()
        if error is not None:
            return error
        return self._execute(lambda: review_room_placement(room_id=room_id, **(query or {})))


class RoomLifecycleAPIView(RoomAPIView):
    """Set ``lifecycle_status`` and/or ``access_policy``. Downtime is recorded at ``/api/labs/downtimes``."""

    post_contract = operation("RoomLifecycleChange", RoomSerializer, request=RoomLifecycleWriteSerializer)

    def handle_post(self, request, room_id, **kwargs):
        return self._write(
            services.change_room_lifecycle,
            lookup={"room_id": room_id},
            project=_room_projection,
        )


class RoomForceDeleteAPIView(RoomAPIView):
    """Detach child stations, clear resting equipment placements, and soft-delete a room."""

    post_contract = operation(
        "RoomForceDeleted",
        RoomForceDeleteResultSerializer,
        request=RoomForceDeleteSerializer,
    )

    def handle_post(self, request, room_id, **kwargs):
        return self._write(services.force_delete_room, lookup={"room_id": room_id})


class RoomHistoryAPIView(RoomAPIView):
    get_contract = operation("RoomHistory", RoomStatusRecordSerializer, query=PageNumberQuerySerializer, many=True)

    def handle_get(self, request, room_id, **kwargs):
        _, error = self.validate_query()
        if error is not None:
            return error
        return self._execute(lambda: selectors.room_status_history(room_id=room_id))


class RoomObservationListCreateAPIView(RoomAPIView):
    get_contract = OperationContract(
        query=RoomObservationPageQuerySerializer,
        success=ResponseContract.documented(200, RoomObservationPageSerializer),
        bad_request=ResponseContract.bad_request(),
        unauthorized=ResponseContract.unauthorized(),
        forbidden=ResponseContract.forbidden(),
        not_found=ResponseContract.not_found(),
    )
    post_contract = operation(
        "RoomObservationCreate",
        RoomObservationSerializer,
        request=RoomObservationWriteSerializer,
        created=True,
        bad_request=True,
        validation_error=True,
        idempotent=True,
    )

    def handle_get(self, request, room_id, **kwargs):
        if "page" in request.query_params:
            return self.respond_problem(
                "bad_request",
                code="invalid_query",
                errors={"page": ["Room observations page by cursor; send cursor instead of page."]},
            )
        query, error = self.validate_query()
        if error is not None:
            return error
        page = selectors.room_observation_page(room_id=room_id, **(query or {}))
        pagination = {"page_size": page["page_size"], "next_cursor": page["next_cursor"], "previous_cursor": None}
        return Response(
            RoomObservationPageSerializer({"data": page["items"], "meta": {"pagination": pagination}}).data
        )

    def handle_post(self, request, room_id, **kwargs):
        def create():
            serializer, error = self.validate_request()
            if error is not None:
                return error
            return self._execute(
                lambda: services.record_room_observation(room_id=room_id, **serializer.validated_data),
            )

        return self._idempotent(create)


class RoomImageAPIView(ResourceImageAPIView):
    """Read, replace or remove a room's image. Upload as multipart/form-data with one ``file`` part."""

    schema_tags = ("Rooms",)
    image_commands = room_images
    lookup_url_kwarg = "room_id"
