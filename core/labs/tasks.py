"""Labs module Celery task registry — imported for autodiscovery."""
from __future__ import annotations

# Analytics tasks
from core.labs.features.analytics.application.tasks import (
    send_storage_quota_alerts,
    snapshot_daily_active_benches,
    snapshot_daily_active_users,
    snapshot_daily_booking_volume,
    snapshot_daily_facility_visitors,
)

# Bench booking tasks
from core.labs.features.bench_bookings.tasks import (
    collect_booking_notifications_task,
    collect_slot_watch_notifications_task,
    deliver_booking_notifications_task,
    deliver_slot_watch_notifications_task,
    reconcile_bench_booking_statuses_task,
)

# Currency exchange rates
from core.labs.features.currencies.tasks import sync_exchange_rates_task

# Computing activity tasks
from core.labs.features.equipment.categories.computing.tasks import (
    mark_stale_computing_activities_offline_task,
)

# Equipment reservation tasks
from core.labs.features.equipment.tasks import (
    collect_overdue_reminders_task,
    deliver_overdue_reminders_task,
    expire_uncollected_reservations_task,
)

# 5S fix reminders
from core.labs.features.five_s_audit.tasks import remind_entries_task, remind_fixes_task, tick_schedules_task

# Key locker devices
from core.labs.features.keys.tasks import poll_key_devices_task, process_key_device_observations_task

# License alerts and license-check run retention
from core.labs.features.license_checks.tasks import purge_license_check_runs_task, send_license_alerts_task

# Device-observation retention
from core.labs.features.monitoring.tasks import purge_device_observation_history_task

# Telemetry storage, rollups, health and levels
from core.labs.features.telemetry.tasks import (
    evaluate_levels_task,
    maintain_telemetry_storage_task,
    roll_up_hours_task,
    roll_up_minutes_task,
    sweep_telemetry_task,
)

__all__ = [
    "sync_exchange_rates_task",
    "poll_key_devices_task",
    "process_key_device_observations_task",
    "collect_overdue_reminders_task",
    "collect_slot_watch_notifications_task",
    "deliver_slot_watch_notifications_task",
    "deliver_overdue_reminders_task",
    "evaluate_levels_task",
    "expire_uncollected_reservations_task",
    "collect_booking_notifications_task",
    "deliver_booking_notifications_task",
    "maintain_telemetry_storage_task",
    "mark_stale_computing_activities_offline_task",
    "purge_device_observation_history_task",
    "purge_license_check_runs_task",
    "remind_entries_task",
    "remind_fixes_task",
    "tick_schedules_task",
    "send_license_alerts_task",
    "reconcile_bench_booking_statuses_task",
    "roll_up_hours_task",
    "roll_up_minutes_task",
    "send_storage_quota_alerts",
    "snapshot_daily_active_benches",
    "snapshot_daily_active_users",
    "snapshot_daily_booking_volume",
    "snapshot_daily_facility_visitors",
    "sweep_telemetry_task",
]
