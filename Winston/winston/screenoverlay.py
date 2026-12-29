"""What Winston shows over other programs: typed state, changed from one place.

One card at a time. Looking at the screen (selecting, watching, analysing, answering) owns it while that runs.
Otherwise it shows what Winston is doing or saying, and how to stop him. Two small things have windows of
their own, so they never replace the card: the microphone tag, and anything waiting for his answer.
"""
from __future__ import annotations

import queue
import threading
import time
from contextlib import contextmanager
from dataclasses import dataclass, field, replace

from .hud import Ask, MicTag

SCREEN_PHASES = {"selecting", "watching", "analyzing", "speaking", "ready", "not_captured", "pointing"}
FINISHED_SCREEN = {"ready", "not_captured", "pointing"}
ACTIVITY_PHASES = {"working", "waiting", "talking", "notice", "done", "stopped", "problem"}
ENDINGS = {"done", "stopped", "problem", "waiting"}
STOPPABLE = {"working", "talking", "watching"}
SPEECH_LIMIT = 25.0     # the longest a spoken line can go without news of its end: this, and SPEECH_WORD for each word
SPEECH_WORD = 0.6
MAX_LINES = 8   # lines kept on the card; the full record is in Winston's window


@dataclass(frozen=True)
class OverlayState:
    phase: str = "idle"
    dialogue: str = ""
    whole_path: str | None = None
    selection_path: str | None = None
    watch_seconds: float = 0.0
    selection_bounds: tuple | None = None  # physical pixels; the card keeps off this area
    hidden: bool = False  # the card steps aside while Winston takes a screenshot
    painted: threading.Event | None = field(default=None, compare=False)
    source: str = ""      # under an answer about the screen: who worked it out, and whether anything was sent
    # Pointing at one thing: where it is, on which monitor, and the window it belongs to. All in real pixels.
    target: tuple | None = None
    screen: tuple | None = None
    window: int = 0
    # What Winston is doing or saying.
    look: str = ""        # "task" or "notice"
    title: str = ""
    aside: str = ""       # a notification that arrived while he was working
    steps: int = 0
    expected: int = 0
    started: float = 0.0
    ended: float = 0.0
    said_until: float = 0.0   # he is speaking, and will have finished by then even if nobody says so

    @property
    def speaking(self) -> bool:
        return time.time() < self.said_until


BLANK = dict(dialogue="", whole_path=None, selection_path=None, watch_seconds=0.0, selection_bounds=None, source="",
             target=None, screen=None, window=0)


