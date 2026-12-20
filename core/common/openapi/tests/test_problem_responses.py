"""resp DOC-2: the shared mechanism documents only the problem responses an operation can reach."""

from types import SimpleNamespace

from rest_framework.authentication import BasicAuthentication, SessionAuthentication
from rest_framework.permissions import AllowAny, BasePermission, IsAuthenticated
from rest_framework.throttling import UserRateThrottle

from core.common.openapi.contract_rules import required_problem_statuses
from core.common.openapi.problem_responses import DESCRIPTIONS, is_public, reachable_problem_statuses

JSON_BODY = {"requestBody": {"content": {"application/json": {"schema": {"$ref": "#/components/schemas/Thing"}}}}}
AUTHENTICATED = {"security": [{"jwtAuth": []}]}
PUBLIC = {"security": [{"jwtAuth": []}, {}]}


class RolePermission(BasePermission):
    pass


class FakeView:
    def __init__(
        self,
        permissions=(IsAuthenticated,),
        authenticators=(BasicAuthentication,),
        throttles=(UserRateThrottle,),
        query=False,
    ):
        self._permissions = permissions
        self._authenticators = authenticators
        self._throttles = throttles
        if query:
            type(self).get_contract = SimpleNamespace(query=object())

    def get_permissions(self):
        return [permission() for permission in self._permissions]

    def get_authenticators(self):
        return [authenticator() for authenticator in self._authenticators]

    def get_throttles(self):
        return [throttle for throttle in self._throttles]

    def validate_query(self):
        return None, None


def _statuses(view, path="/api/things", method="get", operation=None):
    return reachable_problem_statuses(view, path, method, {**AUTHENTICATED, **(operation or {})})


def test_authenticated_read_with_role_check_documents_401_403_429():
    assert _statuses(FakeView(permissions=(IsAuthenticated, RolePermission))) == ["401", "403", "429"]


def test_identity_only_read_does_not_claim_403():
    # SEC-16 gap: no role check, so 403 is unreachable and stays a schema-gate finding.
    assert _statuses(FakeView()) == ["401", "429"]


def test_session_authenticated_write_can_answer_403_for_csrf():
    view = FakeView(authenticators=(SessionAuthentication,))
    assert "403" in _statuses(view, method="post", operation=JSON_BODY)


def test_write_with_body_documents_400_415_422():
    assert _statuses(FakeView(), method="patch", operation=JSON_BODY) == ["400", "401", "415", "422", "429"]


def test_path_identifier_documents_404():
    assert "404" in _statuses(FakeView(), path="/api/things/{thing_id}")


def test_declared_query_contract_documents_400():
    class QueryView(FakeView):
        pass

    assert "400" in _statuses(QueryView(query=True))


def test_read_without_query_validation_does_not_claim_400():
    # QRY-1 gap: unknown keys are ignored, so 400 is unreachable and stays a schema-gate finding.
    assert "400" not in _statuses(FakeView())


def test_unthrottled_view_does_not_claim_429():
    assert "429" not in _statuses(FakeView(throttles=()))


def test_public_operation_documents_no_401_or_403():
    view = FakeView(permissions=(AllowAny,))
    statuses = reachable_problem_statuses(view, "/api/things", "get", PUBLIC)
    assert "401" not in statuses and "403" not in statuses


def test_view_that_cannot_build_permissions_documents_nothing_extra():
    class Broken(FakeView):
        def get_permissions(self):
            raise RuntimeError("needs a real request")

    assert "403" not in _statuses(Broken())


def test_is_public_matches_the_schema_gate():
    assert is_public(PUBLIC) and is_public({"security": []})
    assert not is_public(AUTHENTICATED) and not is_public({})


def test_fully_configured_operation_satisfies_the_schema_gate():
    # A view that meets SEC-10, SEC-16 and QRY-1 gets every status the gate requires documented.
    class Complete(FakeView):
        pass

    view = Complete(permissions=(IsAuthenticated, RolePermission), query=True)
    operation = {**AUTHENTICATED, **JSON_BODY}
    for method in ("get", "post"):
        documented = set(reachable_problem_statuses(view, "/api/things/{thing_id}", method, operation))
        required = set(required_problem_statuses("/api/things/{thing_id}", method, operation, is_public=False))
        assert required <= documented, (method, required - documented)


def test_every_status_has_a_description_citing_a_rule():
    for status, description in DESCRIPTIONS.items():
        assert "(" in description and description.endswith(")."), status


def test_composed_permission_with_a_role_operand_documents_403():
    composed = IsAuthenticated & RolePermission
    assert "403" in _statuses(FakeView(permissions=(composed,)))


def test_composed_identity_only_permission_does_not_claim_403():
    composed = IsAuthenticated | AllowAny
    assert "403" not in _statuses(FakeView(permissions=(composed,)))


def test_or_with_an_identity_only_operand_does_not_claim_403():
    # HasAPIKeyAccess | IsAuthenticated admits every authenticated caller.
    composed = RolePermission | IsAuthenticated
    assert "403" not in _statuses(FakeView(permissions=(composed,)))


def test_or_of_two_role_checks_documents_403():
    composed = RolePermission | RolePermission
    assert "403" in _statuses(FakeView(permissions=(composed,)))


def test_view_without_authenticators_never_documents_401():
    # DRF answers 403, not 401, when no authenticator can issue a challenge (the auth views' PublicAuthAutoSchema).
    assert "401" not in _statuses(FakeView(authenticators=()))


class IdentityOnlyPermission(BasePermission):
    identity_only = True


class SilentAuthentication:
    """Like the key-device signature marker: identifies nobody and issues no challenge."""

    def authenticate_header(self, request):
        return None


def test_custom_identity_only_permission_does_not_claim_403():
    assert "403" not in _statuses(FakeView(permissions=(IdentityOnlyPermission,)))


def test_first_authenticator_without_a_challenge_never_documents_401():
    # DRF turns NotAuthenticated into 403 when the first authenticator returns no WWW-Authenticate challenge.
    assert "401" not in _statuses(FakeView(authenticators=(SilentAuthentication, BasicAuthentication)))


def test_placeholder_request_schema_is_not_a_body():
    placeholder = {"requestBody": {"content": {"application/json": {"schema": {}}}}}
    statuses = _statuses(FakeView(), method="post", operation=placeholder)
    assert not {"400", "415", "422"} & set(statuses)


def test_view_declares_statuses_its_handler_cannot_return():
    class RawBodyView(FakeView):
        openapi_unreachable_problems = frozenset({"415"})

    statuses = _statuses(RawBodyView(), method="post", operation=JSON_BODY)
    assert "415" not in statuses and "422" in statuses
