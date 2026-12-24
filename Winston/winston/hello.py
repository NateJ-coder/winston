"""His fingerprint on this PC, through Windows Hello. Windows shows the question and only tells us yes or no.

Winston never sees the fingerprint. Windows also accepts his Windows PIN, for a cut finger or a dirty sensor. One yes covers
the next 20 minutes at this PC, so a run of small jobs doesn't mean a run of touches. When Windows Hello isn't set up, the
button is his yes, as before.
"""
from __future__ import annotations

import ctypes
import logging
import threading
import time
import uuid
from ctypes import POINTER, byref, c_int, c_uint32, c_void_p, wintypes

log = logging.getLogger("winston")

COVERS = 20 * 60
WAIT = 90
CLASS = "Windows.Security.Credentials.UI.UserConsentVerifier"
STATICS = "af4f3f91-564c-4ddc-b8b5-973447627c65"            # IUserConsentVerifierStatics
FOR_WINDOW = "39e050c3-4e74-441a-8dc0-b81104df949c"         # IUserConsentVerifierInterop
RESULT_LATER = "fd596ffd-2318-558f-9dbe-d21df43764a5"       # IAsyncOperation<UserConsentVerificationResult>
ASYNC_INFO = "00000036-0000-0000-c000-000000000046"
SAID = {0: "yes", 1: "unavailable", 2: "unavailable", 3: "unavailable", 4: "busy", 5: "no", 6: "no"}


class _Guid(ctypes.Structure):
    _fields_ = [("bytes", ctypes.c_ubyte * 16)]

    def __init__(self, text):
        super().__init__((ctypes.c_ubyte * 16)(*uuid.UUID(text).bytes_le))


def _call(thing, slot, types, *args):
    table = ctypes.cast(thing, POINTER(POINTER(c_void_p))).contents
    code = ctypes.WINFUNCTYPE(ctypes.c_long, c_void_p, *types)(table[slot])(thing, *args)
    if code < 0:
        raise OSError(f"Windows Hello answered {code & 0xFFFFFFFF:#x}")


def _release(thing):
    if thing:
        table = ctypes.cast(thing, POINTER(POINTER(c_void_p))).contents
        ctypes.WINFUNCTYPE(c_uint32, c_void_p)(table[2])(thing)


class _Text:
    """A string the way Windows Runtime wants it."""

    def __init__(self, text):
        self.api, self.handle = ctypes.WinDLL("combase"), c_void_p()
        self.api.WindowsCreateString(ctypes.c_wchar_p(text), c_uint32(len(text.encode("utf-16-le")) // 2), byref(self.handle))

    def __enter__(self):
        return self.handle

    def __exit__(self, *_):
        self.api.WindowsDeleteString(self.handle)


def _factory(interface):
    api, found = ctypes.WinDLL("combase"), c_void_p()
    with _Text(CLASS) as name:
        code = api.RoGetActivationFactory(name, byref(_Guid(interface)), byref(found))
    if code < 0:
        raise OSError(f"Windows Hello isn't here ({code & 0xFFFFFFFF:#x})")
    return found


def _answer(later, seconds, stop=None) -> int:
    """Wait for Windows, and take the question away again if he doesn't answer it."""
    info = c_void_p()
    _call(later, 0, (c_void_p, c_void_p), byref(_Guid(ASYNC_INFO)), byref(info))
    try:
        state, end = c_int(), time.monotonic() + seconds
        while True:
            _call(info, 7, (c_void_p,), byref(state))
            if state.value:                                   # 0 is still waiting, 1 is done
                break
            if time.monotonic() > end or (stop and stop.is_set()):
                _call(info, 9, ())
                return 6
            time.sleep(0.05)
        if state.value != 1:
            return 6
        out = c_int()
        _call(later, 8, (c_void_p,), byref(out))
        return out.value
    finally:
        _release(info)


def _in_windows_runtime(work):
    """Run it on its own thread, so nothing else in Winston has to care how that thread was set up."""
    box = {}

    def run():
        api = ctypes.WinDLL("combase")
        api.RoInitialize(1)
        try:
            box["value"] = work()
        except Exception as exc:
            box["error"] = exc
        finally:
            api.RoUninitialize()
    thread = threading.Thread(target=run, name="winston-hello", daemon=True)
    thread.start()
    thread.join()
    if "error" in box:
        raise box["error"]
    return box["value"]


def available() -> bool:
    def look():
        statics, later = _factory(STATICS), c_void_p()
        try:
            _call(statics, 6, (c_void_p,), byref(later))
            return _answer(later, 10) == 0
        finally:
            _release(later)
            _release(statics)
    try:
        return _in_windows_runtime(look)
    except OSError as exc:
        log.info("Windows Hello isn't available: %s", exc)
        return False


def prompt(message: str, window: int = 0, stop=None) -> str:
    """Ask once. "yes", "no", "busy" or "unavailable"."""
    def ask():
        verifier, later = _factory(FOR_WINDOW), c_void_p()
        try:
            with _Text(message) as words:
                _call(verifier, 6, (wintypes.HWND, c_void_p, c_void_p, c_void_p), window or ctypes.windll.user32.GetForegroundWindow(),
                      words, byref(_Guid(RESULT_LATER)), byref(later))
            return SAID.get(_answer(later, WAIT, stop), "no")
        finally:
            _release(later)
            _release(verifier)
    try:
        return _in_windows_runtime(ask)
    except OSError as exc:
        log.warning("Windows Hello couldn't ask: %s", exc)
        return "unavailable"


class Hello:
    """Whether it is him at this PC. Kept only in memory, so it's gone when Winston restarts."""

    def __init__(self, ask=prompt, ready=available, clock=time.monotonic):
        self.ask, self.ready, self.clock = ask, ready, clock
        self.at, self._lock = None, threading.Lock()

    def forget(self):
        self.at = None

    def confirm(self, message: str, always: bool = False) -> str:
        """Nothing when it's him, or what to tell him when it isn't settled."""
        with self._lock:
            if not always and self.at is not None and self.clock() - self.at < COVERS:
                self.at = self.clock()
                return ""
            self.at = None
            if not self.ready():
                return ""                       # nothing to check with on this PC: his button is the yes
            said = self.ask(message)
            if said == "yes":
                self.at = self.clock()
                return ""
            return {"busy": "The fingerprint reader is busy. Please try again in a moment.",
                    "unavailable": "Windows couldn't check your fingerprint just now, so I haven't started. Please try again."}.get(
                        said, "I didn't get your fingerprint, so I haven't started. Press the button again when you're ready.")
