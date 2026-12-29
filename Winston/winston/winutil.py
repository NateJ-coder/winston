"""Small Windows helpers (ctypes, registry). Per-user only; nothing needs admin."""
from __future__ import annotations

import ctypes
import hashlib
import os
import subprocess
import threading
import winreg
from ctypes import wintypes
from pathlib import Path

from . import paths

user32 = ctypes.WinDLL("user32", use_last_error=True)
kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)

WINDOW_TITLE = "Winston"
RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
RUN_VALUE = "Winston"

_mutex = None


def acquire_single_instance() -> bool:
    """True if we are the only worker for this signed-in user session."""
    global _mutex
    name = "Local\\WinstonCompanionWorker"
    if os.environ.get("WINSTON_HOME"):  # isolated test copy
        profile = os.path.normcase(str(paths.data_dir().resolve()))
        name += "-" + hashlib.sha256(profile.encode()).hexdigest()[:20]
    _mutex = kernel32.CreateMutexW(None, False, name)
    return ctypes.get_last_error() != 183  # ERROR_ALREADY_EXISTS


def message_box(text, title="Winston", yes_no=False) -> bool:
    MB_YESNO, MB_ICONQUESTION, MB_ICONINFO, MB_TOPMOST, MB_SETFOREGROUND = 0x4, 0x20, 0x40, 0x40000, 0x10000
    flags = (MB_YESNO | MB_ICONQUESTION if yes_no else MB_ICONINFO) | MB_TOPMOST | MB_SETFOREGROUND
    return user32.MessageBoxW(None, text, title, flags) == 6  # IDYES


# ------------------------------------------------------------ start at sign-in
def set_start_at_sign_in(enabled: bool):
    with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY, 0, winreg.KEY_SET_VALUE) as k:
        if enabled:
            command = subprocess.list2cmdline(paths.launcher_command() + ["--watchdog", "--background"])
            winreg.SetValueEx(k, RUN_VALUE, 0, winreg.REG_SZ, command)
        else:
            try:
                winreg.DeleteValue(k, RUN_VALUE)
            except FileNotFoundError:
                pass


def get_start_at_sign_in():
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY) as k:
            return winreg.QueryValueEx(k, RUN_VALUE)[0]
    except FileNotFoundError:
        query = subprocess.run(
            ["schtasks.exe", "/Query", "/TN", "WinstonCompanion", "/FO", "LIST", "/V"],
            capture_output=True, text=True, creationflags=0x08000000,
        )
        if query.returncode != 0:
            return None
        for line in query.stdout.splitlines():
            if line.strip().lower().startswith("task to run:"):
                return line.split(":", 1)[1].strip()
        return query.stdout.strip() or "WinstonCompanion scheduled task"


def task_command_expected():
    return subprocess.list2cmdline(paths.launcher_command() + ["--watchdog", "--background"])


def start_at_sign_in_healthy():
    configured = get_start_at_sign_in()
    launcher = paths.launcher_command()
    if not configured:
        return False
    exact = configured.casefold() == task_command_expected().casefold() and Path(launcher[0]).exists()
    scheduled = (
        "--watchdog" in configured.casefold()
        and "--background" in configured.casefold()
        and "winston" in configured.casefold()
    )
    return bool(exact or scheduled)


# ---------------------------------------------------------------- the window
def chromium_path():
    for hive in (winreg.HKEY_CURRENT_USER, winreg.HKEY_LOCAL_MACHINE):
        try:
            with winreg.OpenKey(hive, r"Software\Microsoft\Windows\CurrentVersion\App Paths\msedge.exe") as k:
                p = winreg.QueryValueEx(k, None)[0]
                if Path(p).exists():
                    return p
        except FileNotFoundError:
            pass
    for hive in (winreg.HKEY_CURRENT_USER, winreg.HKEY_LOCAL_MACHINE):
        try:
            with winreg.OpenKey(hive, r"Software\Microsoft\Windows\CurrentVersion\App Paths\chrome.exe") as k:
                p = winreg.QueryValueEx(k, None)[0]
                if Path(p).exists():
                    return p
        except FileNotFoundError:
            pass
    return None


