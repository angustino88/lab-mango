"""Refuse query parameters on operations that declare none (QRY-1, equipment audit A-19)."""

from typing import Any

from drf_api_contracts import OperationContract, ResponseContract, ResponseSet
from rest_framework import status
from rest_framework.exceptions import ErrorDetail

_CONTRACT_METHODS = ("get", "post", "put", "patch", "delete")


def with_query_bad_request(contract: OperationContract | None) -> OperationContract | None:
    """Document ``400`` on an operation that takes no query parameters, since any parameter is refused."""
    if contract is None or contract.query is not None:
        return contract
    responses = contract.responses
    if any(problem.status_code == status.HTTP_400_BAD_REQUEST for problem in responses.problems.values()):
        return contract
    return OperationContract(
        request=contract.request,
        tags=contract.tags,
        parameters=contract.parameters,
        responses=ResponseSet(
            responses.success,
            alternates=responses.alternates,
            **responses.problems,
            bad_request=ResponseContract.bad_request(),
        ),
    )


class StrictQueryMixin:
    """An operation whose contract has no query serializer answers any query parameter with ``400``.

    Writes are included. Operations with a query serializer validate their own parameters. Contracts set in
    the class body get their ``400`` documented here; a base that builds contracts later wraps them with
    ``with_query_bad_request`` itself.
    """

    def __init_subclass__(cls, **kwargs: Any) -> None:
        for method in _CONTRACT_METHODS:
            name = f"{method}_contract"
            if name in cls.__dict__:
                setattr(cls, name, with_query_bad_request(cls.__dict__[name]))
        super().__init_subclass__(**kwargs)

    async def _dispatch_sync_handler(self, method: str, request: Any, *args: Any, **kwargs: Any) -> Any:
        contract = getattr(self, f"{method}_contract", None)
        if isinstance(contract, OperationContract) and contract.query is None and request.query_params:
            return self.respond_problem(  # type: ignore[attr-defined]
                "bad_request",
                code="invalid_query",
                errors={
                    key: [ErrorDetail("Unknown query parameter.", code="invalid_query")]
                    for key in sorted(request.query_params.keys())
                },
            )
        return await super()._dispatch_sync_handler(method, request, *args, **kwargs)  # type: ignore[misc]


__all__ = ("StrictQueryMixin", "with_query_bad_request")
