"""One short line for everything a tap can do, for when the tap isn't felt.

They work without the desk unit, from four places: a line that opens over any program (Ctrl+Alt+W), Ask Winston, the
tray icon, and a few by voice while the microphone is on. "Quiet" also has its own keys (Ctrl+Alt+Q), because on a call
he can't speak and shouldn't have to type. Both keys can be changed in Settings.

A line that is not a command may still be a preference ("make your cards bigger"), a reminder or "show me where".
"""
from __future__ import annotations

import ctypes
import re
import threading
import time
import uuid
from ctypes import wintypes
from datetime import datetime, timedelta

from . import mailwords, preferences, quiet, screenoverlay, touch

# name -> what the command bar shows: the word to type, and what it does.
SHOWN = (
    ("quiet", "Quiet", "I stop talking and close the microphone"),
    ("talk", "Talk", "I may speak again"),
    ("stop", "Stop", "I stop what I'm doing"),
    ("today", "Today", "I open your day"),
    ("look", "Look", "You show me part of your screen"),
    ("draft", "Draft", "An email. I write it and don't send it"),
    ("send", "Send", "An email. I write it and send it"),
    ("listen", "Listen", "I open the microphone"),
    ("mic_off", "Mic off", "I close the microphone"),
    ("meeting", "Meeting", "I ask about recording it"),
)
_LENGTH = r"(?P<n>\d{1,3}|an?|one|two|three|half an) ?(?P<unit>min(?:ute)?s?|hours?|hrs?)"
PATTERNS = {name: re.compile(pattern) for name, pattern in {
    "quiet": rf"(?:(?:be|go|stay|keep) )?(?:quiet|silent|silence|hush|sh+|shush)(?: (?:now|please))?(?: for {_LENGTH}| until (?P<hour>\d{{1,2}})(?:[:h.](?P<minute>\d\d))? ?(?P<half>am|pm)?)?"
             r"|not now|(?:don'?t|do not|stop) (?:interrupt(?:ing)?(?: me)?|talk(?:ing)?|speak(?:ing)?)|(?:i'?m )?(?:on|in) (?:a|the) (?:call|phone|meeting)|zip it|shut up",
    "talk": r"(?:you (?:can|may) )?(?:talk|speak)(?: (?:again|now))*|unmute|un-?quiet|not quiet|(?:i'?m )?off the (?:phone|call)|(?:the )?call(?:'s| is)? (?:over|done|finished)|carry on",
    "mute": r"mute(?: yourself)?",
    "listen": r"listen|(?:mic|microphone) on|(?:turn|switch) (?:the |your )?(?:mic|microphone) on|(?:turn|switch) on (?:the |your )?(?:mic|microphone)|start listening|wake up",
    "mic_off": r"(?:stop|don'?t) listen(?:ing)?|(?:mic|microphone) off|(?:turn|switch) (?:the |your )?(?:mic|microphone) off|(?:turn|switch) off (?:the |your )?(?:mic|microphone)",
    "stop": r"stop(?: (?:it|that|now|everything))?|cancel(?: (?:it|that))?|enough",
    "today": r"(?:(?:open|show)(?: me)? )?(?:today|my day|(?:my |the )?briefing)|what'?s next",
    "look": r"look(?: at (?:this|that|my screen|the screen))?|(?:select|show you)(?: (?:my |the )?screen| part of my screen)?|screen|what'?s this|explain this",
    "meeting": r"(?:record )?(?:this |the |a )?meeting|record(?: this)?|take minutes",
    "setting": r"(?:yes,? )?(?:please )?(?:open|show)(?: me)? (?:that|the|this|my) settings?(?: for me)?|(?:open|show)(?: me)?(?: your| my)? settings",
    "one": r"(?:one|1|single) taps?|tap(?: once)?",
    "two": r"(?:two|2|double) taps?|double-tap|tap twice",
    "three": r"(?:three|3|triple) taps?|tap three times",
    "hold": r"(?:press and )?hold|long press",
}.items()}
STARTS = {"draft": "Draft an email to ", "send": "Send an email to "}      # picked in the list, he finishes the sentence
KINDS = {"listen": "touch_listen_wake", "mic_off": "touch_listen_off", "today": "open_today", "look": "select_screen", "meeting": "meeting_prompt"}
SHOW_ME = re.compile(r"(?:please )?(?:show me (?:where|how|which)|point (?:to|at|me)|where (?:do|can|must|should) i|which button|i can'?t (?:log|sign|find|see|get|work|open|send|print|save)|"
                     r"i'?m (?:stuck|struggling|lost)|i don'?t know (?:where|how|what)|help me (?:log|sign|find|with this))", re.I)
LOOK_UP = re.compile(r"(?:please )?(?:look up|google|look online for|search (?:the )?(?:web|internet|online)(?: for)?)\s+(.+)", re.I | re.S)
NUMBERS = {"a": 1, "an": 1, "one": 1, "two": 2, "three": 3, "half an": 0.5}


