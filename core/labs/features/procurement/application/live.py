"""Push requisition changes to the people who have it open (ws/requisitions/{id}).

Best effort and after commit: a rolled-back write announces nothing, and a lost message only delays a refresh
(the presence heartbeat also returns the version). Messages carry ids and names, never field values: clients
refetch through the authorized HTTP API.
"""

from django.db import transaction
from django.utils import timezone

from core.labs.models import Requisition
from core.websocket.publish_service import publish_requisition_event

# Line fields a person can be editing in the sheet (presence hints only; they grant nothing).
SHEET_FIELDS = (
    ("description", "Description"),
    ("quantity", "Quantity"),
    ("unit", "Unit"),
    ("unit_price", "Unit price"),
    ("purpose", "Purpose"),
    ("priority_id", "Priority"),
    ("notes", "Notes"),
)


def person_ref(user) -> dict[str, int | str] | None:
    if user is None or not getattr(user, "pk", None):
        return None
    name = getattr(user, "display_name", "") or user.get_full_name() or user.get_username()
    return {"id": user.pk, "name": name}


def announce_requisition_change(*, requisition_id: int, action: str, actor, item_id: int | None = None) -> None:
    """Tell watchers, once the transaction commits, that the requisition (or one of its lines) changed."""
    actor_payload = person_ref(actor)

    def send() -> None:
        version = Requisition.objects.filter(pk=requisition_id).values_list("version", flat=True).first()
        publish_requisition_event(
            requisition_id,
            {
                "type": "requisition.changed",
                "requisition_id": requisition_id,
                "version": version,
                "action": action,
                "item_id": item_id,
                "actor": actor_payload,
                "at": timezone.now().isoformat(),
            },
        )

    transaction.on_commit(send)


def announce_requisition_presence(requisition_id: int, presence: dict[str, object]) -> None:
    publish_requisition_event(
        requisition_id,
        {
            "type": "requisition.presence",
            "requisition_id": requisition_id,
            "online": [person_ref(user) for user in presence["online"]],
            "editing": [
                {
                    "user": person_ref(entry["user"]),
                    "item_id": entry["item_id"],
                    "field": {"value": entry["field"], "label": dict(SHEET_FIELDS)[entry["field"]]},
                }
                for entry in presence["editing"]
            ],
        },
    )


__all__ = ["SHEET_FIELDS", "announce_requisition_change", "announce_requisition_presence", "person_ref"]
