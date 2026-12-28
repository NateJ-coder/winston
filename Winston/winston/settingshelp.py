"""When a setting is what stops a request, Winston says which one, in the words Settings uses, and where it is.

He never switches a guarded setting on himself. He offers to open the place: "open that setting", typed or said at the PC,
opens Winston's Settings on that card.
"""
from __future__ import annotations

# what is blocking -> (the setting's name in Settings, the card it is on, that card's id on the page)
SETTINGS = {
    "screen_look": ("Looking at your screen", "How you like things", "likes"),
    "screen_ai": ("Letting Claude explain your screen", "How you like things", "likes"),
    "help_send": ("Sending email", "How you like things", "likes"),
    "outlook_send": ("Email and calendar", "Email and calendar", "microsoft"),
    "outlook_read": ("Read your emails", "Email and calendar", "microsoft"),
    "calendar_read": ("See your appointments", "Email and calendar", "microsoft"),
    "face_check": ("Recognising your face", "Recognising your face", "camera"),
    "meeting": ("the meeting question", "the top of my Settings window", ""),
}
OPEN_IT = "Say or type “open that setting” at your PC and I’ll open it."


def blocked(key: str, app=None, lead: str = "That’s switched off.") -> str:
    """The one sentence for him. Remembers the card, so "open that setting" knows which."""
    name, card, card_id = SETTINGS[key]
    if app is not None:
        app.blocked_setting = card_id
    where = f"It’s “{name}” in Settings" + ("" if name == card else f", under “{card}”")
    return f"{lead} {where}. {OPEN_IT}"


def open_last(app) -> str:
    """Opens Settings on the card of the setting that last stopped him, or just Settings."""
    card = getattr(app, "blocked_setting", "") or ""
    app.show_setting(card)
    return "Settings is open" + (" on that setting" if card else "")
