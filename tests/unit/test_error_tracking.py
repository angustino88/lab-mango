"""Error tracking (config/settings/error_tracking.py): off without a DSN, and nothing personal leaves the server."""

import json

import environ
import httpx
import pytest
import sentry_sdk
from django.urls import path
from rest_framework.response import Response
from rest_framework.views import APIView
from sentry_sdk.transport import Transport

from config.settings.error_tracking import error_tracking_options, init_error_tracking

DSN = "https://public@glitchtip.example.com/1"
SECRET_BODY = "hunter2-secret-body"
SECRET_COOKIE = "session-cookie-value"
SECRET_TOKEN = "bearer-token-value"
SECRET_QUERY = "query-token-value"


class _FailingView(APIView):
    authentication_classes: list = []
    permission_classes: list = []

    def post(self, request):
        # Built at run time, so only a captured frame variable could carry it (source lines are sent).
        local_email = "-".join(("person", "local")) + "@example.com"  # noqa: F841
        raise RuntimeError("unexpected failure in view")

    def get(self, request):
        return Response({"data": {}})


urlpatterns = [path("failing", _FailingView.as_view())]


class _CapturingTransport(Transport):
    def __init__(self, options=None):
        super().__init__(options)
        self.envelopes = []

    def capture_envelope(self, envelope):
        self.envelopes.append(envelope)

    def events(self):
        return [
            item.payload.json
            for envelope in self.envelopes
            for item in envelope.items
            if item.type == "event" and item.payload.json is not None
        ]


def _env(monkeypatch, **values):
    for key in ("SENTRY_DSN", "SENTRY_ENVIRONMENT", "SENTRY_RELEASE", "SENTRY_TRACES_SAMPLE_RATE", "BACKEND_ID"):
        monkeypatch.delenv(key, raising=False)
    for key, value in values.items():
        monkeypatch.setenv(key, value)
    return environ.Env()


@pytest.fixture
def capturing_sdk(monkeypatch):
    """Start the SDK exactly as production does, but deliver events to memory instead of GlitchTip."""
    transport = _CapturingTransport()
    real_init = sentry_sdk.init
    monkeypatch.setattr(sentry_sdk, "init", lambda **options: real_init(**options, transport=transport))
    env = _env(monkeypatch, SENTRY_DSN=DSN, SENTRY_RELEASE="abc1234", BACKEND_ID="workspace-a")
    assert init_error_tracking(env) is True
    yield transport
    sentry_sdk.get_client().close()
    sentry_sdk.get_global_scope().set_client(None)  # back to the do-nothing client: later tests send nothing
    assert not sentry_sdk.get_client().is_active()
    sentry_sdk.get_global_scope().remove_tag("backend_id")


def test_off_without_dsn(monkeypatch):
    env = _env(monkeypatch)

    assert error_tracking_options(env) is None
    assert init_error_tracking(env) is False


def test_options_collect_no_personal_data(monkeypatch):
    options = error_tracking_options(_env(monkeypatch, SENTRY_DSN=DSN))

    assert options is not None
    collection = options["data_collection"]
    assert collection["user_info"] is False
    assert collection["cookies"] == {"mode": "off"}
    assert collection["http_bodies"] == []
    assert collection["database_query_data"] is False
    assert collection["queues"] is False
    assert collection["stack_frame_variables"] is False
    assert collection["http_headers"]["request"]["mode"] == "allowlist"
    assert options["traces_sample_rate"] == 0.0
    assert options["environment"] == "production"
    assert options["release"] is None


def test_environment_release_and_sampling_come_from_settings(monkeypatch):
    env = _env(
        monkeypatch,
        SENTRY_DSN=DSN,
        SENTRY_ENVIRONMENT="staging",
        SENTRY_RELEASE="abc1234",
        SENTRY_TRACES_SAMPLE_RATE="0.1",
    )

    options = error_tracking_options(env)

    assert options is not None
    assert (options["environment"], options["release"], options["traces_sample_rate"]) == ("staging", "abc1234", 0.1)


async def _post_through_asgi(path: str, **kwargs) -> httpx.Response:
    """Production serves Django through ASGI (Uvicorn); the SDK attaches request data in the ASGI handler,
    which Django's test client bypasses."""
    from django.core.asgi import get_asgi_application

    transport = httpx.ASGITransport(app=get_asgi_application())
    async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as http:
        return await http.post(path, **kwargs)


@pytest.mark.urls(__name__)
async def test_unhandled_api_error_is_reported_without_personal_data(capturing_sdk, settings):
    settings.ALLOWED_HOSTS = ["testserver"]
    response = await _post_through_asgi(
        f"/failing?q=lab&token={SECRET_QUERY}",
        content=json.dumps({"password": SECRET_BODY}),
        headers={
            "content-type": "application/json",
            "cookie": f"sessionid={SECRET_COOKIE}",
            "authorization": f"Bearer {SECRET_TOKEN}",
            "user-agent": "probe/1",
        },
    )
    sentry_sdk.flush()

    assert response.status_code == 500
    events = capturing_sdk.events()
    assert len(events) == 1
    event = events[0]
    serialized = json.dumps(event)
    assert "unexpected failure in view" in serialized
    assert event["tags"]["backend_id"] == "workspace-a"
    assert event["release"] == "abc1234"
    for secret in (SECRET_BODY, SECRET_COOKIE, SECRET_TOKEN, SECRET_QUERY, "person-local@example.com"):
        assert secret not in serialized
    assert not (event.get("user") or {}).get("ip_address")
    # What is kept helps debugging: method, URL, query keys and harmless headers.
    request = event["request"]
    assert (request["method"], request["url"]) == ("POST", "http://testserver/failing")
    assert request["headers"]["user-agent"] == "probe/1"
    assert request["headers"]["cookie"] == request["headers"]["authorization"] == "[Filtered]"
    assert "data" not in request


@pytest.mark.urls(__name__)
def test_successful_requests_send_nothing(capturing_sdk, client):
    assert client.get("/failing").status_code == 200
    sentry_sdk.flush()

    assert capturing_sdk.events() == []


def test_disallowed_host_noise_is_not_reported(capturing_sdk):
    import logging

    logging.getLogger("django.security.DisallowedHost").error("Invalid HTTP_HOST header: 'scanner.example'")
    sentry_sdk.flush()

    assert capturing_sdk.events() == []