class OverlayController:
    def __init__(self):
        self._state = OverlayState()
        self._events = queue.Queue()
        self._lock = threading.Lock()
        self._thread = None
        self._stop_handlers = []
        self._open_handler = None
        self._mic_until = 0.0
        self._watch_stopped = threading.Event()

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

    # ---- looking at the screen

    def selecting(self):
        self._publish(phase="selecting", **BLANK)
        return self.stop_selecting

    def stop_selecting(self, timeout: float = 2.0) -> bool:
        """Clear the overlay before a capture. True only once the renderer confirms it is gone.

        Clears any phase: an answer published during the drag would be captured just the same.
        """
        painted = threading.Event()
        self._publish(phase="idle", painted=painted, **BLANK)
        return painted.wait(timeout)

    def watching(self, seconds: float):
        """Say that he is watching, for how long, and how to stop it. `watch_stopped` is set when he does."""
        self._watch_stopped.clear()
        self._publish(phase="watching", started=time.time(), ended=0.0, **{**BLANK, "watch_seconds": seconds})
        return self.stop_watching

    def stop_watching(self):
        self._publish(only_over={"watching"}, phase="idle", watch_seconds=0.0)

    @property
    def watch_stopped(self) -> threading.Event:
        return self._watch_stopped

    def selection(self, bundle: dict, dialogue: str):
        self._publish(phase="analyzing", **{
            **BLANK, "dialogue": dialogue,
            "whole_path": (bundle.get("whole_screen") or {}).get("path"),
            "selection_path": (bundle.get("selection") or {}).get("path"),
            "selection_bounds": tuple(bundle.get("physical_bounds") or ()) or None})

    def observation(self, dialogue: str, whole_path: str | None = None,
                    selection_path: str | None = None, phase="analyzing"):
        self._publish(phase=phase, **{**BLANK, "dialogue": dialogue, "whole_path": whole_path,
                                      "selection_path": selection_path})

    def answer(self, text: str, source: str = "", about: str | None = None):
        """The answer to what he showed. Dropped when he has closed the card or shown something else since."""
        return self._apply(lambda current: None if current.phase != "analyzing" or current.selection_path != about
                           else dict(phase="ready", dialogue=text.strip(), source=source))

    def point(self, text: str, target: tuple, screen: tuple, window: int = 0):
        """Dim the screen and put a box around `target`, until he clicks, presses Esc or the window changes."""
        return self._publish(phase="pointing", started=time.time(), ended=0.0, **{
            **BLANK, "dialogue": text.strip(), "target": tuple(target), "screen": tuple(screen), "window": window})

    def stop_pointing(self, started: float):
        """`started` says which one, so a click on the last box can't take away the next."""
        return self._apply(lambda current: {"phase": "idle", **BLANK} if current.phase == "pointing" and current.started == started else None)

    def append(self, text: str, phase="speaking", source=""):
        text = text.strip()
        if not text:
            return self.state
        return self._apply(lambda current: dict(
            phase=phase, source=source,
            dialogue=f"{current.dialogue}\n\n{text}" if current.dialogue and current.phase in SCREEN_PHASES else text))

    def close(self):
        return self._publish(phase="idle", **BLANK)

    # ---- what Winston is doing or saying, and how to stop him

    activity_enabled = False   # only the running app turns it on, so tests and tools never draw it

    def activity(self, phase: str, text: str = "", *, fresh: bool = False, task: dict | None = None,
                 note: bool = False):
        """Show a step, a result or a spoken line. Never covers looking at the screen, which owns the card.

        `fresh` starts a new card. `task` sets its title and how many steps to expect. A `note` is shown
        without counting as a step.
        """
        if not self.activity_enabled or phase not in ACTIVITY_PHASES:
            return None
        text = " ".join(str(text or "").split())
        info = task or {}

        def build(current):
            if current.phase == "pointing" and phase in ("talking", "notice"):
                return None
            now = time.time()
            starts = (fresh or (phase in ("talking", "notice") and current.phase != phase)  # speech gets its own card
                      or (phase == "working" and current.phase in ACTIVITY_PHASES and current.look == "notice"))  # and so does work
            # Something new may replace a finished answer about the screen (its record is in Winston's window),
            # but a stray step may not, and nothing covers a capture or analysis that is still going.
            if current.phase not in ACTIVITY_PHASES | {"idle"} | (FINISHED_SCREEN if starts else set()):
                return None
            if starts or current.phase not in ACTIVITY_PHASES:
                look = "notice" if phase in ("talking", "notice") else "task"
                # Work that starts while he is still speaking takes the card, and keeps his words on it.
                saying = current.dialogue.split("\n\n")[-1] if look == "task" and current.speaking and current.phase == "talking" else ""
                meta = {"look": look, "title": text if look == "task" else "", "aside": saying, "steps": 0,
                        "expected": int(info.get("expected") or 0), "started": now, "ended": 0.0}
                lines, new = [], True
            else:
                meta = {"look": current.look or "task", "title": current.title, "aside": current.aside,
                        "steps": current.steps, "expected": current.expected,
                        "started": current.started, "ended": current.ended}
                lines, new = [line for line in current.dialogue.split("\n\n") if line], False
            if info.get("title"):
                meta["title"] = str(info["title"])
            if text and (not lines or lines[-1] != text):
                lines.append(text)
                if meta["look"] == "task" and phase == "working" and not new and not note:
                    meta["steps"] += 1
            if phase in ENDINGS:
                meta["ended"], meta["aside"] = meta["ended"] or now, meta["aside"] if current.speaking else ""
            else:
                meta["ended"] = 0.0
            if phase == "talking":
                meta["said_until"] = now + SPEECH_LIMIT + SPEECH_WORD * len(text.split())
            return dict(phase=phase, **{**BLANK, "dialogue": "\n\n".join(lines[-MAX_LINES:])},
                        hidden=current.hidden and current.phase in ACTIVITY_PHASES,  # a capture may be under way
                        **meta)

        return self._apply(build)

    def speech(self, text: str, *, first: bool = False, over: str = ""):
        """What Winston is saying out loud. `over` is "done" or "stopped" when he has finished or been cut off.

        While a job runs, its card stays, with his words on it. His words never end a job's card.
        """
        if not self.activity_enabled:
            return None
        text = " ".join(str(text or "").split())
        until = 0.0 if over else time.time() + SPEECH_LIMIT + SPEECH_WORD * len(text.split())
        if joined := self._apply(lambda current: dict(aside=text or current.aside, said_until=until, hidden=current.hidden)
                                 if current.phase == "working" else None):
            return joined
        if over:
            self._apply(lambda current: dict(said_until=0.0, hidden=current.hidden)
                        if current.said_until and current.phase != "pointing" else None)
            return self.activity(over, text) if self.state.phase == "talking" or (text and self.state.phase == "idle") else None
        return self.activity("talking", text, fresh=first)

    def notice(self, title: str, text: str):
        """One of Winston's notifications. None when it could not be shown, so the caller uses a Windows one.

        While a task runs, it joins the card instead of replacing it.
        """
        if not self.activity_enabled:
            return None
        said = " ".join(f"{title}: {text}".split() if title else text.split())
        if joined := self._apply(lambda current: dict(aside=said, hidden=current.hidden)
                                 if current.phase == "working" else None):
            return joined
        return self.activity("notice", text, task={"title": title})

    # ---- what waits for him, and the microphone

    def ask(self, key: str, title: str, label: str = "I need your OK", seconds: float = 600.0) -> bool:
        """Show something that needs his answer until `answered` is called or the time is up."""
        if not self.activity_enabled:
            return False
        self._send(Ask(key, " ".join(title.split()), label, time.time() + seconds))
        return True

    def answered(self, key: str):
        if self.activity_enabled:
            self._send(Ask(key))

    def mic(self, text: str, always: bool = False) -> bool:
        """Flash "Mic on" or "Mic off" in the corner. It has its own small window, so it never replaces
        the card or a task. False when nothing can be shown. `always` is for the answer to something he asked for;
        without it, his choice about the tag decides."""
        if not self.activity_enabled:
            return False
        from . import hud
        if not (always or hud.LOOK.mic):
            return True                    # he doesn't want it, so nothing should take its place either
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
        """Keep the card and the mic tag out of a screenshot. The card comes back afterwards."""
        self._clear_mic(timeout)
        current = self.state
        if current.phase == "pointing":        # an old box would be in the way of the next look
            self.stop_selecting(timeout)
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
        phase = self.state.phase
        if phase not in STOPPABLE or (phase == "talking" and not self.state.speaking):
            return False
        if phase == "watching":
            self._watch_stopped.set()
        for handler in list(self._stop_handlers):
            try:
                handler(how)
            except Exception:  # one broken handler must not keep the others from stopping
                pass
        return True

    def on_open(self, handler):
        """`handler()` runs when he clicks something that waits for him."""
        self._open_handler = handler

    def request_open(self):
        if self._open_handler:
            threading.Thread(target=self._open_handler, name="winston-open", daemon=True).start()


