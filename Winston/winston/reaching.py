"""How Winston reaches him when Winston is the one who starts: aloud, on a card, by WhatsApp, or later.

    at his desk     the PC is unlocked and was used in the last few minutes, or he tapped Winston or spoke in his own voice just now
    busy            at the PC, but on a call, presenting, or it is a time to be quiet
    away            the PC is locked, or nobody has touched it for a while

When those signs say "away" and there is something to tell him, the desk camera may take one look, if he switched the camera on
and taught Winston his face. Seeing him means he is there, for two minutes. Not seeing him means nothing at all: the room can be
dark or he can be turned away, so the other signs decide as before. It is only ever about where he is. It never signs him in,
makes a sign-in longer or answers a question. What waits while he is away is told once, together, when he is back. Anything private is never said aloud when
someone else's voice was just heard, and WhatsApp gets one of a few fixed sentences that are kept on the desk unit, so nothing
from an email or a document can go out that way.
"""
from __future__ import annotations

import ctypes
import json
import os
import threading
import time
import uuid

from . import paths, preferences, quiet, release

RECENT, OTHERS, MOST_HELD = 5 * 60, 3 * 60, 12
SEEN, LOOK_AGAIN = 2 * 60, 3 * 60            # how long seeing him counts; the least time between two looks


def look() -> tuple:
    """(seconds since the mouse or keyboard was used, whether the PC is locked)"""
    import win32api
    idle = ((win32api.GetTickCount() - win32api.GetLastInputInfo()) & 0xFFFFFFFF) / 1000
    desktop = ctypes.windll.user32.OpenInputDesktop(0, False, 0x0100)              # refused while Windows shows its lock screen
    if not desktop:
        return idle, True
    ctypes.windll.user32.CloseDesktop(desktop)
    return idle, False


