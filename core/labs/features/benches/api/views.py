"""Authenticated bench HTTP boundary and method-specific response contracts."""

from django.utils import timezone  # noqa: F401
from drf_api_contracts import OperationContract, ResponseContract
from rest_framework.response import Response

from core.common.api.api_views import AppListAPIView
from core.common.api.filtering import FilterMetadataMixin, FilterMetadataSerializer
from core.common.api.options import OptionsQueryMixin, SizeClass
from core.common.api.pagination import PageNumberQuerySerializer, with_page_query
from core.labs.features.base import BENCH_BOOKING_ACCESS, CommandAPIView, FeatureAPIView, operation
from core.labs.features.base.access import BENCH_FAVORITE_ACCESS, LAB_OPERATIONS_ACCESS
from core.labs.features.base.common import OptionsAPIView
from core.labs.features.base.resource_images import ResourceImageAPIView
from core.labs.features.benches.application import bench_images, services
from core.labs.features.benches.queries import selectors

# Import the functions, not the submodule: the package re-exports a selector
# function also named ``reference_data`` that shadows the submodule attribute.
from core.labs.features.benches.queries.reference_data import (
    list_bench_group_options,
    list_bench_type_options,
)
from core.labs.features.benches.queries.summaries import get_bench_status_summary
from core.labs.features.equipment.public import list_bench_equipment_candidates

from .filters import BENCH_FILTERS
from .serializers import (
    BenchCreateSerializer,
    BenchEquipmentCandidateSerializer,
    BenchEquipmentCandidatesQuerySerializer,
    BenchEquipmentListQuerySerializer,
    BenchFavoriteSerializer,
    BenchForceDeleteResultSerializer,
    BenchForceDeleteSerializer,
    BenchGroupSerializer,
    BenchLifecycleWriteSerializer,
    BenchListQuerySerializer,
    BenchPlacementSerializer,
    BenchReferenceDataSerializer,
    BenchReferenceWriteSerializer,
    BenchResourceDetailSerializer,
    BenchSelectQuerySerializer,
    BenchSerializer,
    BenchSetupEquipmentSerializer,
    BenchStatusSummarySerializer,
    BenchTypeSerializer,
    BenchUpdateSerializer,
    BookingBenchChoicesQuerySerializer,
    BookingBenchChoicesSerializer,
)


class BenchAPIView(AppListAPIView, CommandAPIView):
    permission_classes = LAB_OPERATIONS_ACCESS
    schema_tags = ("Benches",)

    def project_result(self, result):
        return selectors.get_bench(bench_id=result.pk, actor=self.request.user)


class BenchStatusSummaryAPIView(BenchAPIView):
    """Non-deleted benches by lifecycle state, not activity or bookings."""

    read_cache_namespace = "labs:benches"
    read_cache_ttl = 15
    get_contract = OperationContract(
        success=ResponseContract.success("BenchStatusSummaryData", BenchStatusSummarySerializer),
        bad_request=ResponseContract.bad_request(),
    )

    def handle_get(self, request, **kwargs):
        if request.query_params:
            return self.respond_problem("bad_request", code="invalid_query", detail="This endpoint accepts no query parameters.")
        return self._execute(get_bench_status_summary)


class BenchListCreateAPIView(BenchAPIView):
    read_cache_namespace = "labs:benches"
    read_cache_ttl = 15
    read_cache_scope = "user"
    get_contract = operation("BenchList", BenchSerializer, query=with_page_query(BenchListQuerySerializer), many=True)
    post_contract = operation("BenchCreate", BenchSerializer, request=BenchCreateSerializer, created=True)

    def handle_get(self, request, **kwargs):
        filters, error = self.validate_query()
        if error is not None:
            return error
        return self._execute(lambda: BENCH_FILTERS.apply(selectors.list_benches(actor=request.user), filters))

    def handle_post(self, request, **kwargs):
        return self._write(services.create_bench, project=True)


class BenchFiltersAPIView(FilterMetadataMixin, BenchAPIView):
    filter_spec = BENCH_FILTERS
    read_cache_namespace = "labs:benches"
    read_cache_ttl = 600
    get_contract = OperationContract(
        query=PageNumberQuerySerializer,
        success=ResponseContract.success("BenchFilters", FilterMetadataSerializer),
    )


class BenchDetailAPIView(BenchAPIView):
    get_contract = OperationContract(
        success=ResponseContract.success("BenchDetail", BenchResourceDetailSerializer),
        bad_request=ResponseContract.bad_request(),
        not_found=ResponseContract.not_found(),
    )
    put_contract = operation("BenchReplace", BenchSerializer, request=BenchUpdateSerializer)
    patch_contract = operation("BenchUpdate", BenchSerializer, request=BenchUpdateSerializer)
    delete_contract = operation("BenchDelete", None, delete=True)

    def handle_get(self, request, bench_id, **kwargs):
        if request.query_params:
            errors = {key: ["Query parameters are not supported for bench detail."] for key in request.query_params}
            return self.respond_problem("bad_request", code="invalid_query", errors=errors)
        return self._execute(lambda: selectors.get_bench(bench_id=bench_id, actor=request.user))

    def handle_put(self, request, bench_id, **kwargs):
        return self._write(services.update_bench, lookup={"bench_id": bench_id}, project=True)

    def handle_patch(self, request, bench_id, **kwargs):
        return self._write(services.update_bench, lookup={"bench_id": bench_id}, partial=True, project=True)

    def handle_delete(self, request, bench_id, **kwargs):
        return self._execute(lambda: services.delete_bench(bench_id=bench_id, actor=request.user), delete=True)


