"""Adaptive Cards for Teams messages sent through Power Automate.

The backend builds the finished card so a flow only posts it ("Post card in a chat or channel" with the
``card`` field of the body); every feature shares one layout: a coloured title, a short summary, a fact list,
an optional note and up to two link buttons. Teams renders a Markdown subset in card text, so values pass
through ``plain``: line breaks are folded and link syntax is broken, so user-typed text cannot add a link.
"""

from collections.abc import Iterable, Sequence
from typing import Any

ADAPTIVE_CARD_VERSION = "1.5"

# Business tone -> Adaptive Card colour name.
TONE_COLORS = {
    "success": "Good",
    "warning": "Warning",
    "danger": "Attention",
    "info": "Accent",
    "neutral": "Default",
}


def plain(value: Any) -> str:
    """One line of text that cannot form a Markdown link (``[label](url)``)."""
    text = " ".join(str(value if value is not None else "").split())
    return text.replace("](", "] (")


def adaptive_card(
    *,
    title: str,
    summary: str = "",
    tone: str = "info",
    facts: Iterable[tuple[str, Any]] = (),
    note: str = "",
    actions: Sequence[tuple[str, str | None]] = (),
) -> dict[str, Any]:
    """An Adaptive Card 1.5 object. Facts with an empty value and actions without a URL are left out."""
    body: list[dict[str, Any]] = [
        {
            "type": "TextBlock",
            "text": plain(title),
            "wrap": True,
            "weight": "Bolder",
            "size": "Large",
            "color": TONE_COLORS.get(tone, "Accent"),
        }
    ]
    if summary:
        body.append({"type": "TextBlock", "text": plain(summary), "wrap": True, "spacing": "Small"})
    fact_items = [{"title": plain(name), "value": plain(value)} for name, value in facts if value not in (None, "")]
    if fact_items:
        body.append(
            {
                "type": "Container",
                "separator": True,
                "spacing": "Medium",
                "items": [{"type": "FactSet", "facts": fact_items}],
            }
        )
    if note:
        body.append(
            {
                "type": "TextBlock",
                "text": plain(note),
                "wrap": True,
                "spacing": "Medium",
                "isSubtle": True,
                "size": "Small",
            }
        )
    card: dict[str, Any] = {
        "$schema": "http://adaptivecards.io/schemas/adaptive-card.json",
        "type": "AdaptiveCard",
        "version": ADAPTIVE_CARD_VERSION,
        "msteams": {"width": "Full"},
        "body": body,
    }
    links = [{"type": "Action.OpenUrl", "title": label, "url": url} for label, url in actions if url][:2]
    if links:
        card["actions"] = links
    return card
