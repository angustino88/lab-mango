"""Copying the repository into the catalog, and reading it as an operator."""

import threading
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace

import pytest
from django.db import IntegrityError, connection, transaction

from config.celery_app import app
from core.agents.features.commands.tests.conftest import client_for, make_user
from core.agents.features.software.application import sync_catalog
from core.agents.features.software.queries import catalog_status
from core.agents.models import SoftwarePackage, SoftwareRelease
from core.infrastructure.nuget import FeedError, FeedErrorCode

from .feed import entry

URL = "/api/software-packages"
pytestmark = pytest.mark.django_db


def sync(*entries):
    return sync_catalog(read_entries=lambda: list(entries))


def test_newest_version_is_chosen_by_number_and_not_a_prerelease(catalog):
    assert SoftwarePackage.objects.get(name="7zip").latest_version == "23.1.0"


def test_the_newest_is_one_that_can_be_installed(repository):
    sync(entry("7zip", "9.0.0"), replace(entry("7zip", "23.1.0"), download_url=""))
    assert SoftwarePackage.objects.get(name="7zip").latest_version == "9.0.0"
    sync(entry("7zip", "9.0.0"), entry("7zip", "23.1.0"))
    assert SoftwarePackage.objects.get(name="7zip").latest_version == "23.1.0"


def test_running_twice_changes_nothing(catalog):
    before = list(SoftwareRelease.objects.order_by("pk").values())
    first = sync(entry("7zip", "9.0.0"))
    again = list(SoftwareRelease.objects.order_by("pk").values())
    assert first.error_code == "" and len(before) == len(again)
    sync(entry("7zip", "9.0.0"))
    assert list(SoftwareRelease.objects.order_by("pk").values()) == again


def test_what_disappears_is_kept_but_not_listed_and_can_come_back(catalog):
    sync(entry("7zip", "9.0.0"))
    assert set(SoftwarePackage.objects.filter(is_listed=True).values_list("name", flat=True)) == {"7zip"}
    assert SoftwarePackage.objects.get(name="7zip").latest_version == "9.0.0"
    assert not SoftwareRelease.objects.get(package__name="7zip", version="23.1.0").is_listed
    sync(entry("7zip", "23.1.0"), entry("driver", "1.0.0"))
    assert SoftwarePackage.objects.get(name="driver").is_listed
    assert SoftwarePackage.objects.filter(name="7zip").count() == 1


def test_a_failed_read_keeps_the_list_and_says_why(catalog):
    synced = catalog_status().synced_at

    def refused():
        yield entry("7zip", "9.0.0")
        raise FeedError(FeedErrorCode.ACCESS_DENIED)

    assert sync_catalog(read_entries=refused).error_code == "access_denied"
    status = catalog_status()
    assert (status.synced_at, status.error_code) == (synced, "access_denied")
    assert SoftwarePackage.objects.filter(is_listed=True).count() == 4


def test_an_empty_answer_does_not_empty_the_list(catalog):
    assert sync().error_code == "empty_catalog"
    assert SoftwarePackage.objects.filter(is_listed=True).count() == 4


def test_entries_with_a_dangerous_name_or_version_are_skipped(repository):
    result = sync(entry("good", "1.0"), entry("--force", "1.0"), entry("a b", "1.0"), entry("good", "1.0 --pre"))
    assert (result.releases, result.skipped) == (1, 3)


def test_a_repository_whose_files_are_elsewhere_is_an_error(catalog):
    elsewhere = replace(entry("7zip", "23.1.0"), download_url="")
    assert sync(elsewhere).error_code == "bad_response"
    assert SoftwareRelease.objects.exclude(download_url="").exists()  # the last good list stays


def test_a_time_without_an_offset_is_utc(repository):
    sync(entry("good", "1.0", published_at="2026-11-02T08:00:00"))
    assert SoftwareRelease.objects.get().published_at.isoformat() == "2026-11-02T08:00:00+00:00"


@pytest.mark.parametrize("value", ["1900-01-01T00:00:00", "9999-12-31T23:59:59-05:00", "2026-13-01T00:00:00", "x"])
def test_a_time_that_means_nothing_is_left_out(repository, value):
    sync(entry("good", "1.0", published_at=value))
    assert SoftwareRelease.objects.get().published_at is None


def test_a_slow_older_read_does_not_replace_a_newer_one(repository):
    def slow():
        sync(entry("a", "1.0"), entry("b", "1.0"))  # another worker reads later and finishes first
        return [entry("a", "1.0")]

    assert sync_catalog(read_entries=slow).error_code == ""
    assert SoftwarePackage.objects.get(name="b").is_listed


