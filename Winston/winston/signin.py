"""Signing in to Winston, so everyday things don't need a yes each time.

He signs in on this PC with Windows Hello (his fingerprint, face or Windows PIN). For the next five hours, the few tools in
COVERED go ahead without a question, as long as the desk camera sees him at that moment. Everything else asks as before.

    who asked        only a request the desk unit marks as his own (his recognised voice, a line typed at this PC, his WhatsApp).
                     Work that grew out of something Winston read or found asks.
    what             COVERED, a list of what may; never a list of what may not. A new tool asks until somebody adds it here.
    sensitive        a bank paper, a password, an ID or the like still asks, going by file names, window titles and his own words.
    is he there      one fresh look by the desk camera for this one request. Anything but a clear match, and the question comes up.

This PC decides. It then answers the desk unit exactly as his button does, so every later check (the exact action, the time it is
good for, the worker's own look at the record) stays as it was. The desk unit can't start, lengthen or claim a sign-in.

A photo can fool the camera, so his face never signs him in and never makes the five hours longer. The sign-in lives in memory
only, and ends when Windows is locked, signed out, asleep or restarted, when Winston closes, or when he says so.
"""
from __future__ import annotations

import ctypes
import logging
import re
import threading
import time

log = logging.getLogger("winston")

LASTS = 5 * 60 * 60
COVERED = frozenset({"screen_observe", "screen_watch", "screen_describe_latest", "screen_point", "screen_open_file", "file_ocr",
                     "file_edit_copy", "troubleshoot"})
SEES_SCREEN = {"screen_observe", "screen_watch", "screen_describe_latest", "screen_point", "troubleshoot"}
FILES = {"screen_open_file", "file_ocr", "file_edit_copy"}
IN_TIME = 40                      # a look answered later than this has used up the question's own minute, so he is asked
GOES_AHEAD = ("Looking at your screen, or showing you where to click", "Opening a file, or reading a scan",
              "Making a changed copy of a file", "Checking a problem on this PC")
STILL_ASKS = ("Sending an email", "Doing something on a website", "Signing a document", "Anything that looks like bank papers, passwords or IDs",
              "Updates, and new things my own tools want to use")
DID = {"screen_observe": "a look at the screen", "screen_watch": "watching the screen", "screen_describe_latest": "a look at the chosen part",
       "screen_point": "showing where to click", "screen_open_file": "opening a file", "file_ocr": "reading a scan",
       "file_edit_copy": "a changed copy of a file", "troubleshoot": "checking a problem"}

# What still asks. Going by names only: a scan called "Scan001.pdf" can hold anything, and nobody can tell before it is opened.
SENSITIVE = re.compile(
    r"\b(?:bank(?:s|ing)?|fnb|absa|nedbank|capitec|investec|tymebank|paypal|(?:credit|debit|bank) cards?|card (?:number|pin)s?|cvv|cvc|"
    r"pass ?(?:word|code|phrase|key)s?|pins?|pin (?:code|number)s?|otps?|one time (?:pin|password|code)s?|log ?ins?|credentials?|secrets?|private keys?|api keys?|"
    r"(?:recovery|security|verification) (?:key|code)s?|1password|bitwarden|lastpass|keepass(?:xc)?|dashlane|authenticator|"
    r"id (?:book|card|copy|document|number)s?|identity|passports?|driver'?s? licen[cs]es?|fica|"
    r"payslips?|salar(?:y|ies)|payroll|wages?|irp ?5|sars|tax(?:es)?|medical|(?:last )?will and testament|signatures?)\b", re.I)


def plain_words(text) -> str:
    """"FNB_BankStatement-2026.pdf" as words, so a name is read the way he reads it."""
    text = re.sub(r"(?<=[a-z])(?=[A-Z])|(?<=[A-Z])(?=[A-Z][a-z])", " ", str(text or "").split("#sha256=")[0])
    return " ".join(re.sub(r"[_\-.\\/:,;()\[\]+&]+", " ", text).split())


def _texts(value):
    if isinstance(value, dict):
        for item in value.values():
            yield from _texts(item)
    elif isinstance(value, (list, tuple)):
        for item in value:
            yield from _texts(item)
    elif isinstance(value, str):
        yield value


