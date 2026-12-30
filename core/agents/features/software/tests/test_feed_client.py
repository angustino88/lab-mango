"""The Artifactory client, against answers in the format of a NuGet v2 feed."""

import pytest
import requests

from core.infrastructure.nuget import FeedError, NuGetFeed, authorization_header
from core.infrastructure.nuget.feed import parse_entries

from .feed import FEED_URL, atom, atom_entry, sha512_of


class _Answer:
    def __init__(self, status=200, body=b""):
        self.status_code = status
        self._body = body

    def __enter__(self):
        return self

    def __exit__(self, *_):
        return False

    def iter_content(self, _size):
        yield self._body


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
    server.answers = [_Answer(body=atom(atom_entry("a", "1.0")))] * 5
    assert len(list(feed().list_entries())) == 1
    assert len(server.asked) == 2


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
        parse_entries(body, base_url=FEED_URL)


@pytest.mark.parametrize("url", ["http://artifactory.example.test/nuget", "artifactory", "https://u:p@host/nuget"])
def test_only_https_without_credentials_in_the_address(url):
    with pytest.raises(FeedError):
        NuGetFeed(url, authorization="Bearer t")


def test_another_hash_algorithm_is_not_taken_for_sha512():
    entries = parse_entries(atom(atom_entry("a", "1.0", algorithm="SHA256")), base_url=FEED_URL)
    assert entries[0].sha512 == ""


def test_user_name_and_token_are_sent_as_basic():
    assert authorization_header(token="t", username="u") == "Basic dTp0"
