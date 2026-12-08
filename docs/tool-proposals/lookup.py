"""PROPOSAL, not wired in. Target: Winston/winston/lookup.py (Windows only, uses pywin32)

"Pull up WCU on the big screen": opens a website or search in the browser he already uses.

Why his own browser: a sign-in belongs to one browser profile. A new window in the same profile is
the same sign-in, so there is nothing to log in to and no second session that could end his first.
Never use paths.browser_profile_dir(), a private window, another browser or a copied profile here.

settings = {
    "sites":   {"wcu": "https://…"},                # names he says. Addresses come from his own bookmarks
    "screens": {"big screen": "\\\\.\\DISPLAY2"},   # names he says
    "default_screen": "main",
    "profile": "Default",                           # folder at the end of "Profile Path" in chrome://version
    "search":  "https://www.google.com/search?q="
}
"""
from __future__ import annotations

import ctypes
import re
import subprocess
import time
from ctypes import wintypes
from pathlib import Path
from urllib.parse import quote_plus, urlsplit

import win32api
import win32con
import win32gui
import win32process

CHROMIUM = {"chrome.exe", "msedge.exe", "brave.exe"}
WINDOW_CLASSES = ("Chrome_WidgetWin_1", "MozillaWindowClass")
WAIT_S = 8


class LookupProblem(ValueError):
    """The message is written to be spoken."""


# ------------------------------------------------------------------ what to open
def address(what: str, settings: dict) -> dict:
    """A named site, a web address, or search words. Nothing but http(s) is ever opened."""
    said = " ".join(what.split())
    if not said:
        raise LookupProblem("What should I look up?")
    sites = {name.casefold(): url for name, url in settings.get("sites", {}).items()}
    if said.casefold() in sites:
        return {"url": _web(sites[said.casefold()]), "label": said, "kind": "site"}
    if re.match(r"^[a-z][a-z0-9+.-]*:\S+$", said, re.I):        # "cost: geyser" has a space, so it is a search
        return {"url": _web(said), "label": urlsplit(said).hostname, "kind": "address"}
    if re.fullmatch(r"(?:[a-z0-9-]+\.)+[a-z]{2,}(?:/\S*)?", said, re.I):
        return {"url": _web("https://" + said), "label": said.split("/")[0], "kind": "address"}
    return {"url": settings.get("search", "https://www.google.com/search?q=") + quote_plus(said),
            "label": f"a search for {said}", "kind": "search"}


def _web(url: str) -> str:
    parts = urlsplit(url)
    if parts.scheme not in ("http", "https") or not parts.hostname or parts.username or re.search(r"[\s\"<>]", url):
        raise LookupProblem("I can only open ordinary web pages.")
    return url


# ------------------------------------------------------------------ which screen
def screens() -> list[dict]:
    """Connected screens from left to right."""
    found = []
    for handle, _, _ in win32api.EnumDisplayMonitors():
        info = win32api.GetMonitorInfo(handle)
        found.append({"device": info["Device"], "work": info["Work"], "main": bool(info["Flags"] & 1)})
    return sorted(found, key=lambda s: (s["work"][0], s["work"][1]))


def choose_screen(wanted: str | None, settings: dict, connected: list[dict]) -> tuple[dict, str | None]:
    """The screen and, when it is not the one he asked for, a sentence saying so."""
    main = next((s for s in connected if s["main"]), connected[0])
    names = {k.casefold(): v for k, v in settings.get("screens", {}).items()}

    def named(name):
        name = re.sub(r"^(the|my) | (screen|monitor|display)$", "", name.casefold().strip())
        full = {re.sub(r" (screen|monitor|display)$", "", k): v for k, v in names.items()}
        if name in full:
            return next((s for s in connected if s["device"] == full[name]), None)
        if name in ("main", "default", "primary"):
            return main
        if name in ("left", "right") and len(connected) > 1:
            return connected[0 if name == "left" else -1]
        return None

    usual = named(settings.get("default_screen", "main")) or main
    if not wanted:
        return usual, None
    chosen = named(wanted)
    return (chosen, None) if chosen else (usual, f"I can't see the {wanted.removeprefix('the ')}, so I used your usual one.")


