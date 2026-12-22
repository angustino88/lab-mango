"""Service Desk Celery tasks auto-discovery root."""

from core.service_desk.features.tickets.application.tasks import (
    auto_close_resolved_tickets,
    flag_sla_breaches,
    process_notification_outbox,
    purge_ticket_presence,
    scan_pending_attachments,
    send_sla_warnings,
)

__all__ = [
    "auto_close_resolved_tickets",
    "flag_sla_breaches",
    "process_notification_outbox",
    "purge_ticket_presence",
    "scan_pending_attachments",
    "send_sla_warnings",
]