def sensitive(tool: str, inputs: dict, titles=()) -> bool:
    if tool in FILES and not re.search(r"\.[A-Za-z0-9]{2,5}$", str(inputs.get("ref") or "").split("#sha256=")[0]):
        return True                                   # a reference that doesn't say which file it is
    said = [*_texts(inputs), *(titles if tool in SEES_SCREEN else ())]
    return any(SENSITIVE.search(plain_words(text)) for text in said)


# ------------------------------------------------------------------ noticing that he has gone
def watch(gone, stop: threading.Event, ready: threading.Event):
    """Calls `gone(why)` when Windows locks, switches user, signs out or sleeps. Sets `ready` once Windows has agreed to tell us."""
    import win32con
    import win32gui
    locks = {1: "", 2: "locked", 3: "locked", 4: "locked", 5: "", 6: "signed out", 7: "locked", 8: ""}       # WTS_*: connects, disconnects, log off, lock

    def session(_window, _message, what, _which):
        if locks.get(what):
            gone(locks[what])
        return 0

    def power(_window, _message, what, _data):
        if what in (0x4, 0x7, 0x12):                    # going to sleep, or back from it
            gone("asleep")
        return 1

    def ending(_window, _message, really, _data):
        if really:
            gone("signed out")
        return 1
    api, window, name = ctypes.WinDLL("wtsapi32"), 0, f"WinstonSignIn{threading.get_ident()}"
    kind = win32gui.WNDCLASS()
    kind.lpszClassName, kind.hInstance = name, win32gui.GetModuleHandle(None)
    kind.lpfnWndProc = {0x02B1: session, win32con.WM_POWERBROADCAST: power, win32con.WM_ENDSESSION: ending}
    try:
        win32gui.RegisterClass(kind)
        window = win32gui.CreateWindowEx(win32con.WS_EX_TOOLWINDOW, name, name, win32con.WS_POPUP, 0, 0, 0, 0, 0, 0, kind.hInstance, None)
        if not api.WTSRegisterSessionNotification(ctypes.c_void_p(window), 0):
            return
        ready.set()
        last = time.monotonic()
        while not stop.wait(0.25):
            win32gui.PumpWaitingMessages()
            now = time.monotonic()
            if now - last > 20:                         # this thread itself stood still: the PC slept without saying so
                gone("asleep")
            last = now
        api.WTSUnRegisterSessionNotification(ctypes.c_void_p(window))
    finally:
        if window:
            win32gui.DestroyWindow(window)
        try:
            win32gui.UnregisterClass(name, kind.hInstance)
        except win32gui.error:
            pass


class _Session:
    def __init__(self):
        self.until, self.ends, self.over, self.why = 0.0, 0.0, threading.Event(), ""


