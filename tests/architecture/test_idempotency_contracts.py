"""Architecture guardrail for MECH-IDEMPOTENCY (``docs/api/mechanisms.md``).

An operation that declares ``Idempotency-Key`` with ``operation(idempotency=...)`` documents a behavior: its handler
must run the write through ``AppAPIView.idempotent``, or the header is documented and silently ignored. The reverse
(``idempotent()`` on a contract without the header) fails at runtime with ``TypeError``. Hand-written
``Idempotency-Key`` parameters are the local copies in ``api_mechanism_baseline.json``; that gate tracks them.
"""

import inspect

from django.urls import URLPattern, URLResolver, get_resolver

from core.common.api.api_views import AppAPIView
from core.common.api.idempotency import contract_idempotency_mode


def _walk_views(patterns):
    for entry in patterns:
        if isinstance(entry, URLResolver):
            yield from _walk_views(entry.url_patterns)
        elif isinstance(entry, URLPattern):
            view_class = getattr(entry.callback, "view_class", None) or getattr(entry.callback, "cls", None)
            if isinstance(view_class, type) and issubclass(view_class, AppAPIView):
                yield view_class


def _handler_source(view_class: type[AppAPIView], method: str) -> str:
    for owner in view_class.__mro__:
        handler = owner.__dict__.get(f"handle_{method}")
        if handler is not None:
            try:
                return inspect.getsource(handler)
            except OSError, TypeError:
                return ""
    return ""


def test_every_declared_idempotency_key_is_handled():
    missing = []
    for view_class in set(_walk_views(get_resolver().url_patterns)):
        for method in view_class.http_method_names:
            contract = getattr(view_class, f"{method}_contract", None)
            if contract is None or contract_idempotency_mode(contract) is None:
                continue
            if ".idempotent(" not in _handler_source(view_class, method):
                missing.append(f"{view_class.__module__}.{view_class.__qualname__}.handle_{method}")

    assert not missing, (
        "These operations declare Idempotency-Key but their handler does not call self.idempotent(...): "
        + ", ".join(sorted(missing))
    )
