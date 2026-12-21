"""Read query selectors for service desk tickets."""

from core.service_desk.features.tickets.queries.get_ticket import get_ticket_by_key
from core.service_desk.features.tickets.queries.items import (
    get_config_record,
    get_ticket_attachment,
    get_ticket_comment,
    get_ticket_link,
    list_ticket_comments,
)
from core.service_desk.features.tickets.queries.list_tickets import list_tickets
from core.service_desk.features.tickets.queries.options import (
    get_category_options,
    get_label_options,
    get_priority_options,
    get_service_desk_people_options,
    get_status_options,
    get_team_options,
)
from core.service_desk.features.tickets.queries.resource_history import get_resource_ticket_summary
from core.service_desk.features.tickets.queries.stats import get_queue_stats

__all__ = [
    "get_category_options",
    "get_config_record",
    "get_label_options",
    "get_priority_options",
    "get_queue_stats",
    "get_resource_ticket_summary",
    "get_status_options",
    "get_service_desk_people_options",
    "get_team_options",
    "get_ticket_attachment",
    "get_ticket_by_key",
    "get_ticket_comment",
    "get_ticket_link",
    "list_ticket_comments",
    "list_tickets",
]
