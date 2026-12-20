"""Typed state and single-writer controller for Winston's on-screen card.

Two families share the one card. Screen analysis (selecting, watching, analysing, answering) owns it
while it runs. Otherwise the small activity card shows what Winston is doing or saying, as subtitles,
and how to stop him.
"""
from __future__ import annotations

import queue
import threading
from contextlib import contextmanager
from dataclasses import dataclass, field, replace

SCREEN_PHASES = {"selecting", "watching", "analyzing", "speaking", "ready"}
ACTIVITY_PHASES = {"working", "waiting", "talking", "done", "stopped", "problem"}
STOPPABLE = {"working", "talking"}
MAX_LINES = 8   # subtitles kept on the activity card; the full record is in Winston's window


@dataclass(frozen=True)
class OverlayState:
    phase: str = "idle"
    dialogue: str = ""
    whole_path: str | None = None
    selection_path: str | None = None
    watch_seconds: float = 0.0
    selection_bounds: tuple | None = None  # physical pixels; the card keeps off this area
    hidden: bool = False  # the activity card steps aside while Winston takes a screenshot
    painted: threading.Event | None = field(default=None, compare=False)


class OverlayController:
    def __init__(self):
        self._state = OverlayState()
        self._events = queue.Queue()
        self._lock = threading.Lock()
        self._thread = None
        self._stop_handlers = []

    @property
    def state(self) -> OverlayState:
        with self._lock:
            return self._state

    def _publish(self, only_over=None, **changes):
        """Publish a change. With `only_over`, only when the current phase is one of those."""
        changes.setdefault("painted", None)  # a confirmation belongs to one update only
        changes.setdefault("hidden", False)
        with self._lock:
            if only_over is not None and self._state.phase not in only_over:
                return None
            self._state = replace(self._state, **changes)
            snapshot = self._state
        if self._thread is None or not self._thread.is_alive():
            from .screenui import start_overlay
            self._thread = start_overlay(self._events)
        self._events.put(snapshot)
        return snapshot

    def selecting(self):
        self._publish(
            phase="selecting", dialogue="", whole_path=None, selection_path=None,
            watch_seconds=0.0, selection_bounds=None,
        )
        return self.stop_selecting

    def stop_selecting(self, timeout: float = 2.0) -> bool:
        """Clear the overlay before a capture. True only once the renderer confirms it is gone.

        Clears any phase: an answer published during the drag would be captured just the same.
        """
        painted = threading.Event()
        self._publish(
            phase="idle", dialogue="", whole_path=None, selection_path=None,
            watch_seconds=0.0, selection_bounds=None, painted=painted,
        )
        return painted.wait(timeout)

    def watching(self, seconds: float):
        self._publish(
            phase="watching",
            dialogue="",
            whole_path=None,
            selection_path=None,
            watch_seconds=seconds,
            selection_bounds=None,
        )
        return self.stop_watching

    def stop_watching(self):
        if self.state.phase == "watching":
            self._publish(phase="idle", watch_seconds=0.0)

    def selection(self, bundle: dict, dialogue: str):
        whole = (bundle.get("whole_screen") or {}).get("path")
        selected = (bundle.get("selection") or {}).get("path")
        self._publish(
            phase="analyzing",
            dialogue=dialogue,
            whole_path=whole,
            selection_path=selected,
            watch_seconds=0.0,
            selection_bounds=tuple(bundle.get("physical_bounds") or ()) or None,
        )

    def observation(self, dialogue: str, whole_path: str | None = None,
                    selection_path: str | None = None, phase="analyzing"):
        self._publish(
            phase=phase,
            dialogue=dialogue,
            whole_path=whole_path,
            selection_path=selection_path,
            watch_seconds=0.0,
            selection_bounds=None,
        )

    def append(self, text: str, phase="speaking"):
        text = text.strip()
        if not text:
            return self.state
        current = self.state.dialogue
        dialogue = f"{current}\n\n{text}" if current else text
        return self._publish(phase=phase, dialogue=dialogue)

    def close(self):
        return self._publish(
            phase="idle", dialogue="", whole_path=None,
            selection_path=None, watch_seconds=0.0, selection_bounds=None,
        )

    # ---- the activity card: what Winston is doing or saying, and how to stop him

    activity_enabled = False   # only the running app turns it on, so tests and tools never draw it

    def activity(self, phase: str, text: str = "", *, fresh: bool = False):
        """Show a step, a result or a spoken line. Never covers screen analysis, which owns the card."""
        if not self.activity_enabled or phase not in ACTIVITY_PHASES:
            return None
        text = " ".join(str(text or "").split())
        current = self.state
        fresh = fresh or (phase == "talking" and current.phase != "talking")  # speech starts its own card
        lines = [] if fresh or current.phase not in ACTIVITY_PHASES else current.dialogue.split("\n\n")
        lines = [line for line in lines if line]
        if text and (not lines or lines[-1] != text):
            lines.append(text)
        # A new task may replace a finished screen answer (its record is in Winston's window), but
        # never a capture or analysis that is still going.
        over = ACTIVITY_PHASES | {"idle"} | ({"ready"} if fresh else set())
        return self._publish(
            only_over=over, phase=phase, dialogue="\n\n".join(lines[-MAX_LINES:]),
            whole_path=None, selection_path=None, watch_seconds=0.0, selection_bounds=None,
            hidden=current.hidden and current.phase in ACTIVITY_PHASES,  # a capture may be under way
        )

    @contextmanager
    def out_of_sight(self, timeout: float = 2.0):
        """Keep the activity card out of a screenshot: gone before the capture, back afterwards."""
        current = self.state
        if current.phase not in ACTIVITY_PHASES or current.hidden:
            yield
            return
        painted = threading.Event()
        if self._publish(only_over=ACTIVITY_PHASES, hidden=True, painted=painted):
            painted.wait(timeout)
        try:
            yield
        finally:
            self._publish(only_over=ACTIVITY_PHASES, hidden=False)

    def on_stop(self, handler):
        """`handler(how)` runs when he asks Winston to stop: how is "esc" or "tap"."""
        self._stop_handlers.append(handler)

    def request_stop(self, how: str) -> bool:
        if self.state.phase not in STOPPABLE:
            return False
        for handler in list(self._stop_handlers):
            try:
                handler(how)
            except Exception:  # one broken handler must not keep the others from stopping
                pass
        return True


_controller = OverlayController()


def enable_activity(enabled: bool = True):
    _controller.activity_enabled = enabled


def activity(phase: str, text: str = "", *, fresh: bool = False):
    return _controller.activity(phase, text, fresh=fresh)


def subtitle(text: str):
    """A line Winston is saying, shown as it is spoken."""
    return _controller.activity("talking", text)


def out_of_sight(timeout: float = 2.0):
    return _controller.out_of_sight(timeout)


def on_stop(handler):
    _controller.on_stop(handler)


def request_stop(how: str) -> bool:
    return _controller.request_stop(how)


def selecting():
    return _controller.selecting()


def watching(seconds: float):
    return _controller.watching(seconds)


def present_selection(bundle: dict):
    _controller.selection(
        bundle,
        "I’ve captured the full-screen context and the selected region. "
        "I’m comparing the focused area before I describe it.",
    )


def publish(dialogue: str, phase="speaking"):
    return _controller.append(dialogue, phase)


def observation(dialogue: str, bundle: dict | None = None, phase="analyzing"):
    whole = (bundle or {}).get("whole_screen") or {}
    selected = (bundle or {}).get("selection") or {}
    return _controller.observation(dialogue, whole.get("path"), selected.get("path"), phase)


def close():
    return _controller.close()


def state():
    return _controller.state