class Reach:
    def __init__(self, app, clock=time.time, look=look, presenting=None):
        self.app, self.clock, self._look = app, clock, look
        self._presenting = presenting
        self.sign = 0.0                                  # when he last tapped, or was recognised by his voice
        self.face, self._last_look = 0.0, float("-inf")  # when the camera last saw him, and when it last looked
        self.lock = threading.RLock()
        self.file = paths.data_dir() / "held.json"
        self.last = ""

    # ---- where he is
    def seen(self):
        self.sign = self.clock()

    def idle(self) -> float:
        try:
            return self._look()[0]
        except Exception:                                # Windows didn't say: nobody is assumed to be there
            return float("inf")

    @staticmethod
    def on_a_call() -> bool:
        return quiet.on_a_call()

    def _voices(self) -> dict:
        """When the desk unit last heard him, and last heard somebody else. Never what was said."""
        try:
            who = (self.app.worker.desk_tell("status") or {}).get("who")
        except Exception:
            who = None
        return who if isinstance(who, dict) else {}

    def state(self, voices=None) -> str:
        """"desk", "busy" or "away"."""
        now = self.clock()
        try:
            idle, locked = self._look()
        except Exception:
            idle, locked = float("inf"), True
        voices = self._voices() if voices is None else voices
        near = max(self.sign, float(voices.get("him") or 0))
        if (locked or idle > RECENT) and not 0 <= now - near <= RECENT and not 0 <= now - self.face <= SEEN:
            return "away"
        if quiet.reason(self.app.cfg) or self._show():
            return "busy"
        return "desk"

    def _see(self) -> bool:
        """One look by the desk camera, because there is something to tell him and nothing else says he is there."""
        now, look = self.clock(), getattr(self.app.worker, "face_check", None)
        if look is None or 0 <= now - self._last_look < LOOK_AGAIN or self.app.worker.face_ready():
            return False
        self._last_look = now
        try:
            seen = look() == "match"
        except Exception:                                # the camera is a help, never a reason not to tell him
            seen = False
        if seen:
            self.face = self.clock()
        return seen

    def _show(self) -> bool:
        if self._presenting is not None:
            return self._presenting()
        from . import winutil
        return winutil.presenting()

    # ---- telling him
    def tell(self, what, text, *, card=None, speak=True, private=False, matters=False, minor=False) -> str:
        """Tell him one thing, and return how: "spoken", "card", "whatsapp", "held" or "dropped".

        `card` shows it in its own way (something with buttons). `speak=False` when the desk unit has its own words for it.
        `matters` is for what can't wait until he is back. `minor` is only worth saying while he is there."""
        voices = self._voices()
        state, cfg = self.state(voices), self.app.cfg
        if state == "away" and not minor and self._see():
            state = self.state(voices)
        if state == "away":
            if minor:
                return "dropped"
            wanted = preferences.get(cfg, "when_away")
            sent = (wanted == "whatsapp" or wanted == "matters" and matters) and self._whatsapp(what)
            self._hold(what, text)                       # also after WhatsApp: whether that arrived is only known there
            return "whatsapp" if sent else "held"
        wanted = preferences.get(cfg, "when_desk") if state == "desk" else preferences.get(cfg, "when_busy")
        if wanted == "hold":
            if not minor:
                self._hold(what, text)
            return "dropped" if minor else "held"
        other = self.clock() - float(voices.get("other") or 0) <= OTHERS
        aloud = state == "desk" and wanted == "speak" and not (private and other)
        self._card(text, card)
        if aloud and speak:
            aloud = bool(self.app.worker.desk_tell("tell", walk=uuid.uuid4().hex, lines=[text[:300]]))
        return "spoken" if aloud else "card"

    def _card(self, text, card):
        if card is not None:
            card()
            return
        from . import screenoverlay
        if not quiet.hold_back(self.app.cfg):
            screenoverlay.notice("", text)

    def _whatsapp(self, what) -> bool:
        transport = self.app.worker.transport
        if transport is None or getattr(transport, "simulated", False):
            return False
        try:
            return bool(transport.request({"op": "reach_him", "id": uuid.uuid4().hex, "what": what if what in ("update", "limit") else "waiting"}, timeout=10).get("ok"))
        except Exception:
            return False

    # ---- what waits
    def held(self) -> list:
        try:
            found = json.loads(self.file.read_text(encoding="utf-8"))
            return [r for r in found if isinstance(r, dict) and isinstance(r.get("text"), str)] if isinstance(found, list) else []
        except (OSError, ValueError):
            return []

    def _keep(self, rows):
        fresh = self.file.with_suffix(".new")
        fresh.write_text(json.dumps(rows, ensure_ascii=False), encoding="utf-8")
        release.swap(fresh, self.file)

    def _hold(self, what, text):
        with self.lock:
            rows = self.held()
            if any(r.get("what") == what and r["text"] == text[:300] for r in rows):
                return
            self._keep([*rows, {"what": what, "text": text[:300], "at": self.clock()}][-MOST_HELD:])

    def turn(self):
        """Once he is back, one summary of what waited."""
        with self.lock:
            rows = self.held()
            if not rows:
                return ""
            state = self.state()
            wanted = preferences.get(self.app.cfg, {"desk": "when_desk", "busy": "when_busy"}.get(state, "when_away"))
            if state == "away" or wanted == "hold":
                return ""
            self._keep([])
        # An update asks for itself, with its own card, so it isn't also in the list.
        texts = [r["text"] for r in rows if r["what"] != "update"]
        if not texts:
            return ""
        said = texts[0] if len(texts) == 1 else f"{len(texts)} things while you were away. " + " ".join(texts)
        return self.tell("summary", said[:600])


def start(app):
    def run():
        while not app.quit_requested.wait(15):
            try:
                app.reach.turn()
            except Exception as error:                     # noqa: BLE001 - a summary that can't be told waits for the next turn
                app.worker.event(f"Could not see whether he is back: {type(error).__name__}", "warn")
    threading.Thread(target=run, name="winston-reach", daemon=True).start()
