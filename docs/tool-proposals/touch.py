"""Historical touch model; runtime recognition is implemented in pi/winston_touch.py.

Four gestures from one touch sensor, and the direct typed action each one starts. The Windows worker resolves
the saved Welcome mapping once and stores that decision before acknowledging delivery.

`settings` is what toolbox.js makes: {"tools": [...], "taps": {"one": {"action": "talk", "tool": "voice"}, ...}}.
A tap only says which tool. It never carries a command, a file or a yes.
"""
from __future__ import annotations

from winston_core import toollibrary

EVENTS = {"one": "touch_pressed", "two": "touch_double_pressed", "three": "touch_triple_pressed", "hold": "touch_held"}
BETWEEN, HOLD = 0.5, 0.8            # seconds. Keep the same as desk/Welcome UI/taps.js


class Gestures:
    """Feed it each press and release, and call `due` about 20 times a second. Each returns a gesture or None.

    `used` is the gestures that do something. With only "one" in use, a tap answers at once instead of waiting
    to see whether another follows. During practice pass all four.
    """

    def __init__(self, used=tuple(EVENTS)):
        self.most = 3 if "three" in used else 2 if "two" in used else 1
        self.count, self.pressed_at, self.released_at, self.held = 0, None, None, False

    def press(self, now: float):
        if self.pressed_at is not None:
            return None                         # a repeated edge, not a second finger
        before = self.due(now)                  # the last taps may have finished just before this one
        self.count, self.pressed_at, self.held = self.count + 1, now, False
        return before

    def release(self, now: float):
        if self.pressed_at is None:
            return None
        before = self.due(now)                  # a hold that nobody had asked about yet
        self.pressed_at, self.released_at = None, now
        if self.held:
            return before
        return self._finish() if self.count >= self.most else None

    def due(self, now: float):
        if self.pressed_at is not None:
            if self.count == 1 and not self.held and now - self.pressed_at >= HOLD:
                self.held, self.count = True, 0
                return "hold"
        elif self.count and now - self.released_at >= BETWEEN:
            return self._finish()
        return None

    def _finish(self):
        count, self.count = min(self.count, 3), 0
        return ("one", "two", "three")[count - 1]


def choose(gesture: str, settings: dict, practice: bool = False, speaking: bool = False) -> dict:
    """What a gesture should do. The caller starts the tool through the conversation, so its usual rules apply."""
    if practice:
        return {"do": "practice", "event": EVENTS[gesture]}         # only tell the desk page
    if speaking:
        return {"do": "stop speaking"}                              # any touch while he is talking
    name = settings["taps"].get(gesture, {}).get("tool")
    if not name:
        return {"do": "nothing"}
    try:
        tool = toollibrary.get(name)
    except toollibrary.ToolError:
        tool = None
    if tool is None or name not in settings["tools"] or tool.approval == "user":
        return {"do": "say", "say": "That tap isn't set up properly. You can choose something else for it."}
    if tool.status not in ("live", "offline"):
        return {"do": "say", "say": "I can't do that one yet."}
    return {"do": "start", "tool": name, "ask_first": tool.approval == "ask",
            "still_needs": [key for key, value in tool.inputs.items() if value.required]}