class BenchPlaceAPIView(BenchAPIView):
    patch_contract = operation("BenchPlacement", BenchSerializer, request=BenchPlacementSerializer)
    post_contract = operation("BenchPlaceAction", BenchSerializer, request=BenchPlacementSerializer)

    def handle_patch(self, request, bench_id, **kwargs):
        return self._write(services.place_bench, lookup={"bench_id": bench_id}, project=True)

    def handle_post(self, request, bench_id, **kwargs):
        return self._write(services.place_bench, lookup={"bench_id": bench_id}, project=True)


class BenchLifecycleAPIView(BenchAPIView):
    """Set planned, in_service or retired. Out of service is a downtime window (``/api/labs/downtimes``)."""

    post_contract = operation("BenchLifecycleChange", BenchSerializer, request=BenchLifecycleWriteSerializer)

    def handle_post(self, request, bench_id, **kwargs):
        return self._write(services.change_bench_lifecycle, lookup={"bench_id": bench_id}, project=True)


class BenchForceDeleteAPIView(BenchAPIView):
    """Unassign equipment, cancel active bookings, and soft-delete a bench."""

    post_contract = operation(
        "BenchForceDeleted",
        BenchForceDeleteResultSerializer,
        request=BenchForceDeleteSerializer,
    )

    def handle_post(self, request, bench_id, **kwargs):
        return self._write(services.force_delete_bench, lookup={"bench_id": bench_id})


class BenchFavoriteAPIView(BenchAPIView):
    """The dashboard star: a personal bookmark of the caller, not a change to the bench."""

    permission_classes = BENCH_FAVORITE_ACCESS
    post_contract = operation("BenchFavorite", BenchFavoriteSerializer)
    delete_contract = operation("BenchFavoriteDelete", None, delete=True)

    def handle_post(self, request, bench_id, **kwargs):
        return self._execute(lambda: services.add_favorite(bench_id=bench_id, actor=request.user))

    def handle_delete(self, request, bench_id, **kwargs):
        return self._execute(lambda: services.remove_favorite(bench_id=bench_id, actor=request.user), delete=True)


class BenchEquipmentListAPIView(BenchAPIView):
    get_contract = operation(
        "BenchEquipmentList",
        BenchSetupEquipmentSerializer,
        query=BenchEquipmentListQuerySerializer,
        many=True,
    )

    def handle_get(self, request, bench_id, **kwargs):
        filters, error = self.validate_query()
        if error is not None:
            return error

        def read():
            selectors.get_bench(bench_id=bench_id, actor=request.user)
            return selectors.list_bench_equipment(bench_id=bench_id)

        return self._execute(read)


class BenchEquipmentCandidatesAPIView(BenchAPIView):
    """Equipment that can be set up on this bench now, closest first (same station, same room, elsewhere).

    A unit is listed when assigning it would succeed: in service, placeable on a bench, not on loan, not on
    a bench. readiness=ready (default) also leaves out broken, in-maintenance, calibration-overdue and
    reserved units; readiness=all lists them with warnings. Changes nothing.
    """

    get_contract = operation(
        "BenchEquipmentCandidateList",
        BenchEquipmentCandidateSerializer,
        query=BenchEquipmentCandidatesQuerySerializer,
        many=True,
    )

    def handle_get(self, request, bench_id, **kwargs):
        filters, error = self.validate_query()
        if error is not None:
            return error
        filters = {k: v for k, v in (filters or {}).items() if k not in ("page", "page_size") and v is not None}

        def read():
            bench = selectors.get_bench(bench_id=bench_id, actor=request.user)
            station = bench.setup_location
            return list_bench_equipment_candidates(
                station_id=station.pk if station is not None else None,
                room_id=station.room_id if station is not None else None,
                **filters,
            )

        return self._execute(read)


BENCH_OPTIONS_MAX_RESULTS = 1000


class BenchSelectAPIView(OptionsAPIView):
    """Selector options for benches: unpaginated, allowlisted filters, hard cap (OPT-1 to OPT-8)."""

    query_serializer = BenchSelectQuerySerializer
    size_class = SizeClass.LARGE
    owner = "benches"
    schema_tags = ("Benches",)

    @property
    def max_results(self):
        return BENCH_OPTIONS_MAX_RESULTS

    def select(self, *, actor, filters):
        return selectors.list_bench_options(actor=actor, **filters)


BOOKING_BENCH_CHOICES_MAX_RESULTS = 1000


