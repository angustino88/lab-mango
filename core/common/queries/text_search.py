"""Shared free-text search semantics for every ``q`` / ``search`` parameter.

A search term is split into tokens; a row matches when **every** token matches
**at least one** of the owner's declared fields (AND across tokens, OR across fields).
``"double quotes"`` keep a phrase together as one token.

A number never starts matching in the middle of a longer number: ``2`` does not find
``Desk 12`` and ``001`` does not find ``SN-0010``. How it may end depends on the token:

* a bare number (``001``, ``2``) must match whole, so ``001`` finds ``EQ-CMP-001`` but not
  ``EQ-CMP-010`` or a serial ``SN-0010``;
* a code that contains letters (``EQ-FRN-01``) may continue, so it lists ``EQ-FRN-01`` and
  ``EQ-FRN-010`` … ``EQ-FRN-019``.

Letters are matched as substrings, so ``furn`` finds ``Furniture`` and ``EQ-FRN`` finds
every ``EQ-FRN-…`` code.

Type-ahead pickers pass ``numbers="prefix"``: bare numbers may continue too, so typing
``Room 1`` keeps ``Room 12`` in view.

The module is technical: it builds a ``Q`` from caller-owned ORM paths and selects no model.
"""

import re
from collections.abc import Callable, Iterable
from typing import Literal

from django.db.models import Q

MAX_SEARCH_TOKENS = 8

NumberMatch = Literal["whole", "prefix"]

_TOKEN_RE = re.compile(r'"([^"]*)"|(\S+)')
# PostgreSQL ARE metacharacters. Python's re.escape also escapes "-", "&", "~", "#" and
# spaces, which PostgreSQL accepts too, but an explicit set keeps the pattern readable.
_REGEX_META_RE = re.compile(r"([.^$*+?()\[\]{}|\\])")


def search_tokens(term: str | None) -> list[str]:
    """Split a raw search term into at most ``MAX_SEARCH_TOKENS`` distinct tokens.

    Whitespace separates tokens; a double-quoted phrase is one token. Duplicates
    (case-insensitive) are dropped; order is preserved.
    """
    if not term:
        return []
    tokens: list[str] = []
    seen: set[str] = set()
    for quoted, bare in _TOKEN_RE.findall(term):
        token = " ".join((quoted if quoted else bare).split())
        token = token.strip('"')
        key = token.casefold()
        if not token or key in seen:
            continue
        seen.add(key)
        tokens.append(token)
        if len(tokens) == MAX_SEARCH_TOKENS:
            break
    return tokens


def _token_lookup(token: str, numbers: NumberMatch) -> tuple[str, str]:
    """Return the lookup name and value matching ``token`` with number-boundary edges."""
    leading_digit = token[0].isdigit()
    bare_number = not any(char.isalpha() for char in token)
    trailing_digit = numbers == "whole" and bare_number and token[-1].isdigit()
    if not (leading_digit or trailing_digit):
        return "icontains", token
    pattern = _REGEX_META_RE.sub(r"\\\1", token)
    if leading_digit:
        pattern = f"(^|[^0-9]){pattern}"
    if trailing_digit:
        pattern = f"{pattern}([^0-9]|$)"
    return "iregex", pattern


def text_search_q(
    term: str | None,
    fields: Iterable[str],
    *,
    substring_fields: Iterable[str] = (),
    also: Callable[[str], Q] | None = None,
    numbers: NumberMatch = "whole",
) -> Q:
    """Build the filter for ``term`` over ``fields``.

    ``substring_fields`` are matched with plain ``icontains`` per token (no whole-number
    rule); use them for columns a regular expression cannot read, such as JSON documents.
    ``numbers`` is ``"whole"`` for collection searches and ``"prefix"`` for type-ahead pickers.
    ``also(token)`` adds an owner-built alternative per token, for matches that need a
    subquery or a join condition (it usually calls ``text_search_q(token, ...)`` itself).
    An empty term returns an empty ``Q()`` (no restriction). A term with no fields matches nothing.
    """
    tokens = search_tokens(term)
    if not tokens:
        return Q()
    fields = tuple(fields)
    substring_fields = tuple(substring_fields)
    if not fields and not substring_fields and also is None:
        return Q(pk__in=[])
    condition = Q()
    for token in tokens:
        lookup, value = _token_lookup(token, numbers)
        any_field = Q()
        for path in fields:
            any_field |= Q(**{f"{path}__{lookup}": value})
        for path in substring_fields:
            any_field |= Q(**{f"{path}__icontains": token})
        if also is not None:
            any_field |= also(token)
        condition &= any_field
    return condition


__all__ = ["MAX_SEARCH_TOKENS", "NumberMatch", "search_tokens", "text_search_q"]
