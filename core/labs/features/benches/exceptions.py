"""Stable bench business errors."""


from core.common.domain.errors import Conflict


class BenchConflict(Conflict):
    """Raised when a bench command conflicts with current domain state."""

    code = "bench_conflict"


class InvalidBenchTransition(BenchConflict):
    """A lifecycle change the transition table does not allow (409 ``invalid_state_transition``, ACT-3)."""

    code = "invalid_state_transition"
    default_message = "The lifecycle status cannot change this way."


__all__ = ["BenchConflict", "InvalidBenchTransition"]
