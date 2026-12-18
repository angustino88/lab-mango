"""Supported bench booking commands and their frozen inputs."""

from .booking_policy import BenchBookingPolicy, SlotWatchPolicy, get_bench_booking_policy
from .cancel_for_downtime import CancelBookingsForDowntimeInput, cancel_bench_bookings_for_downtime
from .check_agent_booking_login import CheckAgentBookingLoginInput, check_agent_booking_login
from .check_booking import (
    BenchBookingCheck,
    BookingAlternative,
    BookingCheckResult,
    BookingPeriod,
    BookingProblem,
    CheckBenchBookingInput,
    check_bench_booking,
)
from .check_in_agent_booking import CheckInAgentBookingInput, check_in_agent_booking
from .complete_agent_booking import CompleteAgentBookingInput, complete_agent_booking
from .create_booking import CreateBenchBookingInput, create_bench_booking
from .decide_booking_approval import (
    DecideBenchBookingApprovalInput,
    DecideBenchBookingApprovalResult,
    decide_bench_booking_approval,
)
from .extend_agent_booking import ExtendAgentBookingInput, extend_agent_booking
from .idempotent_writes import IdempotentWriteResult, run_idempotent_booking_write
from .series import (
    BenchBookingSeriesCheck,
    BenchBookingSeriesResult,
    BenchBookingSeriesRule,
    CancelBenchBookingSeriesInput,
    SeriesSkip,
    cancel_bench_booking_series,
    check_bench_booking_series,
    create_bench_booking_series,
    ensure_can_manage_series,
    expand_series,
)
from .state_transitions import (
    activate_bench_booking_for_computing_activity,
    activate_bench_bookings,
    reconcile_bench_booking_statuses,
)
from .update_agent_booking_end_time import AgentBookingEndTimeInput, update_agent_booking_end_time
from .update_booking import UpdateBenchBookingInput, update_bench_booking

__all__ = [
    "BenchBookingSeriesCheck",
    "BenchBookingSeriesResult",
    "BenchBookingSeriesRule",
    "CancelBenchBookingSeriesInput",
    "SeriesSkip",
    "cancel_bench_booking_series",
    "check_bench_booking_series",
    "create_bench_booking_series",
    "ensure_can_manage_series",
    "expand_series",
    "BenchBookingCheck",
    "BookingAlternative",
    "BenchBookingPolicy",
    "BookingCheckResult",
    "BookingPeriod",
    "BookingProblem",
    "CheckBenchBookingInput",
    "IdempotentWriteResult",
    "SlotWatchPolicy",
    "check_bench_booking",
    "get_bench_booking_policy",
    "run_idempotent_booking_write",
    "CancelBookingsForDowntimeInput",
    "cancel_bench_bookings_for_downtime",
    "CheckAgentBookingLoginInput",
    "CheckInAgentBookingInput",
    "CompleteAgentBookingInput",
    "CreateBenchBookingInput",
    "DecideBenchBookingApprovalInput",
    "DecideBenchBookingApprovalResult",
    "ExtendAgentBookingInput",
    "AgentBookingEndTimeInput",
    "UpdateBenchBookingInput",
    "activate_bench_booking_for_computing_activity",
    "activate_bench_bookings",
    "check_agent_booking_login",
    "check_in_agent_booking",
    "complete_agent_booking",
    "create_bench_booking",
    "decide_bench_booking_approval",
    "extend_agent_booking",
    "reconcile_bench_booking_statuses",
    "update_bench_booking",
    "update_agent_booking_end_time",
]
