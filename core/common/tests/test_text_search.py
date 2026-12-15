"""Shared free-text search: tokenizing and the lookups it builds (no database)."""

import pytest
from django.db.models import Q

from core.common.queries.text_search import MAX_SEARCH_TOKENS, search_tokens, text_search_q


@pytest.mark.parametrize(
    "term,expected",
    [
        (None, []),
        ("", []),
        ("   ", []),
        ("EQ-FRN-01", ["EQ-FRN-01"]),
        ("  lab   desk ", ["lab", "desk"]),
        ('"lab desk" 02', ["lab desk", "02"]),
        ('"  lab   desk  "', ["lab desk"]),
        ('"unterminated phrase', ["unterminated", "phrase"]),
        ("Desk desk DESK", ["Desk"]),
        ('""', []),
    ],
)
def test_search_tokens(term, expected):
    assert search_tokens(term) == expected


def test_search_tokens_are_bounded():
    assert len(search_tokens(" ".join(f"t{n}x" for n in range(20)))) == MAX_SEARCH_TOKENS


def test_empty_term_does_not_restrict():
    assert text_search_q("  ", ("name",)) == Q()


def test_term_without_fields_matches_nothing():
    assert text_search_q("abc", ()) == Q(pk__in=[])


def test_letters_only_token_is_a_substring_match():
    assert text_search_q("abc", ("sku", "name")) == Q(sku__icontains="abc") | Q(name__icontains="abc")


def test_tokens_are_combined_with_and_fields_with_or():
    condition = text_search_q("lab desk", ("sku", "name"))
    assert condition == (Q(sku__icontains="lab") | Q(name__icontains="lab")) & (
        Q(sku__icontains="desk") | Q(name__icontains="desk")
    )


@pytest.mark.parametrize(
    "token,numbers,pattern",
    [
        ("EQ-FRN-01", "whole", None),
        ("01", "whole", "(^|[^0-9])01([^0-9]|$)"),
        ("2x", "whole", "(^|[^0-9])2x"),
        ("10.0.0.1", "whole", r"(^|[^0-9])10\.0\.0\.1([^0-9]|$)"),
        ("a+b(1", "whole", None),
        ("1.5", "whole", r"(^|[^0-9])1\.5([^0-9]|$)"),
        ("10:00", "whole", r"(^|[^0-9])10:00([^0-9]|$)"),
        ("a+b(1)", "whole", None),
        ("EQ-FRN-01", "prefix", None),
        ("01", "prefix", "(^|[^0-9])01"),
    ],
)
def test_numbers_are_matched_on_digit_boundaries(token, numbers, pattern):
    condition = text_search_q(token, ("sku",), numbers=numbers)
    if pattern is None:
        assert condition == Q(sku__icontains=token)
    else:
        assert condition == Q(sku__iregex=pattern)


def test_substring_fields_keep_plain_contains():
    condition = text_search_q("01", ("name",), substring_fields=("hardware_ids",))
    assert condition == Q(name__iregex="(^|[^0-9])01([^0-9]|$)") | Q(hardware_ids__icontains="01")


def test_also_adds_an_alternative_per_token():
    seen = []

    def also(token):
        seen.append(token)
        return Q(extra=token)

    condition = text_search_q("a b", ("name",), also=also)
    assert seen == ["a", "b"]
    assert condition == (Q(name__icontains="a") | Q(extra="a")) & (Q(name__icontains="b") | Q(extra="b"))