class SignIn:
    def __init__(self, app, clock=time.monotonic, wall=time.time, watch=watch, titles=None, look=None):
        self.app, self.clock, self.wall, self._watch = app, clock, wall, watch
        self._titles, self._look = titles, look
        self._now, self._lock, self._asking = None, threading.RLock(), threading.Lock()
        self.said_no = set()                             # what he turned down himself while the camera was still looking

    # ---- in and out
    def begin(self) -> str:
        """Ask Windows whether it is him. Nothing when he is signed in, or what to tell him."""
        if self.app.cfg.get("mode") == "demo":
            return "This is practice, so there is nothing to sign in to."
        if not self._asking.acquire(blocking=False):
            return "Windows is already asking. Please answer there."
        try:
            hello = self.app.hello
            if not hello.ready():
                return "Signing in needs Windows Hello, and it isn't set up on this PC. Until then I ask each time, as before."
            new, ready = _Session(), threading.Event()
            threading.Thread(target=self._guard, args=(new, ready), name="winston-signin", daemon=True).start()
            if not ready.wait(5):                        # without word of a lock the five hours could outlast him
                new.over.set()
                return "Windows won't tell me when this PC is locked, so I can't keep you signed in. I ask each time, as before."
            said = hello.ask("Sign in to Winston for five hours")
            if said != "yes" or new.over.is_set():
                new.over.set()
                return {"busy": "The fingerprint reader is busy. Please try again in a moment.",
                        "unavailable": "Windows couldn't check that it's you just now. Please try again."}.get(
                            said, "Windows didn't confirm that it's you, so you're not signed in.")
            with self._lock:
                old, self._now = self._now, new
                new.until, new.ends = self.clock() + LASTS, self.wall() + LASTS
            if old is not None:
                old.over.set()
            self.app.worker.event("He signed in to Winston for five hours")
            return ""
        finally:
            self._asking.release()

    def _guard(self, session, ready):
        def gone(why):
            session.why = session.why or why
            session.over.set()
        try:
            self._watch(gone, session.over, ready)
        except Exception as error:                      # noqa: BLE001 - no guard, no sign-in
            log.warning("The sign-in watch stopped: %s", type(error).__name__)
        finally:
            session.over.set()
            self.active()                                # notes the end at once, also when nobody asks

    def end(self, why="he signed out"):
        with self._lock:
            session, self._now = self._now, None
        if session is not None:
            session.over.set()
            self.app.worker.event(f"His sign-in ended: {why}")

    def _session(self):
        with self._lock:
            session = self._now
            if session is None:
                return None
            over = session.over.is_set()
            if not over and self.clock() < session.until:
                return session
        self.end((session.why or "the watch stopped") if over else "five hours are up")
        return None

    def active(self) -> bool:
        return self._session() is not None

    def view(self) -> dict:
        session = self._session()
        left = max(0, int(session.until - self.clock())) if session else 0
        return {"on": session is not None, "until": time.strftime("%H:%M", time.localtime(session.ends)) if session else "", "minutes": (left + 59) // 60,
                "camera": self.camera(), "hours": LASTS // 3600, "goes_ahead": list(GOES_AHEAD), "still_asks": list(STILL_ASKS)}

    def camera(self) -> str:
        """Why seeing him can't work just now, in a word for the page. Nothing when it can be tried."""
        return self.app.worker.face_ready()

    # ---- one request
    def must_ask(self, item) -> str:
        """Why this one needs his yes. Nothing when his sign-in may answer it, once the camera has seen him."""
        if not self.active():
            return "not signed in"
        tool = item.get("tool")
        if tool not in COVERED:
            return "not covered"
        if item.get("origin") != "craige":
            return "not his own request"
        inputs = (item.get("action") or {}).get("inputs") or {}
        try:
            titles = (self._titles or _titles)() if tool in SEES_SCREEN else ()
        except Exception:                                # noqa: BLE001 - what is open can't be told
            return "the windows can't be read"
        if sensitive(tool, inputs, titles):
            return "sensitive"
        try:
            locked = (self._look or _look)()[1]
        except Exception:                                # noqa: BLE001
            locked = True
        return "locked" if locked else self.camera()

    def take(self, item) -> bool:
        """True when it is being looked at here; the question then comes up only if it isn't clearly him. False: ask him now."""
        session = self._session()
        if session is None or self.must_ask(item):
            return False
        threading.Thread(target=self._go, args=(item, session), name="winston-signed-in", daemon=True).start()
        return True

    def _go(self, item, session):
        worker, began, seen = self.app.worker, self.clock(), ""
        try:
            seen = worker.face_check()
        except Exception as error:                       # noqa: BLE001 - any trouble with the camera means: ask him
            seen = type(error).__name__
        spent = self.clock() - began
        # Looked at again: he may have locked the PC, signed out, or opened his bank while the camera was busy.
        if seen == "match" and spent < IN_TIME and self._session() is session and item["id"] not in self.said_no and not self.must_ask(item):
            worker.passed[item["id"]] = f"No need to ask: you're signed in until {self.view()['until']}."
            reply = self.app.release(item["id"], if_refused="pending")
            if reply.get("ok"):
                worker.event(f"Went ahead on his sign-in: {DID.get(item['tool'], item['tool'])}")
                return
            worker.passed.pop(item["id"], None)
            if reply.get("state") != "pending":          # he answered it himself meanwhile, or the line dropped: the usual follow-up has it
                return
        worker.ask_ok(item, spent)


def _titles():
    from . import winutil
    return winutil.window_titles()


def _look():
    from . import reaching
    return reaching.look()
