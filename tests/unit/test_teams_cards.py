"""Shared Adaptive Card builder used by every Power Automate notification."""

from core.infrastructure.teams.cards import adaptive_card, plain


def test_layout_title_summary_facts_note_and_actions():
    card = adaptive_card(
        title="Booking confirmed",
        summary="Your booking is confirmed.",
        tone="success",
        facts=[("Booking code", "BK-1"), ("Project", None), ("Lab", "")],
        note="Reminder only.",
        actions=[("View booking", "https://mango.example/my-bookings"), ("Hidden", None)],
    )
    assert card["type"] == "AdaptiveCard" and card["version"] == "1.5"
    title, summary, facts, note = card["body"]
    assert (title["text"], title["color"], title["weight"]) == ("Booking confirmed", "Good", "Bolder")
    assert summary["text"] == "Your booking is confirmed."
    assert facts["items"][0]["facts"] == [{"title": "Booking code", "value": "BK-1"}]  # empty facts left out
    assert note["text"] == "Reminder only."
    assert card["actions"] == [
        {"type": "Action.OpenUrl", "title": "View booking", "url": "https://mango.example/my-bookings"}
    ]


def test_minimal_card_has_only_a_title():
    card = adaptive_card(title="Hello")
    assert len(card["body"]) == 1 and "actions" not in card
    assert card["body"][0]["color"] == "Accent"


def test_user_text_cannot_add_links_or_lines():
    assert plain("a\n\n- b [x](https://evil)") == "a - b [x] (https://evil)"
    assert plain(None) == ""
