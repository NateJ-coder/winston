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
    "calendar_shared": ("Shared calendars", "Email and calendar", "microsoft"),
    "face_check": ("Recognising your face", "Recognising your face", "camera"),
    "meeting": ("the meeting question", "the top of my Settings window", ""),
    "mailbox": ("Add a mailbox", "Email and calendar", "microsoft"),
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


# Adding one of his other mailboxes, a step at a time. He types every password himself; Winston never types, sees or says one.
MAILBOX_STEPS = {
    "fuzio": ("Under “Other mailboxes”, open “Add a mailbox” and leave the kind on “fuzio.co.za”.",
              "Type the email address, then that mailbox’s own password. You type it yourself; I never see it.",
              "Tick “Winston may read this” if you want me to. Other people’s mail to a shared address becomes readable to me too.",
              "Press “Add this mailbox”. If the server refuses, the password is not the one for that mailbox."),
    "proton": ("Open Proton Mail Bridge on this PC first. Under your account it shows a password made for mail programs; that is the one I need, not your Proton password.",
               "In the Bridge, open Settings, then Advanced settings, and press “Export TLS certificates”. Remember the folder.",
               "In my Settings, under “Other mailboxes”, open “Add a mailbox” and choose “Proton Mail, through the Bridge on this PC”.",
               "Type the email address and the Bridge’s password yourself, then press “Choose the Bridge’s certificate” and pick cert.pem from that folder.",
               "Tick “Winston may read this” only if you want me to, and press “Add this mailbox”. I can reach it only while the Bridge is running."),
}


def mailbox_guide(kind: str, app=None) -> str:
    """What to do to add the fuzio.co.za or the Proton mailbox, in order. Remembers the card for "open that setting"."""
    if app is not None:
        app.blocked_setting = SETTINGS["mailbox"][2]
    steps = MAILBOX_STEPS.get(kind) or ("Under “Other mailboxes”, open “Add a mailbox” and choose the kind.", "Type the address and the password yourself, then press “Add this mailbox”.")
    which = {"fuzio": "The fuzio.co.za mailbox", "proton": "The Proton mailbox"}.get(kind, "That mailbox")
    return (f"{which} isn’t added yet, and only you can add it. {OPEN_IT} It opens on “Email and calendar”. Then: "
            + " ".join(f"{at}. {step}" for at, step in enumerate(steps, 1)))