def parse(text: str) -> tuple[str, dict] | None:
    """The command a whole line says, or None. "Stop" is one; "stop the newsletter" isn't."""
    line = preferences._clean(text).casefold()
    for name, pattern in PATTERNS.items():
        if found := pattern.fullmatch(line):
            return name, {k: v for k, v in found.groupdict().items() if v}
    return None


def _until(app, said: dict, now: datetime) -> datetime:
    if "n" in said:
        length = NUMBERS.get(said["n"]) or float(said["n"]) if said["n"] in NUMBERS or said["n"].isdigit() else 1
        return now + timedelta(minutes=max(1, min(24 * 60, length * (60 if said["unit"].startswith("h") else 1))))
    if "hour" in said and int(said["hour"]) < 24 and int(said.get("minute", 0)) < 60:
        hour = int(said["hour"]) + (12 if said.get("half") == "pm" and int(said["hour"]) < 12 else 0)
        until = now.replace(hour=hour, minute=int(said.get("minute", 0)), second=0, microsecond=0)
        while until <= now:                                    # "until 3", said after lunch, is this afternoon
            until += timedelta(hours=12 if hour < 12 and "half" not in said else 24)
        return until
    return now + timedelta(minutes=int(preferences.get(app.cfg, "quiet_for")))


def _quiet(app, said: dict) -> str:
    cfg, desktop = app.cfg, app.desktop
    now = datetime.now()
    until = _until(app, said, now)
    cfg.set("quiet_until", until.timestamp())
    cfg.set("speak_until", 0)
    if screenoverlay.state().speaking:
        app.worker.stop_speaking("command")
    desktop.voice.set_quiet(True)
    desktop.voice.interrupt()
    if desktop.voice.active():
        _queue(app, "touch_listen_off", {"quietly": True})
    app.worker.event("Quiet until " + until.strftime("%H:%M"))
    preferences.follow(app)
    return "Quiet until " + until.strftime("%H:%M")


def _talk(app) -> str:
    cfg = app.cfg
    cfg.set("quiet_until", 0)
    if cfg.get("winston_muted", False):
        cfg.set("winston_muted", False)
    if quiet.reason(cfg) == "evening":                          # he asked, so tonight doesn't count
        cfg.set("speak_until", time.time() + 12 * 3600)
    still = quiet.reason(cfg)
    app.desktop.voice.set_quiet(bool(still))
    app.worker.event("Allowed to speak again")
    preferences.follow(app)
    return "I'll speak after your call" if still == "call" else "I can speak again"


def _stop(app) -> str:
    if screenoverlay.request_stop("command"):
        return "Stopping"
    app.desktop.voice.interrupt()
    return "Stopped"


def _queue(app, kind: str, payload: dict | None = None):
    app.worker.store.enqueue_desktop_request("command:" + uuid.uuid4().hex, kind, {"source": "command", **(payload or {})})


def run(app, name: str, said: dict | None = None) -> str:
    """Do one command now. What it returns is shown for a moment in the corner of his screen."""
    if name in touch.GESTURE_EVENTS:                            # "two taps" does whatever two taps do for him
        action = touch.normalize_shortcuts(app.cfg.get("touch_shortcuts"))[name]
        if action == "nothing":
            return "That tap does nothing"
        name = {"listen_toggle": "listen_toggle", "open_today": "today", "screen_select": "look", "meeting_prompt": "meeting", "quiet_toggle": "quiet_toggle",
                "stop": "stop", "command_bar": "bar"}[action]
    if name == "listen_toggle":
        name = "mic_off" if app.cfg.get("listening_available", False) else "listen"
    if name == "quiet_toggle":
        name = "talk" if quiet.reason(app.cfg) in ("asked", "muted") else "quiet"
    if name == "quiet":
        text = _quiet(app, said or {})
    elif name == "talk":
        text = _talk(app)
    elif name == "mute":
        preferences.change(app, "aloud", "off", "because you asked")
        text = "Muted"
    elif name == "stop":
        text = _stop(app)
    elif name == "bar":
        open_bar(app)
        return ""
    elif name == "setting":
        from . import settingshelp
        text = settingshelp.open_last(app)
    else:
        _queue(app, KINDS[name])
        return ""                                              # the microphone, Today and the screen show themselves
    screenoverlay.mic(text, always=True)
    return text


def email(app, text: str) -> dict | None:
    """"Draft an email ...", "send an email ..." and "send it". None when the line is about something else.

    He is signed in at his own PC and typed it himself, so "send" is his yes. Nothing more is asked.
    """
    worker = app.worker
    try:
        if mailwords.send_last(text):
            jobs = worker.store.list(60, source=app.cfg.get("mode"))
            last = next((j for j in jobs if j["status"] in ("completed", "partial") and (j.get("result") or {}).get("draft_file")), None)
            if last is None:
                return {"handled": True, "keep": True, "said": "I haven’t drafted anything yet. " + mailwords.EXAMPLE}
            if last["result"].get("sent"):
                return {"handled": True, "said": "That one has already gone. Please look in Outlook before sending it again."}
            worker.email_request(text=text, from_job=last["id"])
            return {"handled": True, "said": "Sending it. Say “stop” in the next few seconds if you change your mind."}
        found = None if mailwords.that_file(text) else mailwords.request(text)      # "email that file to Nate": the desk unit knows which file
        if found is None:
            return None
        if not found["to"] or not found["message"]:
            return {"handled": True, "keep": True, "said": mailwords.EXAMPLE}
        worker.email_request(text=text, **{k: found[k] for k in ("to", "subject", "message")})
    except RuntimeError as exc:
        return {"handled": True, "keep": True, "said": str(exc)}
    if found["then"] == "send":
        return {"handled": True, "said": "I’m writing it and sending it. Say “stop” if you change your mind."}
    return {"handled": True, "said": mailwords.held(text) if "send" in text.casefold() and mailwords.held(text) else "I’m drafting it. It won’t be sent unless you tell me “send it”."}


