"""Typed state and single-writer controller for Winston's on-screen card.

Two families share the overlay. Screen analysis (selecting, watching, analysing, answering) owns it
while it runs. Otherwise the activity card shows what Winston is doing or saying, and how to stop him:
the task runner for jobs, and the notice card for what he says (his notifications too, while muted).
"""
from __future__ import annotations

import queue
import threading
import time
from contextlib import contextmanager
from dataclasses import dataclass, field, replace

from .hud import MicTag

SCREEN_PHASES = {"selecting", "watching", "analyzing", "speaking", "ready"}
ACTIVITY_PHASES = {"working", "waiting", "talking", "notice", "done", "stopped", "problem"}
STOPPABLE = {"working", "talking"}
MAX_LINES = 8   # subtitles kept on the activity card; the full record is in Winston's window
LOG_LINES = 12  # step log entries kept for the task runner
ENDINGS = {"done": ("OK", "=="), "stopped": ("XX", "XX"), "problem": ("!!", "!!"), "waiting": ("OK", "??")}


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
    # The activity card: which look, and for the task runner what it is running and how far it has got.
    look: str = ""        # "task" or "notice"
    title: str = ""
    call: str = ""
    job: str = ""
    log: tuple = ()       # (seconds since start, mark, text)
    steps: int = 0
    expected: int = 0
    started: float = 0.0
    ended: float = 0.0


def _settle(log: list, mark: str):
    """Give the step that was running (marked >>) its outcome."""
    for index in range(len(log) - 1, -1, -1):
        if log[index][1] == ">>":
            log[index] = (log[index][0], mark, log[index][2])
            return


class OverlayController:
    def __init__(self):
        self._state = OverlayState()
        self._events = queue.Queue()
        self._lock = threading.Lock()
        self._thread = None
        self._stop_handlers = []
        self._mic_until = 0.0

    @property
    def state(self) -> OverlayState:
        with self._lock:
            return self._state

    def _publish(self, only_over=None, **changes):
        """Publish a change. With `only_over`, only when the current phase is one of those."""
        return self._apply(
            lambda current: None if only_over is not None and current.phase not in only_over else changes)

    def _apply(self, build):
        """Publish what `build(current state)` returns, read and written under one lock. None skips it."""
        with self._lock:
            changes = build(self._state)
            if changes is None:
                return None
            changes = dict(changes)
            changes.setdefault("painted", None)  # a confirmation belongs to one update only
            changes.setdefault("hidden", False)
            self._state = replace(self._state, **changes)
            snapshot = self._state
        self._send(snapshot)
        return snapshot

    def _send(self, item):
        with self._lock:
            if self._thread is None or not self._thread.is_alive():
                from .screenui import start_overlay
                self._thread = start_overlay(self._events)
        self._events.put(item)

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

    def activity(self, phase: str, text: str = "", *, fresh: bool = False, task: dict | None = None,
                 note: str | None = None):
        """Show a step, a result or a spoken line. Never covers screen analysis, which owns the card.

        `fresh` starts a new card; `task` then describes it (title, call, job, expected steps). A
        working line is a step unless `note` gives it another mark for the step log.
        """
        if not self.activity_enabled or phase not in ACTIVITY_PHASES:
            return None
        text = " ".join(str(text or "").split())

        def build(current):
            now = time.time()
            starts = fresh or (phase in ("talking", "notice") and current.phase != phase)  # speech gets its own card
            # Something new may replace a finished screen answer (its record is in Winston's window), but
            # a stray step may not, and nothing covers a capture or analysis that is still going.
            if current.phase not in ACTIVITY_PHASES | {"idle"} | ({"ready"} if starts else set()):
                return None
            new = starts or current.phase not in ACTIVITY_PHASES
            if new:
                info = task or {}
                look = "notice" if phase in ("talking", "notice") else "task"
                meta = {"look": look, "title": str(info.get("title") or (text if look == "task" else "")),
                        "call": str(info.get("call") or ""), "job": str(info.get("job") or ""), "log": [],
                        "steps": 0, "expected": int(info.get("expected") or 0), "started": now, "ended": 0.0}
                lines = []
            else:
                meta = {"look": current.look or "task", "title": current.title, "call": current.call,
                        "job": current.job, "log": list(current.log), "steps": current.steps,
                        "expected": current.expected, "started": current.started, "ended": current.ended}
                lines = [line for line in current.dialogue.split("\n\n") if line]
            if text and note != "**" and (not lines or lines[-1] != text):
                lines.append(text)
            log, seconds = meta["log"], round(now - meta["started"], 1)
            if phase in ("working", "talking", "notice"):
                meta["ended"] = 0.0
            if meta["look"] == "task" and phase == "working" and text and not new:
                if note:
                    log.append((seconds, note, text))
                elif not (log and log[-1][1:] == (">>", text)):
                    _settle(log, "OK")
                    log.append((seconds, ">>", text))
                    meta["steps"] += 1
            elif phase in ENDINGS:
                if meta["look"] == "task":
                    settle, mark = ENDINGS[phase]
                    _settle(log, settle)
                    if text:
                        log.append((seconds, mark, text))
                meta["ended"] = meta["ended"] or now
            meta["log"] = tuple(log[-LOG_LINES:])
            return dict(phase=phase, dialogue="\n\n".join(lines[-MAX_LINES:]), whole_path=None,
                        selection_path=None, watch_seconds=0.0, selection_bounds=None,
                        hidden=current.hidden and current.phase in ACTIVITY_PHASES,  # a capture may be under way
                        **meta)

        return self._apply(build)

    def notice(self, title: str, text: str):
        """One of Winston's notifications, shown because he is muted. None when it could not be shown.

        While a task runs, the notice joins the task runner's log instead of replacing it.
        """
        if not self.activity_enabled:
            return None
        if self.state.phase == "working":
            return self.activity("working", f"{title}: {text}" if title else text, note="**")
        return self.activity("notice", text, task={"title": title})

    def mic(self, text: str) -> bool:
        """Flash "Mic on" or "Mic off" in the corner. It has its own small window, so it never replaces
        the card or a task. False when nothing can be shown."""
        if not self.activity_enabled:
            return False
        from .screenui import MIC_SECONDS
        self._mic_until = time.time() + MIC_SECONDS + 1
        self._send(MicTag(text))
        return True

    def _clear_mic(self, timeout: float):
        if time.time() < self._mic_until:
            self._mic_until = 0.0
            painted = threading.Event()
            self._send(MicTag("", painted))
            painted.wait(timeout)

    @contextmanager
    def out_of_sight(self, timeout: float = 2.0):
        """Keep the activity card and the mic tag out of a screenshot. The card comes back afterwards."""
        self._clear_mic(timeout)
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


def activity(phase: str, text: str = "", *, fresh: bool = False, task: dict | None = None,
             note: str | None = None):
    return _controller.activity(phase, text, fresh=fresh, task=task, note=note)


def notice(title: str, text: str):
    """Show one of Winston's notifications on the card (he is muted). None when it could not be shown."""
    return _controller.notice(title, text)


def mic(text: str) -> bool:
    """Flash the microphone tag. False when it could not be shown."""
    return _controller.mic(text)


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
