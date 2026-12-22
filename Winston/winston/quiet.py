"""When Winston keeps quiet: he asked, he is on a call, it's evening, or speaking is switched off.

Quiet never loses anything. What Winston would say shows on a card, or waits in Today if he prefers that.

A call is another program recording from a microphone now. Windows' own list of recording sessions says so; only program
names are read, never sound. (Its privacy list, CapabilityAccessManager, looks easier, but on Nathan's laptop it stopped
being kept up to date in November 2026, so it can't be trusted.)
"""
from __future__ import annotations

import os
import sys
import threading
import time
from datetime import datetime

from . import preferences

MORNING = "07:00"
# These hold a microphone open without anyone being on a call.
NOT_A_CALL = {"svchost.exe", "audiodg.exe", "speechruntime.exe", "nvcontainer.exe", "nvidia broadcast.exe", "voiceaccess.exe"}
_seen, _looking = (0.0, False), threading.Lock()


def _own(name: str) -> bool:
    return name.casefold() in {os.path.basename(sys.executable).casefold(), "winston.exe", "deskvoice.exe"} | NOT_A_CALL


def _recording() -> list[str]:
    import psutil
    from comtypes import CLSCTX_ALL
    from pycaw.pycaw import AudioUtilities, IAudioSessionControl2, IAudioSessionManager2
    found = []
    microphones = AudioUtilities.GetDeviceEnumerator().EnumAudioEndpoints(1, 1)          # capture, and plugged in
    for i in range(microphones.GetCount()):
        manager = microphones.Item(i).Activate(IAudioSessionManager2._iid_, CLSCTX_ALL, None).QueryInterface(IAudioSessionManager2)
        sessions = manager.GetSessionEnumerator()
        for j in range(sessions.GetCount()):
            session = sessions.GetSession(j).QueryInterface(IAudioSessionControl2)
            pid = session.GetProcessId() if session.GetState() == 1 else 0               # 1 is recording now
            if pid and pid != os.getpid():
                try:
                    found.append(psutil.Process(pid).name())
                except psutil.Error:
                    pass
    return found


def microphone_users() -> list[str]:
    """Programs recording from a microphone now, Winston's own left out."""
    import pythoncom
    pythoncom.CoInitialize()
    try:
        return [name for name in _recording() if not _own(name)]
    except Exception:                                 # no sound service, or a device unplugged while looking
        return []
    finally:
        pythoncom.CoUninitialize()


def on_a_call() -> bool:
    global _seen
    if os.environ.get("WINSTON_IGNORE_CALLS"):       # tests must not depend on what else this PC is doing
        return False
    with _looking:
        if not _seen[0] or time.monotonic() - _seen[0] > 1:
            _seen = (time.monotonic(), bool(microphone_users()))
        return _seen[1]


def reason(cfg, now: float | None = None) -> str:
    """"muted", "asked", "evening" or "call", or "" when he may speak."""
    now = time.time() if now is None else now
    if cfg.get("winston_muted", False):
        return "muted"
    if float(cfg.get("quiet_until", 0) or 0) > now:
        return "asked"
    evening = preferences.get(cfg, "evenings")
    clock = datetime.fromtimestamp(now).strftime("%H:%M")
    if evening != "off" and (clock >= evening or clock < MORNING) and float(cfg.get("speak_until", 0) or 0) <= now:
        return "evening"
    if preferences.get(cfg, "calls") == "on" and on_a_call():
        return "call"
    return ""


def hold_back(cfg) -> bool:
    """True when nothing should show on his screen either, apart from what needs his answer."""
    return preferences.get(cfg, "quiet_shows") == "nothing" and reason(cfg) not in ("", "muted")


class Watch:
    """Stops him mid-sentence when a call starts, and tells the desk unit when quiet begins or ends."""

    def __init__(self, app):
        self.app, self.last = app, ""
        self._stop, self._wake = threading.Event(), threading.Event()
        self.thread = threading.Thread(target=self._run, name="winston-quiet", daemon=True)

    def start(self):
        self.thread.start()

    def stop(self):
        self._stop.set()
        self._wake.set()

    def changed(self):
        self._wake.set()

    def look(self):
        now = reason(self.app.cfg)
        if bool(now) == bool(self.last):
            self.last = now
            return
        self.last = now
        if now:
            from . import screenoverlay
            if screenoverlay.state().phase == "talking":
                self.app.worker.stop_speaking(now)
        desktop = getattr(self.app, "desktop", None)
        if desktop is not None:
            desktop.voice.set_quiet(bool(now))
        self.app.worker.share_preferences()

    def _run(self):
        while not self._stop.is_set():
            try:
                self.look()
            except Exception as exc:                      # keep watching whatever happens
                self.app.worker.event(f"Could not check whether to be quiet: {type(exc).__name__}: {exc}", "warn")
            self._wake.wait(1)
            self._wake.clear()
