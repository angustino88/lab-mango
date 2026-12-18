"""Recurring bench booking HTTP adapters (P2.1); each handler calls one command or selector."""

from uuid import UUID

from rest_framework.request import Request
from rest_framework.response import Response

from core.labs.features.base import BENCH_BOOKING_ACCESS, CommandAPIView, operation
from core.labs.features.bench_bookings.application import (
    BenchBookingSeriesResult,
    BenchBookingSeriesRule,
    CancelBenchBookingSeriesInput,
    cancel_bench_booking_series,
    check_bench_booking_series,
    create_bench_booking_series,
)
from core.labs.features.bench_bookings.queries import get_bench_booking_series, get_visible_bench_booking_series

from .serializers import (
    BenchBookingSeriesCancelResultSerializer,
    BenchBookingSeriesCancelSerializer,
    BenchBookingSeriesCheckSerializer,
    BenchBookingSeriesCreateSerializer,
    BenchBookingSeriesRuleSerializer,
    BenchBookingSeriesSerializer,
)
from .views import _OPTIONAL_IDEMPOTENCY_KEY, _action_error, _optional_idempotency_key


def _rule(values: dict) -> BenchBookingSeriesRule:
    return BenchBookingSeriesRule(
        bench_id=values["bench_id"],
        project_id=values["project_id"],
        reason=values["reason"],
        weekdays=tuple(values["weekdays"]),
        interval_weeks=values.get("interval_weeks", 1),
        starts_on=values["starts_on"],
        start_time=values["start_time"],
        end_time=values["end_time"],
        ends_on=values.get("ends_on"),
        count=values.get("count"),
    )


class BenchBookingSeriesAPIView(CommandAPIView):
    permission_classes = BENCH_BOOKING_ACCESS
    schema_tags = ("Bench Bookings",)


class BenchBookingSeriesCheckActionAPIView(BenchBookingSeriesAPIView):
    """Which dates of a weekly series are free now. Writes nothing and takes no locks."""

    post_contract = operation(
        "BenchBookingSeriesCheckAction",
        BenchBookingSeriesCheckSerializer,
        request=BenchBookingSeriesRuleSerializer,
    )

    def handle_post(self, request: Request, **kwargs) -> Response:
        serializer, error = self.validate_request()
        if error is not None:
            return error
        assert serializer is not None
        rule = _rule(dict(serializer.validated_data))
        return self._execute(lambda: check_bench_booking_series(actor=request.user, rule=rule))


class BenchBookingSeriesCreateAPIView(BenchBookingSeriesAPIView):
    post_contract = operation(
        "BenchBookingSeriesCreate",
        BenchBookingSeriesSerializer,
        request=BenchBookingSeriesCreateSerializer,
        created=True,
        parameters=[_OPTIONAL_IDEMPOTENCY_KEY],
    )

    def handle_post(self, request: Request, **kwargs) -> Response:
        serializer, error = self.validate_request()
        if error is not None:
            return error
        assert serializer is not None
        key, key_error = _optional_idempotency_key(request)
        if key_error is not None:
            return key_error
        if key is not None and not getattr(request.user, "is_authenticated", False):
            return _action_error(
                request, 400, "idempotency_key_unsupported", "Idempotency-Key needs a signed-in user."
            )
        values = dict(serializer.validated_data)
        skip_unavailable = values.pop("skip_unavailable", False)
        rule = _rule(values)
        return self._execute(
            lambda: create_bench_booking_series(
                actor=request.user,
                rule=rule,
                skip_unavailable=skip_unavailable,
                idempotency_key=UUID(key) if key else None,
            ),
            project=self._created,
        )

    def _created(self, result: BenchBookingSeriesResult) -> Response:
        # Re-read with related rows so the response costs two queries, not three per occurrence.
        response = self.respond(get_bench_booking_series(series_id=result.series.pk, skipped=tuple(result.skipped)))
        if result.replayed:
            response["Idempotency-Replayed"] = "true"
        return response


class BenchBookingSeriesDetailAPIView(BenchBookingSeriesAPIView):
    get_contract = operation("BenchBookingSeriesDetail", BenchBookingSeriesSerializer)

    def handle_get(self, request: Request, series_id: int, **kwargs) -> Response:
        return self._execute(lambda: get_visible_bench_booking_series(actor=request.user, series_id=series_id))


class BenchBookingSeriesCancelActionAPIView(BenchBookingSeriesAPIView):
    post_contract = operation(
        "BenchBookingSeriesCancelAction",
        BenchBookingSeriesCancelResultSerializer,
        request=BenchBookingSeriesCancelSerializer,
        forbidden=True,
    )

    def handle_post(self, request: Request, series_id: int, **kwargs) -> Response:
        serializer, error = self.validate_request()
        if error is not None:
            return error
        assert serializer is not None
        command = CancelBenchBookingSeriesInput(
            series_id=series_id,
            from_booking_id=serializer.validated_data.get("from_booking_id"),
            reason=serializer.validated_data.get("reason", ""),
        )

        def run():
            # Same object scope as reading the series: someone who cannot see it gets 404, not 403.
            get_visible_bench_booking_series(actor=request.user, series_id=series_id)
            return {"cancelled": cancel_bench_booking_series(actor=request.user, data=command)}

        return self._execute(run)