_controller = OverlayController()


def enable_activity(enabled: bool = True):
    _controller.activity_enabled = enabled


def activity(phase: str, text: str = "", *, fresh: bool = False, task: dict | None = None, note: bool = False):
    return _controller.activity(phase, text, fresh=fresh, task=task, note=note)


def speech(text: str, *, first: bool = False, over: str = ""):
    """Show what Winston is saying out loud, or that he has finished ("done") or been cut off ("stopped")."""
    return _controller.speech(text, first=first, over=over)


def notice(title: str, text: str):
    """Show one of Winston's notifications on the card. None when it could not be shown."""
    return _controller.notice(title, text)


def ask(key: str, title: str, label: str = "I need your OK", seconds: float = 600.0) -> bool:
    return _controller.ask(key, title, label, seconds)


def answered(key: str):
    _controller.answered(key)


def mic(text: str, always: bool = False) -> bool:
    """Flash the microphone tag. False when it could not be shown."""
    return _controller.mic(text, always)


def show_bar(bar):
    """Open the line he types to Winston on (commandbar.py). He asked for it, so it always opens."""
    _controller._send(bar)


def out_of_sight(timeout: float = 2.0):
    return _controller.out_of_sight(timeout)


def on_stop(handler):
    _controller.on_stop(handler)


def request_stop(how: str) -> bool:
    return _controller.request_stop(how)


def on_open(handler):
    _controller.on_open(handler)


def request_open():
    _controller.request_open()


def selecting():
    return _controller.selecting()


def watching(seconds: float):
    return _controller.watching(seconds)


def watch_stopped() -> threading.Event:
    return _controller.watch_stopped


def present_selection(bundle: dict):
    _controller.selection(bundle, "One moment. I'm looking at the part you chose.")


def answer(text: str, source: str = "", about: str | None = None):
    return _controller.answer(text, source, about)


def publish(dialogue: str, phase="speaking", source=""):
    return _controller.append(dialogue, phase, source)


def observation(dialogue: str, bundle: dict | None = None, phase="analyzing"):
    whole = (bundle or {}).get("whole_screen") or {}
    selected = (bundle or {}).get("selection") or {}
    return _controller.observation(dialogue, whole.get("path"), selected.get("path"), phase)


def point(text: str, target: tuple, screen: tuple, window: int = 0):
    return _controller.point(text, target, screen, window)


def stop_pointing(started: float):
    return _controller.stop_pointing(started)


def close():
    return _controller.close()


def state():
    return _controller.state
