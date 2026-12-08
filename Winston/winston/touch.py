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
}
ACTION_NAMES = {
    "listen_toggle": "Toggle quiet or listening availability",
    "open_today": "Open the relevant desk view",
    "screen_select": "Select one part of my screen",
    "meeting_prompt": "Ask before recording a meeting",
}


def normalize_shortcuts(value) -> dict[str, str]:
    """Return Nathan's authoritative gesture mapping; legacy saved choices are migration-only."""
    return dict(DEFAULT_SHORTCUTS)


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