@pytest.mark.django_db(transaction=True)
def test_two_syncs_at_once_store_one_list(repository):
    sync(entry("old", "1.0"))
    entries = [entry(f"p{number}", f"{version}.0") for number in range(40) for version in range(3)]
    barrier = threading.Barrier(2)

    def run():
        try:
            barrier.wait()
            return sync_catalog(read_entries=lambda: entries).error_code
        finally:
            connection.close()

    with ThreadPoolExecutor(max_workers=2) as executor:
        assert [item.result(timeout=30) for item in [executor.submit(run) for _ in range(2)]] == ["", ""]
    assert SoftwarePackage.objects.filter(is_listed=True).count() == 40
    assert SoftwareRelease.objects.count() == 121


def test_nothing_is_read_without_configuration(settings):
    settings.SOFTWARE_ARTIFACTORY_URL = settings.SOFTWARE_ARTIFACTORY_TOKEN = ""
    assert sync_catalog().error_code == "not_configured"


def test_an_address_without_https_is_reported_and_not_contacted(repository, settings):
    settings.SOFTWARE_ARTIFACTORY_URL = "http://artifactory.example.test/nuget"
    assert sync_catalog().error_code == "not_https"


def test_the_database_keeps_one_row_per_name_whatever_the_case(catalog):
    with pytest.raises(IntegrityError), transaction.atomic():
        SoftwarePackage.objects.create(name="7ZIP")


def test_the_database_refuses_a_hash_that_is_not_sha512(catalog):
    with pytest.raises(IntegrityError), transaction.atomic():
        SoftwareRelease.objects.update(sha512="abc")


def test_sync_is_scheduled(settings):
    app.loader.import_default_modules()
    assert settings.CELERY_BEAT_SCHEDULE["agent-software-catalog-sync"]["task"] in app.tasks


# --- Reading -----------------------------------------------------------------------------------------------------


def test_list_leaves_out_what_cannot_be_installed_here(catalog, operator_client, django_assert_max_num_queries):
    with django_assert_max_num_queries(8):
        response = operator_client.get(URL)
    assert response.status_code == 200
    assert [item["name"] for item in response.json()["data"]] == ["7zip", "driver", "scope"]


def test_search(catalog, operator_client):
    assert [item["name"] for item in operator_client.get(URL, {"q": "ZIP"}).json()["data"]] == ["7zip"]
    assert operator_client.get(URL, {"name": "x"}).status_code == 400


def test_detail_lists_versions_newest_first(catalog, operator_client):
    package = SoftwarePackage.objects.get(name="7zip")
    SoftwareRelease.objects.filter(package=package, version="9.0.0").update(sha512="")
    versions = operator_client.get(f"{URL}/{package.pk}").json()["data"]["versions"]
    assert [(item["version"], item["is_installable"]) for item in versions] == [
        ("24.0.0-beta1", True),
        ("23.1.0", True),
        ("9.0.0", False),
    ]


def test_detail_takes_the_same_queries_for_any_number_of_versions(
    repository, operator_client, django_assert_max_num_queries
):
    sync(entry("one", "1.0"), *(entry("many", f"{number}.0") for number in range(20)))
    ids = {package.name: package.pk for package in SoftwarePackage.objects.all()}
    operator_client.get(f"{URL}/{ids['one']}")
    with django_assert_max_num_queries(8) as queries:
        operator_client.get(f"{URL}/{ids['one']}")
        budget = len(queries)
    with django_assert_max_num_queries(budget):
        assert len(operator_client.get(f"{URL}/{ids['many']}").json()["data"]["versions"]) == 20


def test_unknown_protected_and_unlisted_packages_are_the_same_404(catalog, operator_client):
    protected = SoftwarePackage.objects.get(name="labmango")
    missing = operator_client.get(f"{URL}/999999")
    hidden = operator_client.get(f"{URL}/{protected.pk}")
    assert missing.status_code == hidden.status_code == 404
    assert missing.json()["error"]["message"] == hidden.json()["error"]["message"]


@pytest.mark.parametrize("role", [None, "member", "finance", "storekeeper"])
def test_only_lab_operators_read_the_catalog(catalog, role):
    package = SoftwarePackage.objects.get(name="7zip")
    client = client_for(make_user(f"reader-{role}", role))
    assert client.get(URL).status_code == 403
    assert client.get(f"{URL}/{package.pk}").status_code == 403
