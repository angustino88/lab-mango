"""Document the responses and headers every operation of a feature has but its contracts leave out (DOC-2, DOC-5).

``with_documented_problems`` returns a copy of an ``OperationContract`` that also lists 401 (no credentials), 403
(no role, or not allowed on this record) and 429 (rate limit, the default DRF throttles), and, for an operation
that requires ``If-Match``, the header itself with 412 (stale ETag) and 428 (missing) (procurement and expense audit
E-06). It also lists 400, which ``DeclaredQueryMixin`` returns for an undeclared or blank query parameter.
"""

from drf_api_contracts import OperationContract, ResponseContract
from drf_api_contracts.operations import ResponseSet
from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import OpenApiParameter

REQUIRED_IF_MATCH = OpenApiParameter(
    name="If-Match",
    type=OpenApiTypes.STR,
    location=OpenApiParameter.HEADER,
    required=True,
    description=(
        "The strong ETag of the resource as last read (request standard WRT-9). Missing returns 428 "
        "precondition_required; a stale value returns 412 precondition_failed."
    ),
)

_ACCESS_PROBLEMS = {
    # Every operation refuses an undeclared or blank query parameter (DeclaredQueryMixin, audit E-21/E-22).
    "bad_request": ResponseContract.bad_request,
    "unauthorized": ResponseContract.unauthorized,
    "forbidden": ResponseContract.forbidden,
    "too_many_requests": lambda: ResponseContract.problem(429),
}
_PRECONDITION_PROBLEMS = {
    "precondition_failed": lambda: ResponseContract.problem(412),
    "precondition_required": lambda: ResponseContract.problem(428),
}


def with_documented_problems(contract: OperationContract, *, if_match: bool = False) -> OperationContract:
    responses = contract.responses
    problems = dict(responses.problems)
    statuses = {problem.status_code for problem in problems.values()}
    wanted = dict(_ACCESS_PROBLEMS)
    if if_match:
        wanted.update(_PRECONDITION_PROBLEMS)
    for name, factory in wanted.items():
        problem = factory()
        if problem.status_code not in statuses and name not in problems:
            problems[name] = problem
            statuses.add(problem.status_code)
    parameters = list(contract.parameters)
    if if_match and not any(getattr(parameter, "name", None) == "If-Match" for parameter in parameters):
        parameters.append(REQUIRED_IF_MATCH)
    return OperationContract(
        request=contract.request,
        query=contract.query,
        tags=contract.tags,
        parameters=parameters,
        responses=ResponseSet(responses.success, alternates=dict(responses.alternates), **problems),
    )


class DocumentedProblemsMixin:
    """Rewrite each ``<method>_contract`` a subclass declares, before ``CommandAPIView`` builds its schema.

    ``if_match_methods`` lists the methods whose handler requires the ``If-Match`` header.
    """

    if_match_methods: tuple[str, ...] = ()

    def __init_subclass__(cls, **kwargs):
        for method in ("get", "post", "put", "patch", "delete"):
            contract = cls.__dict__.get(f"{method}_contract")
            if isinstance(contract, OperationContract):
                setattr(
                    cls,
                    f"{method}_contract",
                    with_documented_problems(contract, if_match=method in cls.if_match_methods),
                )
        super().__init_subclass__(**kwargs)


__all__ = ["REQUIRED_IF_MATCH", "DocumentedProblemsMixin", "with_documented_problems"]