class BookingBenchChoicesAPIView(FeatureAPIView):
    """Benches to pick when booking, each with the computers on it, so people find a bench by computer name.

    Not an options endpoint (OPT-4 allows only id, sku and name there). In-service benches ordered by name;
    ``include_ids`` adds the bench of an existing booking. At most 1000 rows, else ``400 too_many_results``.
    """

    permission_classes = BENCH_BOOKING_ACCESS
    schema_tags = ("Benches",)
    get_contract = OperationContract(
        query=BookingBenchChoicesQuerySerializer,
        success=ResponseContract.documented(200, BookingBenchChoicesSerializer),
        bad_request=ResponseContract.bad_request(),
    )

    def handle_get(self, request, *args, **kwargs):
        serializer = BookingBenchChoicesQuerySerializer(data=request.query_params)
        unknown = set(request.query_params) - set(serializer.fields)
        if unknown:
            return self.respond_problem(
                "bad_request", code="invalid_query", errors={key: ["Unknown query parameter."] for key in sorted(unknown)}
            )
        if not serializer.is_valid():
            return self.respond_problem("bad_request", code="invalid_query", errors=serializer.errors)
        choices = selectors.list_booking_bench_choices(**serializer.validated_data)
        if len(choices) > BOOKING_BENCH_CHOICES_MAX_RESULTS:
            return self.respond_problem(
                "bad_request",
                code="too_many_results",
                detail=f"More than {BOOKING_BENCH_CHOICES_MAX_RESULTS} benches match; narrow the search with q.",
            )
        return Response(BookingBenchChoicesSerializer({"data": choices}).data)


class BenchGroupOptionsAPIView(OptionsAPIView):
    """Selector options for bench groups."""

    query_serializer = OptionsQueryMixin
    size_class = SizeClass.SMALL
    owner = "benches"
    schema_tags = ("Benches",)

    def select(self, *, actor, filters):
        return list_bench_group_options(actor=actor, **filters)


class BenchTypeOptionsAPIView(OptionsAPIView):
    """Selector options for bench types."""

    query_serializer = OptionsQueryMixin
    size_class = SizeClass.SMALL
    owner = "benches"
    schema_tags = ("Benches",)

    def select(self, *, actor, filters):
        return list_bench_type_options(actor=actor, **filters)


class BenchReferenceDataAPIView(BenchAPIView):
    get_contract = operation("BenchReferenceData", BenchReferenceDataSerializer)

    def handle_get(self, request, **kwargs):
        return self._execute(selectors.reference_data)


class ReferenceListCreateAPIView(BenchAPIView):
    model = None
    get_contract = operation(
        "BenchReferenceList", BenchReferenceDataSerializer, query=PageNumberQuerySerializer, many=True
    )

    def handle_get(self, request, **kwargs):
        _, error = self.validate_query()
        if error is not None:
            return error
        return self._execute(lambda: selectors.list_references(model=self.model))

    def handle_post(self, request, **kwargs):
        return self._write(services.save_reference, lookup={"model": self.model})


class ReferenceDetailAPIView(BenchAPIView):
    model = None

    def handle_get(self, request, reference_id, **kwargs):
        return self._execute(lambda: selectors.get_reference(model=self.model, reference_id=reference_id))

    def handle_patch(self, request, reference_id, **kwargs):
        return self._write(
            services.save_reference, lookup={"model": self.model, "reference_id": reference_id}, partial=True
        )

    def handle_delete(self, request, reference_id, **kwargs):
        return self._execute(
            lambda: services.retire_reference(
                model=self.model,
                reference_id=reference_id,
                actor=request.user,
            ),
            delete=True,
        )


class BenchGroupListCreateAPIView(ReferenceListCreateAPIView):
    model = "group"
    get_contract = operation(
        "BenchGroupList", BenchGroupSerializer, query=PageNumberQuerySerializer, many=True
    )
    post_contract = operation(
        "BenchGroupCreate", BenchGroupSerializer, request=BenchReferenceWriteSerializer, created=True
    )


class BenchGroupDetailAPIView(ReferenceDetailAPIView):
    model = "group"
    get_contract = operation("BenchGroupDetail", BenchGroupSerializer)
    patch_contract = operation("BenchGroupUpdate", BenchGroupSerializer, request=BenchReferenceWriteSerializer)
    delete_contract = operation("BenchGroupRetire", None, delete=True)


class BenchTypeListCreateAPIView(ReferenceListCreateAPIView):
    model = "type"
    get_contract = operation(
        "BenchTypeList", BenchTypeSerializer, query=PageNumberQuerySerializer, many=True
    )
    post_contract = operation(
        "BenchTypeCreate", BenchTypeSerializer, request=BenchReferenceWriteSerializer, created=True
    )


class BenchTypeDetailAPIView(ReferenceDetailAPIView):
    model = "type"
    get_contract = operation("BenchTypeDetail", BenchTypeSerializer)
    patch_contract = operation("BenchTypeUpdate", BenchTypeSerializer, request=BenchReferenceWriteSerializer)
    delete_contract = operation("BenchTypeRetire", None, delete=True)


class BenchImageAPIView(ResourceImageAPIView):
    """Read, replace or remove a bench's image. Upload as multipart/form-data with one ``file`` part."""

    schema_tags = ("Benches",)
    image_commands = bench_images
    lookup_url_kwarg = "bench_id"