# ------------------------------------------------------------------ is now a good moment
def blocked() -> str | None:
    """A reason to hold back: the PC is locked, or something is full screen, such as a presentation."""
    desktop = ctypes.windll.user32.OpenInputDesktop(0, False, 0x0100)
    if not desktop:
        return "Your PC is locked. I'll open it when you're back."
    ctypes.windll.user32.CloseDesktop(desktop)
    state = ctypes.c_int()
    if ctypes.windll.shell32.SHQueryUserNotificationState(ctypes.byref(state)) == 0 and state.value in (2, 3, 4):
        return "You have something full screen. Shall I open it anyway?"
    return None


# ------------------------------------------------------------------ open it
def default_browser() -> str:
    """The program Windows uses for https links."""
    size = wintypes.DWORD(1024)
    path = ctypes.create_unicode_buffer(size.value)
    if ctypes.windll.shlwapi.AssocQueryStringW(0, 2, "https", "open", path, ctypes.byref(size)) or not Path(path.value).is_file():
        raise LookupProblem("I couldn't find your web browser.")
    return path.value


def command(browser: str, url: str, settings: dict) -> list[str]:
    """Arguments are passed as a list, never through a shell."""
    name = Path(browser).name.lower()
    if name in CHROMIUM:
        # Without the profile, the browser picks whichever profile was used last.
        return [browser, f"--profile-directory={settings.get('profile', 'Default')}", "--new-window", url]
    if name == "firefox.exe":
        return [browser, "-new-window", url]
    raise LookupProblem("I don't know how to open a new window in your browser yet.")


def _windows(program: str) -> set[int]:
    found = set()

    def each(hwnd, _):
        if win32gui.IsWindowVisible(hwnd) and win32gui.GetClassName(hwnd) in WINDOW_CLASSES:
            try:
                pid = win32process.GetWindowThreadProcessId(hwnd)[1]
                handle = win32api.OpenProcess(0x1000, False, pid)         # query only
                if Path(win32process.GetModuleFileNameEx(handle, 0)).name.lower() == Path(program).name.lower():
                    found.add(hwnd)
            except win32api.error:
                pass
        return True

    win32gui.EnumWindows(each, None)
    return found


def open_page(what: str, screen: str | None, settings: dict, anyway: bool = False) -> dict:
    """Open a new window, then move it. The browser ignores position options once it is running."""
    page = address(what, settings)
    hold = blocked()
    if hold and not (anyway and "full screen" in hold):
        return {"outcome": "waiting", "say": hold, "page": page}
    target, note = choose_screen(screen, settings, screens())
    browser = default_browser()
    run = command(browser, page["url"], settings)
    before, working_in = _windows(browser), win32gui.GetForegroundWindow()
    subprocess.Popen(run, close_fds=True)
    new, end = set(), time.monotonic() + WAIT_S
    while not new and time.monotonic() < end:
        time.sleep(0.1)
        new = _windows(browser) - before
    if not new:
        return {"outcome": "unsure", "say": f"I asked your browser for {page['label']}, but I can't see the new window.", "page": page}
    hwnd = new.pop()
    _place(hwnd, target["work"])
    return {"outcome": "opened", "say": " ".join(filter(None, [f"{page['label'][0].upper() + page['label'][1:]} is up.", note])),
            "page": page, "window": hwnd, "screen": target["device"], "came_from": working_in}


def _place(hwnd: int, work: tuple):
    left, top, right, bottom = work
    win32gui.ShowWindow(hwnd, win32con.SW_RESTORE)
    # Twice: screens with different scaling resize the window as it crosses over.
    for _ in range(2):
        win32gui.SetWindowPos(hwnd, win32con.HWND_TOP, left, top, right - left, bottom - top, win32con.SWP_NOACTIVATE)
    win32gui.ShowWindow(hwnd, win32con.SW_MAXIMIZE)


def close_page(opened: dict, title_when_opened: str) -> dict:
    """"Close that": only the window Winston opened, and only if he has not used it for something else."""
    hwnd = opened["window"]
    if not win32gui.IsWindow(hwnd):
        return {"outcome": "gone", "say": "That's already closed."}
    if win32gui.GetWindowText(hwnd) != title_when_opened:
        return {"outcome": "kept", "say": "You've used that window since, so I left it open."}
    win32gui.PostMessage(hwnd, win32con.WM_CLOSE, 0, 0)
    return {"outcome": "closed", "say": "Closed."}
