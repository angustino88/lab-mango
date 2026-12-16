"""Key locker commands; each takes a frozen input and a keyword-only ``actor`` and owns its transaction."""

from .bookings import CancelKeyBookingInput, CreateKeyBookingInput, cancel_key_booking, create_key_booking
from .custody import CheckOutKeyInput, CloseKeyLoanInput, check_out_key, close_key_loan
from .devices import (
    ProcessResult,
    ResolveObservationInput,
    StoreResult,
    process_device_observations,
    receive_device_webhook,
    resolve_device_observation,
    store_device_events,
)
from .idempotent_writes import IdempotentWriteResult, run_idempotent_key_write
from .inventory import (
    AssignKeyInput,
    CreateKeyLockerInput,
    UpdateKeyInput,
    assign_key,
    create_key_locker,
    update_key,
)
from .policies import booking_policy, can_manage_keys

__all__ = [
    "ProcessResult",
    "ResolveObservationInput",
    "StoreResult",
    "process_device_observations",
    "receive_device_webhook",
    "resolve_device_observation",
    "store_device_events",
    "AssignKeyInput",
    "CancelKeyBookingInput",
    "CheckOutKeyInput",
    "CloseKeyLoanInput",
    "CreateKeyBookingInput",
    "CreateKeyLockerInput",
    "IdempotentWriteResult",
    "UpdateKeyInput",
    "assign_key",
    "booking_policy",
    "can_manage_keys",
    "cancel_key_booking",
    "check_out_key",
    "close_key_loan",
    "create_key_booking",
    "create_key_locker",
    "run_idempotent_key_write",
    "update_key",
]