def say(app, text: str) -> dict:
    """One line from him, whatever it is: {"handled", "said", "choices", "undo"}."""
    found = parse(text)
    if found:
        return {"handled": True, "command": found[0], "said": run(app, *found)}
    if mail := email(app, text):
        return mail
    if wanted := LOOK_UP.fullmatch(text.strip()):
        app.show_lookup(wanted[1][:300])
        return {"handled": True, "command": "look-up", "said": ""}
    from . import day
    if day.START.match(text):
        result = day.action(app, "day-say", {"text": text})
        if result.get("handled"):
            return {"handled": True, "said": f"On your list: {result['task']['text']}."}
        return {"handled": True, "said": result.get("error", "I couldn't add that.")}
    result = preferences.say(app, text)
    if result.get("handled"):
        return result
    if SHOW_ME.match(text.strip()):
        result = app.action("show-me", {"question": text.strip()})
        return {"handled": True, "said": result.get("error", ""), "command": "show-me"}
    worker = getattr(app, "worker", None)
    if worker is not None and getattr(worker, "desk_type", None) and worker.desk_type(text):
        return {"handled": True, "command": "ask", "said": "I’m on it. My answer will come up on your screen."}
    return {"handled": False, "said": "I don't know that one in this box. Try quiet, stop, today or look, or “draft an email to ...”. For anything else, ask me aloud or on WhatsApp."}


def open_bar(app):
    from .commandbar import Bar
    screenoverlay.show_bar(Bar(app))


# ------------------------------------------------------------------ keys that work in every program
KEYS = {"ctrl+alt+q": (0x0003, 0x51), "ctrl+alt+w": (0x0003, 0x57), "f8": (0, 0x77), "pause": (0, 0x13)}
NO_REPEAT, WM_HOTKEY, WM_AGAIN = 0x4000, 0x0312, 0x8001
JOBS = {1: ("quiet_key", "quiet_toggle"), 2: ("command_key", "bar")}


class Keys:
    """Windows hands these keys to one program only, so if another has them already, Settings says so."""

    def __init__(self, app):
        self.app, self.taken, self._thread_id = app, [], 0
        self._ready = threading.Event()
        self.thread = threading.Thread(target=self._run, name="winston-keys", daemon=True)

    def start(self):
        self.thread.start()
        self._ready.wait(3)

    def stop(self):
        self._post(0x0012)                                     # WM_QUIT

    def changed(self):
        self._post(WM_AGAIN)

    def _post(self, message):
        if self._thread_id:
            ctypes.windll.user32.PostThreadMessageW(self._thread_id, message, 0, 0)

    def _register(self, user32):
        taken = []
        for number, (key, _) in JOBS.items():
            user32.UnregisterHotKey(None, number)
            chosen = preferences.get(self.app.cfg, key)
            if chosen in KEYS and not user32.RegisterHotKey(None, number, KEYS[chosen][0] | NO_REPEAT, KEYS[chosen][1]):
                taken.append(preferences.label(self.app, key))
        if taken and taken != self.taken:
            self.app.worker.event("Another program already uses these keys: " + ", ".join(taken), "warn")
        self.taken = taken

    def _run(self):
        user32 = ctypes.WinDLL("user32")
        user32.RegisterHotKey.argtypes = [wintypes.HWND, ctypes.c_int, wintypes.UINT, wintypes.UINT]
        user32.UnregisterHotKey.argtypes = [wintypes.HWND, ctypes.c_int]
        message = wintypes.MSG()
        user32.PeekMessageW(ctypes.byref(message), None, 0x8000, 0x8001, 0)      # makes this thread's queue
        self._thread_id = ctypes.windll.kernel32.GetCurrentThreadId()
        self._register(user32)
        self._ready.set()
        while user32.GetMessageW(ctypes.byref(message), None, 0, 0) > 0:
            if message.message == WM_AGAIN:
                self._register(user32)
            elif message.message == WM_HOTKEY and message.wParam in JOBS:
                try:
                    run(self.app, JOBS[message.wParam][1])
                except Exception as exc:
                    self.app.worker.event(f"The key didn't work: {type(exc).__name__}: {exc}", "warn")
        for number in JOBS:
            user32.UnregisterHotKey(None, number)
