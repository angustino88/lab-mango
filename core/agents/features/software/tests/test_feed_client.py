"""The Artifactory client, against answers in the format of a NuGet v2 feed."""

from types import SimpleNamespace

import pytest
import requests
from urllib3.exceptions import ProtocolError

from core.infrastructure.nuget import FeedError, NuGetFeed, authorization_header
from core.infrastructure.nuget import feed as nuget_feed
from core.infrastructure.nuget.feed import parse_page

from .feed import FEED_URL, atom, atom_entry, sha512_of


class _Answer:
    def __init__(self, status=200, body=b""):
        self.status_code = status
        self._body = body

    def __enter__(self):
        return self

    def __exit__(self, *_):
        return False

    @property
    def raw(self):
        return self

    def read1(self, _size, decode_content):
        assert decode_content is True
        body, self._body = self._body, b""
        return body


@pytest.fixture
def server(monkeypatch):
    """Answers each request with the next item; keeps what was asked."""

    class Server:
        answers: list = []
        asked: list = []

    server = Server()
    server.answers, server.asked = [], []

    def get(session, url, **options):
        server.asked.append((session.trust_env, url, options))
        answer = server.answers.pop(0) if server.answers else _Answer(body=atom())
        if isinstance(answer, Exception):
            raise answer
        return answer

    monkeypatch.setattr(requests.Session, "get", get)
    return server


def feed():
    return NuGetFeed(FEED_URL, authorization=authorization_header(token="t"))


def test_reads_every_page_until_an_empty_one(server):
    server.answers = [
        _Answer(body=atom(atom_entry("a", "1.0"), atom_entry("a", "2.0"))),
        _Answer(body=atom(atom_entry("b", "1.0", dependencies="driver:[1.0,2.0):net45|::net40|x"))),
    ]
    entries = list(feed().list_entries())

    assert [(item.name, item.version) for item in entries] == [("a", "1.0"), ("a", "2.0"), ("b", "1.0")]
    assert [asked[2]["params"]["$skip"] for asked in server.asked] == ["0", "2", "3"]
    assert entries[0].sha512 == sha512_of("a", "1.0")
    assert entries[0].download_url == f"{FEED_URL}/Download/a/1.0"
    assert entries[0].size_bytes == 2048
    assert entries[2].dependencies == (("driver", "[1.0,2.0)"), ("x", ""))


def test_a_server_that_repeats_the_first_page_does_not_loop(server):
    server.answers = [_Answer(body=atom(atom_entry("a", "1.0"))) for _ in range(5)]
    assert len(list(feed().list_entries())) == 1
    assert len(server.asked) == 2


def test_a_full_page_that_is_repeated_is_not_the_whole_list(server, monkeypatch):
    monkeypatch.setattr(nuget_feed, "PAGE_SIZE", 1)
    server.answers = [_Answer(body=atom(atom_entry("a", "1.0"))) for _ in range(2)]
    with pytest.raises(FeedError) as caught:
        list(feed().list_entries())
    assert caught.value.code == "bad_response"


def test_a_server_that_says_there_is_more_but_repeats_itself_is_not_believed(server):
    page = atom(atom_entry("a", "1.0")).replace(b"</feed>", b'<link rel="next" href="https://x.test"/></feed>')
    server.answers = [_Answer(body=page), _Answer(body=page)]
    with pytest.raises(FeedError) as caught:
        list(feed().list_entries())
    assert caught.value.code == "bad_response"


def test_entries_that_cannot_be_read_do_not_end_the_list(server):
    bad = "<entry><title>x</title></entry>"
    server.answers = [_Answer(body=atom(atom_entry("a", "1.0"), bad)), _Answer(body=atom(atom_entry("z", "1.0")))]
    assert [item.name for item in feed().list_entries()] == ["a", "z"]
    assert [asked[2]["params"]["$skip"] for asked in server.asked] == ["0", "2", "3"]

    server.answers = [_Answer(body=atom(atom_entry("a", "1.0"))), _Answer(body=atom(bad, bad))]
    with pytest.raises(FeedError):
        list(feed().list_entries())


@pytest.mark.parametrize(("name", "value"), [("MAX_PAGE_BYTES", 100), ("MAX_ENTRIES", 1)])
def test_a_repository_beyond_a_limit_is_refused(server, monkeypatch, name, value):
    monkeypatch.setattr(nuget_feed, name, value)
    server.answers = [_Answer(body=atom(atom_entry("a", "1.0"), atom_entry("b", "1.0")))]
    with pytest.raises(FeedError) as caught:
        list(feed().list_entries())
    assert caught.value.code == "too_large"


