"""HTTP response contracts for location endpoints."""

from drf_api_contracts import OperationContract, ResponseContract
from drf_spectacular.utils import OpenApiParameter
from rest_framework import status

from core.labs.features.base.idempotency import IDEMPOTENCY_KEY

IF_MATCH = OpenApiParameter(
    "If-Match",
    str,
    OpenApiParameter.HEADER,
    required=False,
    description="Optional: the ETag of the resource from its last read. A different current version gets 412.",
)


def operation(
    name,
    payload,
    *,
    request=None,
    query=None,
    created=False,
    many=False,
    delete=False,
    bad_request=True,
    validation_error=True,
    versioned=False,
    idempotent=False,
):
    success = (
        ResponseContract.no_content()
        if delete
        else ResponseContract.created(name, payload)
        if created
        else ResponseContract.paginated(name, payload)
        if many and not created and not delete and (query is not None or request is None)
        else ResponseContract.success(name, payload, many=True)
        if many
        else ResponseContract.success(name, payload)
    )
    # Every location route needs a signed-in Labs role (DOC-2): 401 without a session, 403 without the role.
    responses = {
        "unauthorized": ResponseContract.unauthorized(),
        "forbidden": ResponseContract.forbidden(),
        "not_found": ResponseContract.not_found(),
    }
    if many and query is not None:
        responses["bad_request"] = ResponseContract.bad_request()
    if request is not None and bad_request:
        responses["bad_request"] = ResponseContract.problem(status.HTTP_400_BAD_REQUEST)
    if request is not None and validation_error:
        responses["validation_error"] = ResponseContract.problem(status.HTTP_422_UNPROCESSABLE_ENTITY)
    if request is not None:
        responses["conflict"] = ResponseContract.conflict()
    parameters = []
    if versioned and (request is not None or delete):
        # CON-1: a write may send the ETag it read; a stale one is refused instead of overwriting.
        parameters.append(IF_MATCH)
        responses["precondition_failed"] = ResponseContract.problem(status.HTTP_412_PRECONDITION_FAILED)
    if idempotent:
        parameters.append(IDEMPOTENCY_KEY)
    return OperationContract(
        request=request,
        query=query,
        success=success,
        parameters=parameters or None,
        **responses,
    )


__all__ = ["operation"]
