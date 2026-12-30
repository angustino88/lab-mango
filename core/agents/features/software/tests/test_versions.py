import pytest

from core.agents.features.software.versions import NuGetVersion, VersionRange, is_package_name, is_version

parse = NuGetVersion.parse


def test_versions_are_ordered_by_number_not_by_text():
    in_order = ["1.0.0-alpha", "1.0.0-alpha.2", "1.0.0-alpha.10", "1.0.0-beta", "1.0.0", "1.0.0.1", "9.0", "10.0"]
    assert sorted(reversed(in_order), key=parse) == in_order


def test_a_digit_that_is_no_number_is_text():
    assert parse("1.0-\u00b2") > parse("1.0-9")


def test_missing_numbers_and_letter_case_do_not_matter():
    assert parse("1.0") == parse("1.0.0.0") and parse("1.0-RC1") == parse("1.0-rc1")


@pytest.mark.parametrize(
    ("text", "inside", "outside"),
    [
        ("", ["0.1", "99"], []),
        ("1.5", ["1.5", "9.0"], ["1.4.9"]),
        ("[1.5]", ["1.5.0"], ["1.5.1", "1.4"]),
        ("[1.0,2.0)", ["1.0", "1.99"], ["2.0", "0.9"]),
        ("(1.0,2.0]", ["1.1", "2.0"], ["1.0", "2.1"]),
        ("(,2.0)", ["0.1"], ["2.0"]),
        ("[1.0, )", ["1.0", "50.0"], ["0.9"]),
    ],
)
def test_ranges(text, inside, outside):
    wanted = VersionRange.parse(text)
    assert all(wanted.contains(parse(version)) for version in inside)
    assert not any(wanted.contains(parse(version)) for version in outside)


@pytest.mark.parametrize("text", ["(1.0)", "[1.0", "[]", "abc", "[1.0,2.0,3.0]"])
def test_unreadable_ranges_are_refused(text):
    with pytest.raises(ValueError):
        VersionRange.parse(text)


@pytest.mark.parametrize(
    "value",
    ["", "-y", "--source", "a b", "a;b", "a/b", "..", "a..b", "a\n", "a.", "é", "x" * 101, "a|b", "a%PATH%"]
    + ["all", "ALL", "packages.config", "git.nupkg", "git.nuspec"],
)
def test_names_that_could_be_an_option_a_path_or_a_command_are_refused(value):
    assert not is_package_name(value)


@pytest.mark.parametrize("value", ["", "latest", "1.0 --force", "1.0\n", "1.2.3.4.5", "1.0+build", "-1", "٣.0"])
def test_versions_that_are_not_versions_are_refused(value):
    assert not is_version(value)


@pytest.mark.parametrize("value", ["7zip", "git.install", "labmango.2.5.0", "chocolatey-core.extension", "_tool"])
def test_real_names_are_accepted(value):
    assert is_package_name(value)
