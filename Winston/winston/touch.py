"""Touch gesture names and durable Windows-side shortcut resolution."""
from __future__ import annotations

GESTURE_EVENTS = {
    "one": "touch_pressed",
    "two": "touch_double_pressed",
    "three": "touch_triple_pressed",
    "hold": "touch_held",
}
EVENT_GESTURES = {event: gesture for gesture, event in GESTURE_EVENTS.items()}
DEFAULT_SHORTCUTS = {
    "one": "listen_toggle",
    "two": "open_today",
    "three": "screen_select",
    "hold": "meeting_prompt",
}
ACTION_KINDS = {
    "listen_toggle": "touch_listen_toggle",
    "open_today": "open_today",
    "screen_select": "select_screen",
    "meeting_prompt": "meeting_prompt",
    "quiet_toggle": "touch_quiet",
    "stop": "touch_stop",
    "command_bar": "touch_bar",
    "nothing": "touch_noop",
}
# What each tap can be set to: the words on the list, and what else he may call it (regex).
CHOICES = {
    "listen_toggle": ("Listen, or stop listening", r"listen(?:ing)?|(?:the )?(?:mic|microphone)|hear me"),
    "quiet_toggle": ("Be quiet, or talk again", r"(?:be |go |keep )?quiet|hush|mute|silence|shut (?:you )?up|stop talking"),
    "open_today": ("Open Today", r"(?:open )?(?:today|my day|(?:the |my )?briefing|(?:the |my )?(?:desk|window|list|tasks))"),
    "screen_select": ("Look at part of your screen", r"(?:show (?:you )?|look at |select |see )?(?:part of )?(?:my |the )?screen|look|crosshair"),
    "command_bar": ("Open a line for you to type on", r"(?:open )?(?:a |the )?(?:line|command bar|typing)|type to you"),
    "stop": ("Stop what I'm doing", r"stop(?: what you'?re doing| everything)?|cancel"),
    "meeting_prompt": ("Ask about recording a meeting", r"(?:ask about )?(?:record(?:ing)? )?(?:a |the |my )?meetings?|record(?:ing)?"),
    "nothing": ("Nothing", r"nothing|do nothing|off|none"),
}
ACTION_NAMES = {
    "listen_toggle": "Toggle quiet or listening availability",
    "open_today": "Open the relevant desk view",
    "screen_select": "Select one part of my screen",
    "meeting_prompt": "Ask before recording a meeting",
    "quiet_toggle": "Be quiet, or speak again",
    "stop": "Stop the current task or speech",
    "command_bar": "Open the command line",
    "nothing": "Nothing",
}


def normalize_shortcuts(value) -> dict[str, str]:
    """His own choice for each tap, with Nathan's defaults for the rest and for anything this version doesn't know.

    Whatever a tap is set to, touching Winston while he speaks always stops him, and one tap during a task stops it.
    """
    chosen = value if isinstance(value, dict) else {}
    return {gesture: chosen[gesture] if isinstance(chosen.get(gesture), str) and chosen[gesture] in ACTION_KINDS else default
            for gesture, default in DEFAULT_SHORTCUTS.items()}


def resolve(event: dict, shortcuts) -> dict:
    """Resolve one recognised Pi event to its immutable desktop request decision."""
    kind = event.get("kind")
    gesture = EVENT_GESTURES.get(kind)
    if not gesture:
        raise ValueError(f"Unsupported touch event: {kind!r}")
    action = normalize_shortcuts(shortcuts).get(gesture, "none")
    desktop_kind = ACTION_KINDS.get(action, "touch_unavailable")
    return {
        "gesture": gesture,
        "action": action,
        "kind": desktop_kind,
        "name": ACTION_NAMES.get(action, action),
        "source_event": str(event.get("id", "")),
        "occurred_at": event.get("at"),
        "source_payload": event.get("payload") or {},
    }
