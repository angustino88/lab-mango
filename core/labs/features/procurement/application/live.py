"""Push requisition changes to the people who have it open (ws/requisitions/{id}).

Best effort and after commit: a rolled-back write announces nothing, and a lost message only delays a refresh
(the presence heartbeat also returns the version). Messages carry ids and names, never field values: clients
refetch through the authorized HTTP API.
"""

from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar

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
    """The standard user relation ``{id, username, display_name}`` (REL-3), as in the HTTP responses."""
    if user is None or not getattr(user, "pk", None):
        return None
    username = user.get_username()
    display_name = getattr(user, "display_name", "") or user.get_full_name() or username
    return {"id": user.pk, "username": username, "display_name": display_name}


# Set while one command writes many lines, so watchers get one message (and refetch once) per command.
_batch: ContextVar[dict | None] = ContextVar("requisition_live_batch", default=None)


@contextmanager
def batched_changes(*, requisition_id: int, actor) -> Iterator[None]:
    """Collect the changes announced inside the block and announce them once (after commit) as one message."""
    state: dict = {"requisition_id": requisition_id, "item_ids": [], "actions": []}
    token = _batch.set(state)
    try:
        yield
    finally:
        _batch.reset(token)
    if state["actions"]:
        _announce(requisition_id, "batch", actor, item_ids=state["item_ids"])


def announce_requisition_change(*, requisition_id: int, action: str, actor, item_id: int | None = None) -> None:
    """Tell watchers, once the transaction commits, that the requisition (or one of its lines) changed."""
    batch = _batch.get()
    if batch is not None and batch["requisition_id"] == requisition_id:
        batch["actions"].append(action)
        if item_id is not None and item_id not in batch["item_ids"]:
            batch["item_ids"].append(item_id)
        return
    _announce(requisition_id, action, actor, item_ids=[item_id] if item_id is not None else [])


def _announce(requisition_id: int, action: str, actor, *, item_ids: list[int]) -> None:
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
                "item_id": item_ids[0] if len(item_ids) == 1 else None,
                "item_ids": item_ids,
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
                    "is_typing": entry["typing"],
                }
                for entry in presence["editing"]
            ],
        },
    )


__all__ = [
    "SHEET_FIELDS",
    "announce_requisition_change",
    "batched_changes",
    "announce_requisition_presence",
    "person_ref",
]
