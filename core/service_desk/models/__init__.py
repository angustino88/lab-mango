"""Models for the Service Desk domain."""

from core.service_desk.models.activity import TicketActivity
from core.service_desk.models.approval import TicketApproval
from core.service_desk.models.attachment import TicketAttachment
from core.service_desk.models.canned_response import CannedResponse
from core.service_desk.models.category import TicketCategory
from core.service_desk.models.checklist import TicketChecklistItem
from core.service_desk.models.comment import TicketComment
from core.service_desk.models.label import TicketLabel
from core.service_desk.models.outage import TicketResourceOutage
from core.service_desk.models.outbox import NotificationOutbox
from core.service_desk.models.presence import TicketPresence
from core.service_desk.models.priority import TicketPriority
from core.service_desk.models.request_template import RequestTemplate
from core.service_desk.models.resource_link import TicketResourceLink
from core.service_desk.models.saved_view import TicketSavedView
from core.service_desk.models.settings import ServiceDeskSettings
from core.service_desk.models.sla_alert import TicketSlaAlert
from core.service_desk.models.status import TicketStatus
from core.service_desk.models.team import ServiceDeskTeam
from core.service_desk.models.ticket import Ticket, get_next_ticket_number
from core.service_desk.models.ticket_link import TicketLink
from core.service_desk.models.transition import TicketStatusTransition
from core.service_desk.models.watcher import TicketWatcher
from core.service_desk.models.work_log import TicketWorkLog, TicketWorkLogCreateReceipt

__all__ = [
    "TicketApproval",
    "TicketChecklistItem",
    "TicketResourceOutage",
    "TicketPresence",
    "RequestTemplate",
    "TicketSavedView",
    "TicketSlaAlert",
    "CannedResponse",
    "NotificationOutbox",
    "TicketCategory",
    "TicketLabel",
    "TicketPriority",
    "ServiceDeskSettings",
    "TicketStatus",
    "TicketStatusTransition",
    "ServiceDeskTeam",
    "Ticket",
    "TicketActivity",
    "TicketAttachment",
    "TicketComment",
    "TicketLink",
    "TicketResourceLink",
    "TicketWatcher",
    "TicketWorkLog",
    "TicketWorkLogCreateReceipt",
    "get_next_ticket_number",
]