def presenting() -> bool:
    """True while something fills the screen or he is giving a presentation. Nothing should pop up then."""
    state = ctypes.c_int()
    try:
        ctypes.windll.shell32.SHQueryUserNotificationState(ctypes.byref(state))
    except (AttributeError, OSError):
        return False
    return state.value in (2, 3, 4)      # full screen, a full-screen game, presentation settings


def find_windows(title=WINDOW_TITLE):
    found = []
    EnumProc = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)

    def cb(hwnd, _):
        if not user32.IsWindowVisible(hwnd):
            return True
        buf = ctypes.create_unicode_buffer(256)
        user32.GetWindowTextW(hwnd, buf, 256)
        cls = ctypes.create_unicode_buffer(256)
        user32.GetClassNameW(hwnd, cls, 256)
        if buf.value == title and cls.value.startswith("Chrome_WidgetWin"):
            found.append(hwnd)
        return True

    user32.EnumWindows(EnumProc(cb), 0)
    return found


def window_titles() -> list:
    """The titles of the windows that are open and not minimised. Read just before a look at the screen, never kept."""
    found = []
    EnumProc = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)

    def cb(hwnd, _):
        if user32.IsWindowVisible(hwnd) and not user32.IsIconic(hwnd):
            buf = ctypes.create_unicode_buffer(400)
            if user32.GetWindowTextW(hwnd, buf, 400):
                found.append(buf.value)
        return True

    if not user32.EnumWindows(EnumProc(cb), 0):
        raise OSError("the windows can't be listed")
    return found


def focus_window(hwnd):
    SW_RESTORE = 9
    if user32.IsIconic(hwnd):
        user32.ShowWindow(hwnd, SW_RESTORE)
    # Allow foreground change: briefly attach to the foreground thread's input.
    fg = user32.GetForegroundWindow()
    cur = kernel32.GetCurrentThreadId()
    fg_thread = user32.GetWindowThreadProcessId(fg, None)
    user32.AttachThreadInput(fg_thread, cur, True)
    user32.SetForegroundWindow(hwnd)
    user32.BringWindowToTop(hwnd)
    user32.AttachThreadInput(fg_thread, cur, False)


def close_windows(title=WINDOW_TITLE):
    WM_CLOSE = 0x10
    for h in find_windows(title):
        user32.PostMessageW(h, WM_CLOSE, 0, 0)


def launch_window(url: str, profile=None):
    browser = chromium_path()
    if browser:
        args = [browser, f"--app={url}", f"--user-data-dir={profile or paths.ui_profile_dir()}", "--window-size=1120,760",
                "--no-first-run", "--no-default-browser-check", "--disable-extensions",
                "--disable-sync", "--disable-features=Translate,msEdgeSidebarV2"]
        subprocess.Popen(args, creationflags=0x08000000, close_fds=True)
    else:
        raise RuntimeError("Chromium browser not found; refusing to use the user's normal browser profile")


# --------------------------------------------------------------- folder picker
_picker_lock = threading.Lock()


def choose_folder(title="Choose a folder", initial=None):
    """Native folder picker. Returns a path string or None if cancelled."""
    with _picker_lock:
        import tkinter
        from tkinter import filedialog
        root = tkinter.Tk()
        root.withdraw()
        root.attributes("-topmost", True)
        try:
            p = filedialog.askdirectory(parent=root, title=title, initialdir=initial or str(Path.home()),
                                        mustexist=True)
        finally:
            root.destroy()
        return str(Path(p)) if p else None


def choose_file(title="Choose a file", kinds=(("All files", "*.*"),)):
    """Native file picker. Returns a path string or None if cancelled."""
    with _picker_lock:
        import tkinter
        from tkinter import filedialog
        root = tkinter.Tk()
        root.withdraw()
        root.attributes("-topmost", True)
        try:
            p = filedialog.askopenfilename(parent=root, title=title, initialdir=str(Path.home()), filetypes=list(kinds))
        finally:
            root.destroy()
        return str(Path(p)) if p else None


def reveal_in_explorer(path: Path):
    subprocess.Popen(["explorer", "/select,", str(path)])
