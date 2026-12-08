"""Typed state and single-writer controller for screen-analysis overlays."""
from __future__ import annotations

import queue
import threading
from dataclasses import dataclass, field, replace


@dataclass(frozen=True)
class OverlayState:
    phase: str = "idle"
    dialogue: str = ""
    whole_path: str | None = None
    selection_path: str | None = None
    watch_seconds: float = 0.0
    selection_bounds: tuple | None = None  # physical pixels; the card keeps off this area
    painted: threading.Event | None = field(default=None, compare=False)


class OverlayController:
    def __init__(self):
        self._state = OverlayState()
        self._events = queue.Queue()
        self._lock = threading.Lock()
        self._thread = None

    @property
    def state(self) -> OverlayState:
        with self._lock:
            return self._state

    def _publish(self, **changes):
        changes.setdefault("painted", None)  # a confirmation belongs to one update only
        with self._lock:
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


_controller = OverlayController()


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