def test_an_unknown_encoding_is_a_bad_answer():
    with pytest.raises(FeedError):
        parse_page(b'<?xml version="1.0" encoding="klingon"?><feed/>', base_url=FEED_URL)


def test_an_answer_that_never_ends_meets_the_time_limit(server, monkeypatch):
    now = [0.0]
    monkeypatch.setattr(nuget_feed, "time", SimpleNamespace(monotonic=lambda: now[0]))
    answer = _Answer()

    def read1(_size, decode_content):
        now[0] += 60
        return b" "

    answer.read1 = read1
    server.answers = [answer]
    with pytest.raises(FeedError) as caught:
        list(feed().list_entries())
    assert caught.value.code == "unreachable"
    assert now[0] <= nuget_feed.MAX_SECONDS + 60


def test_a_connection_lost_in_the_middle_is_reported(server):
    answer = _Answer()

    def read1(_size, decode_content):
        raise ProtocolError("artifactory.example.test closed")

    answer.read1 = read1
    server.answers = [answer]
    with pytest.raises(FeedError) as caught:
        list(feed().list_entries())
    assert str(caught.value) == "unreachable"


@pytest.mark.parametrize(
    "source",
    [
        "https://evil.example.test/7zip.nupkg",
        "http://artifactory.example.test/artifactory/api/nuget/tools/x",
        "../other/Download/a/1.0",
        "%2e%2e/other/a",
        "..%2Fother/a",
        "a\\..\\b",
        "//[bad/a",
        "https://user@artifactory.example.test/artifactory/api/nuget/tools/a",
        "https://artifactory.example.test:8443/artifactory/api/nuget/tools/a",
    ],
)
def test_a_file_outside_the_repository_has_no_address(source):
    body = atom(atom_entry("a", "1.0")).replace(b"Download/a/1.0", source.encode())
    (entry,) = parse_page(body, base_url=f"{FEED_URL}/").entries
    assert entry.download_url == ""


def test_the_token_goes_only_to_the_configured_address(server):
    list(feed().list_entries())
    trust_env, url, options = server.asked[0]
    assert url == f"{FEED_URL}/Search()"
    assert options["headers"]["Authorization"] == "Bearer t"
    assert options["allow_redirects"] is False
    assert options["timeout"] and trust_env is False and "verify" not in options


@pytest.mark.parametrize(
    ("answer", "code"),
    [
        (_Answer(401), "access_denied"),
        (_Answer(403), "access_denied"),
        (_Answer(404), "not_found"),
        (_Answer(302), "bad_response"),
        (_Answer(503), "unreachable"),
        (requests.ConnectionError("artifactory.example.test refused"), "unreachable"),
        (_Answer(body=b"<html>Sign in</html>"), "bad_response"),
        (_Answer(body=b"not xml"), "bad_response"),
    ],
)
def test_a_failed_second_page_fails_the_whole_read(server, answer, code):
    server.answers = [_Answer(body=atom(atom_entry("a", "1.0"))), answer]
    with pytest.raises(FeedError) as caught:
        list(feed().list_entries())
    assert caught.value.code == code
    assert str(caught.value) == code  # no address, no token


def test_a_document_type_declaration_is_refused():
    body = b'<?xml version="1.0"?><!DOCTYPE feed [<!ENTITY a "aaaa">]><feed xmlns="http://www.w3.org/2005/Atom">&a;</feed>'
    with pytest.raises(FeedError):
        parse_page(body, base_url=FEED_URL)


@pytest.mark.parametrize("url", ["http://artifactory.example.test/nuget", "artifactory", "https://u:p@host/nuget"])
def test_only_https_without_credentials_in_the_address(url):
    with pytest.raises(FeedError):
        NuGetFeed(url, authorization="Bearer t")


def test_another_hash_algorithm_is_not_taken_for_sha512():
    entries = parse_page(atom(atom_entry("a", "1.0", algorithm="SHA256")), base_url=FEED_URL).entries
    assert entries[0].sha512 == ""


def test_user_name_and_token_are_sent_as_basic():
    assert authorization_header(token="t", username="u") == "Basic dTp0"
