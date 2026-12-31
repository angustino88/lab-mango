"""Software batches and jobs, HTTP mapping only. Lab operators (``agent.manage``), users only, never an API key."""

from __future__ import annotations

from typing import Any
from uuid import UUID

from drf_api_contracts import OperationContract, ResponseContract
from drf_spectacular.utils import OpenApiParameter
from rest_framework import serializers

from core.common.api.api_views import AppListAPIView
from core.common.api.command_views import CommandAPIView
from core.common.api.operations import operation
from core.users.public import LabsAccessPolicy, LabsPermission

from .. import application, queries
from ..contracts import CreateSoftwareBatchInput, SoftwareChange
from .serializers import (
    BatchComputerQuerySerializer,
    BatchComputerSerializer,
    SoftwareBatchCreateSerializer,
    SoftwareBatchQuerySerializer,
    SoftwareBatchSerializer,
    SoftwareJobQuerySerializer,
    SoftwareJobSerializer,
)

SOFTWARE_JOB_ACCESS = LabsAccessPolicy.of(
    "SoftwareJobAccess", read=LabsPermission.AGENT_MANAGE, write=LabsPermission.AGENT_MANAGE
)
LOCATION_HEADER = OpenApiParameter(
    "Location", str, OpenApiParameter.HEADER, response=[201], description="URL of the created batch (HTTP-4)."
)


def _without_query(name: str, payload: Any, *, is_action: bool = False) -> OperationContract:
    """An operation with no body and no query parameters: any query key is refused with 400 (QRY-1)."""
    problems = {"conflict": ResponseContract.conflict()} if is_action else {}
    return OperationContract(
        success=ResponseContract.success(name, payload),
        bad_request=ResponseContract.bad_request(),
        forbidden=ResponseContract.forbidden(),
        not_found=ResponseContract.not_found(),
        **problems,
    )


class _OperatorView(CommandAPIView):
    permission_classes = [SOFTWARE_JOB_ACCESS]
    schema_tags = ("Agents",)


class SoftwareBatchListCreateAPIView(AppListAPIView, _OperatorView):
    """Requests to install or remove packages on several computers, the newest first. Each computer works through its
    packages one after the other."""

    get_contract = operation(
        "SoftwareBatchList", SoftwareBatchSerializer, query=SoftwareBatchQuerySerializer, many=True, forbidden=True
    )
    post_contract = operation(
        "SoftwareBatchCreate",
        SoftwareBatchSerializer,
        request=SoftwareBatchCreateSerializer,
        created=True,
        forbidden=True,
        idempotency="required",
        parameters=[LOCATION_HEADER],
    )

    def handle_get(self, request, **kwargs):
        query, error = self.validate_query()
        if error is not None:
            return error
        assert query is not None
        return self._execute(
            lambda: queries.BatchPages(
                queries.list_software_batches(
                    states=query.get("states", ()), origin=query.get("origin", ""), search=query.get("search", "")
                )
            )
        )

    def handle_post(self, request, **kwargs):
        # The shape of the request is checked before the key: a request that cannot be read stores no outcome.
        _, error = self.validate_query()
        if error is not None:
            return error
        serializer, error = self.validate_request()
        if error is not None:
            return error
        assert serializer is not None
        return self.idempotent(lambda: self._create(serializer.validated_data))

    def _create(self, data):
        command = CreateSoftwareBatchInput(
            agent_ids=tuple(data["agent_ids"]),
            changes=tuple(
                SoftwareChange(item["action"], item["package_name"], item.get("version", ""))
                for item in data["changes"]
            ),
            override_active_session=data["override_active_session"],
            reason=data["reason"],
        )
        return self._execute(
            lambda: application.create_software_batch(command, actor=self.acting_user),
            project=lambda batch: queries.get_software_batch(batch.pk),
        )


class SoftwareBatchDetailAPIView(_OperatorView):
    get_contract = _without_query("SoftwareBatchDetail", SoftwareBatchSerializer)

    def handle_get(self, request, batch_id: UUID, **kwargs):
        _, error = self.validate_query()
        return error or self._execute(lambda: queries.get_software_batch(batch_id))


class SoftwareBatchCancelAPIView(_OperatorView):
    """Cancel every job of the batch that its computer has not begun. What is being installed goes on."""

    post_contract = _without_query("SoftwareBatchCancel", SoftwareBatchSerializer, is_action=True)

    def handle_post(self, request, batch_id: UUID, **kwargs):
        _, error = self.validate_query()
        return error or self._execute(
            lambda: application.cancel_software_batch(batch_id, actor=self.acting_user),
            project=lambda batch: queries.get_software_batch(batch.pk),
        )


class SoftwareBatchRetryAPIView(_OperatorView):
    """Ask again for what failed in a batch, on the computers where it failed. Answers with the new batch."""

    post_contract = operation("SoftwareBatchRetry", SoftwareBatchSerializer, forbidden=True, idempotency="required")

    def handle_post(self, request, batch_id: UUID, **kwargs):
        _, error = self.validate_query()
        if error is None:
            # Nothing can be chosen here: whoever sends an override or computers must hear that they do not count.
            _, error = self.validate_request(serializer_class=serializers.Serializer)
        return error or self.idempotent(
            lambda: self._execute(
                lambda: application.retry_software_batch(batch_id, actor=self.acting_user),
                project=lambda batch: queries.get_software_batch(batch.pk),
            )
        )


class SoftwareBatchComputerListAPIView(AppListAPIView, _OperatorView):
    """How each computer of a batch goes, by name, with its jobs."""

    get_contract = operation(
        "SoftwareBatchComputerList",
        BatchComputerSerializer,
        query=BatchComputerQuerySerializer,
        many=True,
        forbidden=True,
    )

    def handle_get(self, request, batch_id: UUID, **kwargs):
        query, error = self.validate_query()
        if error is not None:
            return error
        assert query is not None
        return self._execute(lambda: queries.list_batch_computers(batch_id, state=query.get("state", "")))


class SoftwareJobListAPIView(AppListAPIView, _OperatorView):
    """Jobs of all computers, the newest request first."""

    get_contract = operation(
        "SoftwareJobList", SoftwareJobSerializer, query=SoftwareJobQuerySerializer, many=True, forbidden=True
    )

    def handle_get(self, request, **kwargs):
        query, error = self.validate_query()
        if error is not None:
            return error
        assert query is not None
        return self._execute(
            lambda: queries.JobPages(
                queries.list_software_jobs(
                    state=query.get("state", ""), batch_id=query.get("batch_id"), agent_id=query.get("agent_id")
                )
            )
        )


class SoftwareJobCancelAPIView(_OperatorView):
    """Cancel one job its computer has not begun."""

    post_contract = _without_query("SoftwareJobCancel", SoftwareJobSerializer, is_action=True)

    def handle_post(self, request, job_id: UUID, **kwargs):
        _, error = self.validate_query()
        return error or self._execute(
            lambda: application.cancel_software_job(job_id, actor=self.acting_user),
            project=lambda job: queries.get_software_job(job.pk),
        )
