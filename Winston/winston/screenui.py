"""Puts Winston's cards on the screen, top left.

hud.py draws them; HudWindow shows them. They never take a click or the keyboard, and move to another corner
when the pointer comes near. Two exceptions: what waits for his answer sits bottom right and takes a click, and the answer about something he showed (AnswerCard) is a small window he can scroll, copy and close.
Pointing dims a whole monitor around one clear box; clicks pass through it, and the first one takes it away.

Windows leaves all of them out of screenshots and shared screens, so Winston never sees himself and a client on
a call never sees what Winston says. Windows older than 10 version 2004 can't do that; there, captures still
wait for the card to step aside.
"""
from __future__ import annotations

import ctypes
import os
import queue
import sys
import threading
import time
import tkinter as tk
from ctypes import wintypes
from pathlib import Path

from PIL import Image, ImageTk

from . import commandbar, hud
from .screencoord import active_monitor, pointer_monitor

# Logical (100% scale) pixels. Everything is multiplied by the monitor's scale.
INSET = 20
CARD_WIDTH = 420
CARD_MAX_HEIGHT = 520
CARD_MAX_SHARE = 0.6  # of the work area's height, so small displays keep most of their screen
PICTURE = (384, 130)
GAP = 8               # between cards that share a corner
ASK_LIFT = 36         # keeps what waits for him clear of a taskbar that hides itself

CORNERS = ("top_left", "bottom_left", "top_right", "bottom_right")   # it starts on the left and prefers it
DODGE_PAUSE = 0.35           # seconds between moves, so it never flickers between corners
# The least time a finished card stays up; longer text stays longer. Its record is in Winston's window.
FADE_AFTER = {"done": 8.0, "stopped": 8.0, "problem": 14.0, "waiting": 25.0, "notice": 10.0}
SECONDS_PER_WORD = 0.4
# Movement says one of three things: this is new, this has gone somewhere else, this is over. Nothing moves otherwise.
FADE_SECONDS = 0.35
APPEAR_SECONDS = 0.18
MIC_SECONDS = 2.5            # how long "Mic on" or "Mic off" stays before it fades
FRAME_SECONDS = 0.012        # under the 16 ms between looks, so no frame is skipped
POINT_SECONDS = 60.0         # the longest a box stays up

COLOUR = {name: "#%02x%02x%02x" % getattr(hud, name) for name in ("SURFACE", "EDGE", "IVORY", "SOFT", "SKY", "AMBER", "TRACK", "SADDLE")}
ANSWER_LABELS = {"analyzing": ("Looking at it", "SKY"), "speaking": ("What I see", "SKY"), "ready": ("What I see", "SKY"),
                 "not_captured": ("I didn't look", "AMBER")}


def _overlaps(a, b) -> bool:
    return a[0] < b[2] and b[0] < a[2] and a[1] < b[3] and b[1] < a[3]


def reading_time(view: hud.View) -> float | None:
    """How long a finished card stays before it fades. None while it should stay."""
    least = FADE_AFTER.get(view.phase)
    if least is None:
        return None
    words = len(" ".join((view.title, *view.lines[-1:])).split())
    return max(least, 3 + words * SECONDS_PER_WORD) * hud.LOOK.stays


def strength(now: float, since: float, until: float | None = None, moving: bool = True) -> float:
    """How solid something is, 0 to 1: quick to arrive, unhurried to leave. Without movement it is there or it isn't."""
    if not moving:
        return 0.0 if until is not None and now >= until else 1.0
    here = 1 - (1 - min(1.0, max(0.0, (now - since) / APPEAR_SECONDS))) ** 3
    if until is not None and now > until:
        here = min(here, max(0.0, 1 - ((now - until) / FADE_SECONDS) ** 2))
    return here


def animations_on() -> bool:
    """Whether Windows shows animations (Settings, Accessibility, Visual effects). His choice counts here too."""
    wanted = ctypes.c_int(1)
    try:
        ctypes.windll.user32.SystemParametersInfoW(0x1042, 0, ctypes.byref(wanted), 0)      # SPI_GETCLIENTAREAANIMATION
    except (AttributeError, OSError):
        pass
    return bool(wanted.value)


def corner_position(bounds, size, corner="top_left"):
    """Top-left of a card of `size` (physical pixels) sitting in one corner of the monitor."""
    inset = round(INSET * bounds.scale_x)
    width, height = size
    x = bounds.left + inset if corner.endswith("left") else bounds.right - inset - width
    y = bounds.top + inset if corner.startswith("top") else bounds.bottom - inset - height
    return max(bounds.left, x), max(bounds.top, y)


def free_corner(bounds, area, size, corners=CORNERS):
    """The first corner where a card of `size` stays clear of `area`. None when there is none."""
    for corner in corners:
        x, y = corner_position(bounds, size, corner)
        if not area or not _overlaps((x, y, x + size[0], y + size[1]), area):
            return corner
    return None


def dodge_corner(bounds, current, pointer_area, size):
    """Where the card goes when the pointer comes near: the first free corner, left side first.

    The card stays where it lands; it does not drift back, so it only moves when it has to.
    """
    return free_corner(bounds, pointer_area, size, [c for c in CORNERS if c != current]) or current


def answer_layout(bounds, content_height: int, avoid=None):
    """The answer card's (x, y, width, height): as tall as its words, in the first corner off the chosen area."""
    scale = bounds.scale_x * hud.LOOK.size
    inset = round(INSET * bounds.scale_x)
    width = min(round(CARD_WIDTH * scale), bounds.width - 2 * inset)
    tallest = min(round(CARD_MAX_HEIGHT * scale), round(bounds.height * CARD_MAX_SHARE), bounds.height - 2 * inset)
    height = min(content_height, tallest)
    # Judged at full height, so the card does not change corner as the answer grows.
    first = hud.LOOK.corner
    order = [first, *(c for c in ("top_left", "top_right", "bottom_left", "bottom_right") if c != first)]
    corner = free_corner(bounds, avoid, (width, tallest), order) or first
    return *corner_position(bounds, (width, height), corner), width, height


def under(position, size, taken, gap, up=False):
    """`position`, moved down past whatever is already there, or up from a bottom corner."""
    x, y = position
    for rect in sorted(taken, key=lambda r: -r[3] if up else r[1]):
        if _overlaps((x, y, x + size[0], y + size[1]), rect):
            y = rect[1] - gap - size[1] if up else rect[3] + gap
    return x, y


class _Blend(ctypes.Structure):
    _fields_ = [("op", ctypes.c_ubyte), ("flags", ctypes.c_ubyte), ("alpha", ctypes.c_ubyte),
                ("format", ctypes.c_ubyte)]


class _BitmapHeader(ctypes.Structure):
    _fields_ = [("size", wintypes.DWORD), ("width", wintypes.LONG), ("height", wintypes.LONG),
                ("planes", wintypes.WORD), ("bits", wintypes.WORD), ("compression", wintypes.DWORD),
                ("image_size", wintypes.DWORD), ("x_ppm", wintypes.LONG), ("y_ppm", wintypes.LONG),
                ("used", wintypes.DWORD), ("important", wintypes.DWORD)]


def _gdi():
    """Private handles to user32 and gdi32 with exact signatures (64-bit handles must not be truncated)."""
    user32, gdi32 = ctypes.WinDLL("user32"), ctypes.WinDLL("gdi32")
    user32.GetDC.argtypes, user32.GetDC.restype = [wintypes.HWND], wintypes.HDC
    user32.ReleaseDC.argtypes = [wintypes.HWND, wintypes.HDC]
    user32.UpdateLayeredWindow.argtypes = [
        wintypes.HWND, wintypes.HDC, ctypes.POINTER(wintypes.POINT), ctypes.POINTER(wintypes.SIZE),
        wintypes.HDC, ctypes.POINTER(wintypes.POINT), wintypes.COLORREF, ctypes.POINTER(_Blend), wintypes.DWORD]
    user32.UpdateLayeredWindow.restype = wintypes.BOOL
    user32.ShowWindow.argtypes = [wintypes.HWND, ctypes.c_int]
    user32.SetWindowPos.argtypes = [wintypes.HWND, wintypes.HWND, ctypes.c_int, ctypes.c_int,
                                    ctypes.c_int, ctypes.c_int, wintypes.UINT]
    gdi32.CreateCompatibleDC.argtypes, gdi32.CreateCompatibleDC.restype = [wintypes.HDC], wintypes.HDC
    gdi32.CreateDIBSection.argtypes = [wintypes.HDC, ctypes.c_void_p, wintypes.UINT,
                                       ctypes.POINTER(ctypes.c_void_p), wintypes.HANDLE, wintypes.DWORD]
    gdi32.CreateDIBSection.restype = wintypes.HBITMAP
    gdi32.SelectObject.argtypes, gdi32.SelectObject.restype = [wintypes.HDC, wintypes.HGDIOBJ], wintypes.HGDIOBJ
    gdi32.DeleteObject.argtypes = [wintypes.HGDIOBJ]
    gdi32.DeleteDC.argtypes = [wintypes.HDC]
    return user32, gdi32


def keep_private(hwnd) -> bool:
    """Leave a window out of every screenshot, recording and shared screen. False on older Windows."""
    if os.environ.get("WINSTON_SHOW_IN_CAPTURE"):   # for photographing the cards while working on them
        return False
    try:
        return bool(ctypes.windll.user32.SetWindowDisplayAffinity(wintypes.HWND(hwnd), 0x11))  # WDA_EXCLUDEFROMCAPTURE
    except (AttributeError, OSError):
        return False


def _flush():
    try:
        ctypes.windll.dwmapi.DwmFlush()
    except (AttributeError, OSError):
        pass


class HudWindow:
    """A borderless window whose every pixel has its own transparency. Clicks pass through it unless `takes_clicks`.

    Tk cannot draw that, so the image comes from hud.py and goes on screen with UpdateLayeredWindow. Tk doesn't
    hear clicks on such a window either, so they are read from Windows and left in `clicked` for the next poll.
    """

    def __init__(self, root, takes_clicks=False):
        import win32con
        import win32gui

        self.user32, self.gdi32 = _gdi()
        top = self.top = tk.Toplevel(root)
        top.withdraw()
        top.overrideredirect(True)
        top.update_idletasks()
        self.hwnd = int(top.wm_frame(), 16)
        style = win32gui.GetWindowLong(self.hwnd, win32con.GWL_EXSTYLE)
        win32gui.SetWindowLong(self.hwnd, win32con.GWL_EXSTYLE, style | win32con.WS_EX_LAYERED
                               | (0 if takes_clicks else win32con.WS_EX_TRANSPARENT) | win32con.WS_EX_NOACTIVATE
                               | win32con.WS_EX_TOOLWINDOW | win32con.WS_EX_TOPMOST)
        self.clicked = None
        self._tk_procs = {}
        if takes_clicks:
            hand = win32gui.LoadCursor(0, win32con.IDC_HAND)

            def heard(hwnd, message, wparam, lparam):
                if message == win32con.WM_LBUTTONUP:
                    self.clicked = (lparam & 0xFFFF, lparam >> 16 & 0xFFFF)
                    return 0
                if message == win32con.WM_MOUSEACTIVATE:
                    return 3                     # MA_NOACTIVATE: his own window keeps the keyboard
                if message == win32con.WM_SETCURSOR:
                    win32gui.SetCursor(hand)
                    return 1
                return win32gui.CallWindowProc(self._tk_procs[hwnd], hwnd, message, wparam, lparam)

            for hwnd in {self.hwnd, top.winfo_id()}:      # Tk puts a window of its own inside; clicks land there
                self._tk_procs[hwnd] = win32gui.GetWindowLong(hwnd, win32con.GWL_WNDPROC)
                win32gui.SetWindowLong(hwnd, win32con.GWL_WNDPROC, heard)
        self.private = keep_private(self.hwnd)
        self.visible = False
        self.rect = (0, 0, 0, 0)
        self._surface = None   # (size, memory DC, bitmap, previous object, pixel pointer), kept between frames
        self._painted = None   # the image on it, so a fade only changes how solid the window is

    def _surface_for(self, size):
        """A drawing surface of this size, made once and reused for every frame of that size."""
        if self._surface and self._surface[0] == size:
            return self._surface
        self._free_surface()
        width, height = size
        header = _BitmapHeader(ctypes.sizeof(_BitmapHeader), width, -height, 1, 32, 0, 0, 0, 0, 0, 0)
        memory = self.gdi32.CreateCompatibleDC(None)
        bits = ctypes.c_void_p()
        bitmap = self.gdi32.CreateDIBSection(memory, ctypes.byref(header), 0, ctypes.byref(bits), None, 0)
        if not (bitmap and bits.value):
            self.gdi32.DeleteDC(memory)
            return None
        self._surface = (size, memory, bitmap, self.gdi32.SelectObject(memory, bitmap), bits)
        self._painted = None
        return self._surface

    def _free_surface(self):
        if self._surface:
            _size, memory, bitmap, previous, _bits = self._surface
            self.gdi32.SelectObject(memory, previous)
            self.gdi32.DeleteObject(bitmap)
            self.gdi32.DeleteDC(memory)
            self._surface = None

    def draw(self, image, position, alpha: float = 1.0) -> bool:
        width, height = image.size
        surface = self._surface_for(image.size)
        if surface is None:
            return False
        if image is not self._painted:
            data = image.convert("RGBa").tobytes("raw", "BGRa")   # premultiplied, as Windows wants it
            ctypes.memmove(surface[4], data, len(data))
            self._painted = image
        screen = self.user32.GetDC(None)
        try:
            ok = bool(self.user32.UpdateLayeredWindow(
                self.hwnd, screen, ctypes.byref(wintypes.POINT(*position)),
                ctypes.byref(wintypes.SIZE(width, height)), surface[1], ctypes.byref(wintypes.POINT(0, 0)),
                0, ctypes.byref(_Blend(0, 0, max(0, min(255, round(alpha * 255))), 1)), 2))  # ULW_ALPHA
        finally:
            self.user32.ReleaseDC(None, screen)
        self.rect = (position[0], position[1], position[0] + width, position[1] + height)
        if ok and not self.visible:
            self.user32.ShowWindow(self.hwnd, 4)                            # SW_SHOWNOACTIVATE
            self.visible = True
            self.raise_up()
        return ok

    def raise_up(self):
        """Above other topmost windows too, such as the sheet he drags on."""
        self.user32.SetWindowPos(self.hwnd, wintypes.HWND(-1), 0, 0, 0, 0, 0x0013)  # no size, move or activate

    def hide(self):
        if self.visible:
            self.user32.ShowWindow(self.hwnd, 0)
            self.visible = False

    def destroy(self):
        self.hide()
        self._free_surface()
        self.top.destroy()


class DoublePress:
    """Two presses of a key within `window` seconds. One Esc is too common in other programs to mean stop."""

    def __init__(self, window: float = 0.8):
        self.window, self.last = window, None

    def press(self, now: float) -> bool:
        if self.last is not None and now - self.last <= self.window:
            self.last = None
            return True
        self.last = now
        return False


def drag_area(anchor, pointer, scale: float = 1.0):
    """The box being dragged (or just the pointer), with room around it, as left, top, right, bottom."""
    margin = round(60 * scale)
    (x1, y1), (x2, y2) = anchor or pointer, pointer
    return min(x1, x2) - margin, min(y1, y2) - margin, max(x1, x2) + margin, max(y1, y2) + margin


def _use_monitor_pixels():
    """Draw this thread's windows at the monitor's real DPI instead of having Windows stretch them.

    Only the overlay thread changes; selection and capture keep the process's coordinates.
    """
    try:
        call = ctypes.windll.user32.SetThreadDpiAwarenessContext
        call.argtypes, call.restype = [ctypes.c_void_p], ctypes.c_void_p
        call(ctypes.c_void_p(-4))  # per-monitor v2
    except (AttributeError, OSError):
        pass


KEY = "#010203"              # the one colour that becomes glass in the answer panel
FROST_ALPHA = 224            # how much of Winston's night blue tints the frosted glass (of 255)
PILL = "#2f4b60"             # buttons sit on solid pills, because clicks on the glass fall through to the page behind


class _Accent(ctypes.Structure):
    _fields_ = [("state", ctypes.c_int), ("flags", ctypes.c_int), ("colour", ctypes.c_uint), ("animation", ctypes.c_int)]


class _Composition(ctypes.Structure):
    _fields_ = [("attribute", ctypes.c_int), ("data", ctypes.POINTER(_Accent)), ("size", ctypes.c_size_t)]


def frost(hwnd, rgb=hud.SURFACE, alpha=FROST_ALPHA) -> bool:
    """Windows' acrylic behind a window: the page shows through blurred, tinted with `rgb`. False when the call
    isn't there (older Windows); with transparency effects turned off the tint shows as a plain colour."""
    try:
        r, g, b = rgb
        accent = _Accent(4, 2, (alpha << 24) | (b << 16) | (g << 8) | r, 0)      # ACCENT_ENABLE_ACRYLICBLURBEHIND
        data = _Composition(19, ctypes.pointer(accent), ctypes.sizeof(accent))      # WCA_ACCENT_POLICY
        return bool(ctypes.windll.user32.SetWindowCompositionAttribute(wintypes.HWND(hwnd), ctypes.byref(data)))
    except (AttributeError, OSError):
        return False


def _round_corners(hwnd):
    """Windows 11 rounded corners, hairline border and soft shadow. Older versions ignore it."""
    edge = hud.EDGE[0] | hud.EDGE[1] << 8 | hud.EDGE[2] << 16
    for attribute, value in ((33, 2), (34, edge)):
        setting = ctypes.c_int(value)
        try:
            ctypes.windll.dwmapi.DwmSetWindowAttribute(
                wintypes.HWND(hwnd), attribute, ctypes.byref(setting), ctypes.sizeof(setting))
        except (AttributeError, OSError):
            return


class AnswerCard:
    """What Winston sees in the part of the screen he was shown: the picture, the answer, and where it came from."""

    def __init__(self, root, bounds, on_close):
        self.scale, self.bounds = bounds.scale_x * hud.LOOK.size, bounds
        px = self.px
        self.shown = self.picture_path = None
        card = self.card = tk.Toplevel(root)
        card.withdraw()
        card.overrideredirect(True)
        card.attributes("-topmost", True)
        card.update_idletasks()
        self.hwnd = int(card.wm_frame(), 16)
        self.private = keep_private(self.hwnd)
        _round_corners(self.hwnd)
        # Frosted glass where Windows allows it: the key colour becomes the blurred page behind.
        self.frosted = sys.getwindowsversion().build >= 22000 and frost(self.hwnd)
        surface = self.surface = KEY if self.frosted else COLOUR["SURFACE"]
        card.configure(bg=surface)
        if self.frosted:
            card.attributes("-transparentcolor", KEY)
        if sys.getwindowsversion().build < 22000:
            card.configure(highlightthickness=1, highlightbackground=COLOUR["EDGE"], highlightcolor=COLOUR["EDGE"])
        card.bind("<Escape>", lambda _event: on_close())
        card.bind("<Button-1>", lambda _event: card.focus_force())

        pad = px(18)
        header = self.header = tk.Frame(card, bg=surface)
        header.pack(fill="x", padx=(pad, px(10)), pady=(px(10), px(6)))
        self.label = tk.Label(header, bg=surface, bd=0, font=self.font(15, "Segoe UI Semibold"))
        self.label.pack(side="left")
        self.button(header, "Close", on_close).pack(side="right")
        self.copy = self.button(header, "Copy", self._copy)

        self.footer = tk.Label(card, bg=surface, fg=COLOUR["SOFT"], bd=0, justify="left", anchor="w",
                               font=self.font(14), wraplength=px(CARD_WIDTH - 36))
        self.picture = tk.Label(card, bg=COLOUR["TRACK"], bd=0)

        body = self.body = tk.Frame(card, bg=surface)
        body.pack(fill="both", expand=True, padx=(pad, px(8)), pady=(0, px(14)))
        self.track = tk.Frame(body, bg=surface, width=px(6))
        self.track.pack(side="right", fill="y")
        self.thumb = tk.Frame(self.track, bg=COLOUR["EDGE"], cursor="arrow")
        self.thumb.bind("<B1-Motion>", self._drag)
        self.words = tk.Text(
            body, height=1, width=1, wrap="word", relief="flat", bd=0, highlightthickness=0, bg=COLOUR["SURFACE"],
            fg=COLOUR["IVORY"], selectbackground="#4c7189", selectforeground="#ffffff", font=self.font(16),
            padx=0, pady=0, cursor="arrow", spacing2=px(3), spacing3=px(3), yscrollcommand=self._scrolled)
        self.words.tag_configure("earlier", foreground=COLOUR["SOFT"])
        # On glass, only solid pixels take the mouse, so the words sit on a solid pane and the wheel is bound there too.
        self.words.bind("<MouseWheel>", lambda e: self.words.yview_scroll(-1 if e.delta > 0 else 1, "units"))
        self.words.configure(state="disabled")
        self.words.pack(side="left", fill="both", expand=True)
        # Text only wraps, and so can only be measured, in a mapped window.
        card.geometry("+-32000+-32000")
        card.deiconify()

    def px(self, value) -> int:
        return round(value * self.scale)

    def font(self, size, family="Segoe UI"):
        return family, -self.px(size)          # negative: pixels, not points

    def button(self, parent, text, command):
        return tk.Button(parent, text=text, command=command, relief="flat", bd=0, highlightthickness=0,
                         bg=PILL if self.frosted else COLOUR["SURFACE"], fg=COLOUR["IVORY"], activebackground=COLOUR["TRACK"],
                         activeforeground=COLOUR["IVORY"], padx=self.px(10), pady=self.px(4),
                         font=self.font(15), cursor="hand2")

    @property
    def rect(self):
        left, top = self.card.winfo_rootx(), self.card.winfo_rooty()
        return left, top, left + self.card.winfo_width(), top + self.card.winfo_height()

    def show(self, state):
        label, colour = ANSWER_LABELS[state.phase]
        self.label.configure(text=label, fg=COLOUR[colour])
        finished = state.phase in ("ready", "speaking")
        self.copy.pack(side="right") if finished else self.copy.pack_forget()
        self._show_picture(state.selection_path)
        self._show_words(state.dialogue)
        self.footer.configure(text=state.source)
        if state.source:
            self.footer.pack(side="bottom", fill="x", padx=self.px(18), pady=(0, self.px(14)), before=self.body)
        else:
            self.footer.pack_forget()

        def place(content):
            x, y, width, height = answer_layout(self.bounds, content, state.selection_bounds)
            self.card.geometry(f"{width}x{height}+{x}+{y}")
            self.card.update_idletasks()

        place(self.px(CARD_MAX_HEIGHT))
        # Text wraps to the real width first, then the card shrinks to what it needs.
        words = int(self.words.tk.call(self.words, "count", "-update", "-ypixels", "1.0", "end"))
        parts = [self.header.winfo_reqheight() + self.px(16), words + self.px(18)]
        if self.picture.winfo_manager():
            parts.append(self.picture.winfo_reqheight() + self.px(12))
        if state.source:
            parts.append(self.footer.winfo_reqheight() + self.px(14))
        place(sum(parts))
        self.words.yview("newest")

    def _show_words(self, text):
        """The newest part is bright and scrolled to its start; what came before it is quieter."""
        if text == self.shown:
            return
        before, self.shown = self.shown, text
        earlier = len(before) + 2 if before and text.startswith(before + "\n\n") else 0
        self.words.configure(state="normal")
        self.words.delete("1.0", "end")
        self.words.insert("end", text[:earlier], "earlier")
        self.words.insert("end", text[earlier:])
        self.words.mark_set("newest", f"1.0+{earlier}c")
        self.words.mark_gravity("newest", "left")
        self.words.configure(state="disabled")

    def _show_picture(self, path):
        if path == self.picture_path and path:
            return
        self.picture_path = path
        self.picture.pack_forget()
        if not path:
            return
        try:
            with Image.open(Path(path)) as source:
                image = source.convert("RGB")
        except OSError:  # captures are deleted after a while; the card may outlive them
            return
        image.thumbnail((self.px(PICTURE[0]), self.px(PICTURE[1])), Image.Resampling.LANCZOS)
        self.photo = ImageTk.PhotoImage(image, master=self.card)
        self.picture.configure(image=self.photo, padx=1, pady=1)
        self.picture.pack(anchor="w", padx=self.px(18), pady=(0, self.px(12)), before=self.body)

    def _copy(self):
        self.card.clipboard_clear()
        self.card.clipboard_append(self.shown or "")
        self.copy.configure(text="Copied")
        self.card.after(1500, lambda: self.copy.winfo_exists() and self.copy.configure(text="Copy"))

    def _scrolled(self, first, last):
        first, last = float(first), float(last)
        if last - first >= 0.999:
            self.thumb.place_forget()
        else:
            self.thumb.place(relx=0, rely=first, relwidth=1, relheight=last - first)

    def _drag(self, event):
        height = max(1, self.track.winfo_height())
        offset = event.y_root - self.track.winfo_rooty() - self.thumb.winfo_height() / 2
        self.words.yview_moveto(offset / height)

    def destroy(self):
        self.card.destroy()


class OverlayRenderer:
    def __init__(self, events):
        self.events = events
        self.state = self.root = self.answer = None
        self.bar = None
        self.corner = hud.LOOK.corner  # outlives hiding for a screenshot, so that doesn't send the card home
        self.mic = self.mic_image = None   # the microphone tag: its window and picture
        self.mic_at = self.mic_drawn = 0.0
        self.mic_bounds = None
        self.asks = {}                     # what waits for him, by id, oldest first
        self.ask = self.ask_later = self.ask_image = None
        self.ask_id, self.ask_at, self.ask_spot = None, 0.0, (0, 0)
        self.moving = True                 # Windows' own animation setting, read again for each thing that opens
        self.point_image, self.point_at = None, 0.0
        self.pointer = self.pointed = None      # the dimmed screen's window, and the state it shows
        self.point_down = True
        self._forget_hud()

    def _forget_hud(self):
        self.hud = None            # the window
        self.painter = None        # hud.Hud, which draws its frames
        self.view = None
        self.hud_bounds = None
        self.hud_size = (0, 0)
        self.shown_at = None       # when it appeared in the place it is now
        self.drawn_at = 0.0
        self.drawn_left = 0
        self.moved_at = 0.0
        self.fade_at = None
        self.hud_anchor = None     # where a drag began, for keeping out of its way
        self.esc_down = False
        self.escape = DoublePress()

    def run(self):
        _use_monitor_pixels()
        try:
            root = tk.Tk()
            root.withdraw()
            root.protocol("WM_DELETE_WINDOW", lambda: None)
            self.root = root
            root.after(30, self._poll)
            root.mainloop()
        except tk.TclError:
            return

    def _poll(self):
        try:
            changed = False
            try:
                while True:
                    item = self.events.get_nowait()
                    if isinstance(item, hud.MicTag):
                        self._show_mic(item)
                        continue
                    if isinstance(item, commandbar.Bar):
                        self._show_bar(item)
                        continue
                    if isinstance(item, hud.Ask):
                        self._take_ask(item)
                        continue
                    self.state = item
                    changed = True
                    if item.painted:   # a capture follows
                        self._close_mic()
            except queue.Empty:
                pass
            if changed:
                self._render()
            self._animate_hud()
            self._animate_ask()
            self._animate_mic()
            self._watch_pointing()
        finally:
            self.root.after(16, self._poll)

    # ---- the line he types on

    def _show_bar(self, item):
        if self.bar:                       # the same keys again put it away
            self.bar.close()
            return

        def gone():
            self.bar = None

        self.bar = commandbar.BarWindow(self.root, item.app, gone)

    # ---- what waits for him

    def _take_ask(self, item):
        self.asks.pop(item.id, None)
        if item.title:
            self.asks[item.id] = item
        self._show_ask()

    def _show_ask(self):
        if not self.asks:
            if self.ask:
                self.ask.destroy()
            self.ask = self.ask_id = None
            return
        bounds = active_monitor()
        if self.ask is None:
            self.ask = HudWindow(self.root, takes_clicks=True)
        first = next(iter(self.asks.values()))
        image, self.ask_later = hud.ask_card(first, len(self.asks) - 1, bounds.scale_x * hud.LOOK.size)
        x, y = corner_position(bounds, image.size, "bottom_left" if hud.LOOK.corner == "bottom_right" else "bottom_right")
        self.ask_image, self.ask_spot = image, (x, y - round(ASK_LIFT * bounds.scale_x))
        if first.id != self.ask_id:        # another question arrives like the first did, so it isn't taken for the old one
            self.ask_id, self.ask_at, self.moving = first.id, time.time(), animations_on()
        self._draw_ask(time.time())

    def _draw_ask(self, now):
        self.ask.draw(self.ask_image, self.ask_spot, max(0.02, strength(now, self.ask_at, moving=self.moving)))

    def _ask_clicked(self, x, y):
        """Either way the card goes. The question itself stays first on Today until it is answered."""
        left, top, right, bottom = self.ask_later
        later = left <= x <= right and top <= y <= bottom
        self.asks.clear()
        self._show_ask()
        if not later:
            from . import screenoverlay
            screenoverlay.request_open()

    def _animate_ask(self):
        if not self.asks:
            return
        if self.ask.clicked:
            self._ask_clicked(*self.ask.clicked)
            return
        now = time.time()
        late = [key for key, item in self.asks.items() if item.until <= now]
        for key in late:
            del self.asks[key]
        if late:
            self._show_ask()
        elif now - self.ask_at < APPEAR_SECONDS + 0.1:
            self._draw_ask(now)

    # ---- the microphone tag

    def _show_mic(self, tag):
        if not tag.text:
            self._close_mic()
            if tag.painted:
                self.root.update_idletasks()
                _flush()
                tag.painted.set()
            return
        self.mic_bounds = active_monitor()
        self.mic_image = hud.mic_tag(tag.text, self.mic_bounds.scale_x * hud.LOOK.size)
        self.mic_at = time.time()
        if self.mic is None:
            self.mic, self.moving = HudWindow(self.root), animations_on()
        else:
            self.mic_at -= APPEAR_SECONDS  # already there: the words change, and it doesn't blink
        self._draw_mic(time.time())

    def _draw_mic(self, now):
        taken = [self.hud.rect] if self.hud and self.hud.visible else []
        taken += [self.answer.rect] if self.answer else []
        size = self.mic_image.size
        corner = hud.LOOK.corner
        spot = under(corner_position(self.mic_bounds, size, corner), size, taken, round(GAP * self.mic_bounds.scale_x), corner.startswith("bottom"))
        self.mic.draw(self.mic_image, spot, max(0.02, strength(now, self.mic_at, self.mic_at + MIC_SECONDS, self.moving)))
        self.mic_drawn = now

    def _animate_mic(self):
        if self.mic is None:
            return
        now = time.time()
        if now - self.mic_at >= MIC_SECONDS + (FADE_SECONDS if self.moving else 0):
            self._close_mic()
        elif now - self.mic_drawn >= FRAME_SECONDS:
            self._draw_mic(now)

    def _close_mic(self):
        if self.mic:
            self.mic.destroy()
        self.mic = self.mic_image = None

    # ---- pointing at one thing

    def _show_pointing(self, state):
        import win32gui
        bounds = active_monitor()
        self.point_image = hud.point_image(state.screen, state.target, state.dialogue, bounds.scale_x * hud.LOOK.size)
        if self.pointer is None:
            self.pointer = HudWindow(self.root)
            self.point_at, self.moving = time.time(), animations_on()      # the screen dims, rather than goes dark
        self.pointer.draw(self.point_image, state.screen[:2], max(0.02, strength(time.time(), self.point_at, moving=self.moving)))
        self.pointer.raise_up()
        self.pointed, self.point_down = state, True     # a button still held from before doesn't count
        try:
            self.point_place = win32gui.GetWindowRect(state.window) if state.window else None
        except win32gui.error:
            self.point_place = None

    def _hide_pointing(self):
        if self.pointer:
            self.pointer.destroy()
        self.pointer = self.pointed = self.point_image = None

    def _watch_pointing(self):
        """The box marks a place, so it goes at his first click, at Esc, or when that window moves, closes or is covered."""
        if self.pointed is None:
            return
        import win32api
        import win32gui
        now = time.time()
        state, gone = self.pointed, now - self.pointed.started > POINT_SECONDS
        if now - self.point_at < APPEAR_SECONDS + 0.1:
            self.pointer.draw(self.point_image, state.screen[:2], max(0.02, strength(now, self.point_at, moving=self.moving)))
        down = win32api.GetAsyncKeyState(0x01) < 0 or win32api.GetAsyncKeyState(0x02) < 0
        if down and not self.point_down:
            gone = True
        self.point_down = down
        if win32api.GetAsyncKeyState(0x1B) < 0:
            gone = True
        if state.window and not gone:
            try:
                gone = win32gui.IsIconic(state.window) or win32gui.GetWindowRect(state.window) != self.point_place
                front = win32gui.GetForegroundWindow()
                gone = gone or (time.time() - state.started > 1.5 and front not in (0, state.window)
                                and win32gui.GetWindowText(front) != "")
            except win32gui.error:
                gone = True
        if gone:
            self._hide_pointing()
            from . import screenoverlay
            screenoverlay.stop_pointing(state.started)

    # ---- the card

    def _render(self):
        state = self.state
        if self.pointed and state is not self.pointed:
            self._hide_pointing()
        if state.phase in ANSWER_LABELS:
            self._close_hud()
            if self.answer is None:
                self.answer = AnswerCard(self.root, active_monitor(), self._close_answer)
            self.answer.show(state)
        else:
            if self.answer:
                self.answer.destroy()
                self.answer = None
            if state.phase in ("idle", "pointing"):
                self._close_hud()
                if state.phase == "pointing":
                    self._show_pointing(state)
            else:
                self._render_hud(state)
        if state.painted:
            self.root.update_idletasks()
            _flush()
            state.painted.set()

    @staticmethod
    def _close_answer():
        from . import screenoverlay
        screenoverlay.close()

    def _render_hud(self, state):
        if state.hidden:   # Winston is about to take a screenshot
            if self.hud:
                self.hud.hide()
            return
        view = hud.view_of(state)
        if self.hud is None or (self.view and (view.started, view.look) != (self.view.started, self.view.look)):
            # Something new opens on the monitor he is working on. While he selects, the foreground window
            # is the sheet across every monitor, so the pointer decides.
            bounds = pointer_monitor() if state.phase == "selecting" else active_monitor()
            if self.hud is None:
                self.hud, self.moving = HudWindow(self.root), animations_on()
                self.shown_at = None
                self.corner = hud.LOOK.corner
            scale = bounds.scale_x * hud.LOOK.size
            if self.painter is None or self.painter.scale != scale:
                self.painter = hud.Hud(scale)
            self.hud_bounds = bounds
        self.view = view
        stay = reading_time(view)
        self.fade_at = time.time() + stay if stay else None   # anything new brings it back to full
        if view.phase == "talking" and state.said_until:
            self.fade_at = state.said_until      # word that he has finished can get lost; the card still goes
        self._draw_hud(time.time())

    def _draw_hud(self, now):
        image = self.painter.frame(self.view, now)
        self.hud_size, self.drawn_left = image.size, self.view.left(now)
        if self.shown_at is None:
            self.shown_at = now
        self.hud.draw(image, corner_position(self.hud_bounds, image.size, self.corner),
                      max(0.02, strength(now, self.shown_at, self.fade_at, self.moving)))
        self.drawn_at = now

    def _animate_hud(self):
        """Keep away from the pointer, listen for Esc twice, count down, and fade when finished."""
        if self.hud is None or self.view is None or not self.hud.visible:
            return
        import win32api
        import win32con

        try:
            pointer = win32api.GetCursorPos()
        except win32api.error:  # the lock screen and UAC own the pointer
            return
        now = time.time()
        if self.fade_at is not None and now >= self.fade_at + (FADE_SECONDS if self.moving else 0):
            self._close_hud()
            self.corner = hud.LOOK.corner   # the next card starts back where he likes it
            return

        if win32api.GetAsyncKeyState(win32con.VK_LBUTTON) < 0:
            self.hud_anchor = self.hud_anchor or pointer
        else:
            self.hud_anchor = None
        area = drag_area(self.hud_anchor, pointer, self.hud_bounds.scale_x)
        moved = False
        if _overlaps(self.hud.rect, area) and now - self.moved_at >= DODGE_PAUSE:
            corner = dodge_corner(self.hud_bounds, self.corner, area, self.hud_size)
            if corner != self.corner:
                self.corner, self.moved_at, moved = corner, now, True
                self.shown_at = now            # it arrives in the new corner, so the eye finds it there

        down = win32api.GetAsyncKeyState(win32con.VK_ESCAPE) < 0
        if down and not self.esc_down and self.view.phase in hud.ACTIVE and self.escape.press(now):
            from . import screenoverlay
            screenoverlay.request_stop("esc")
        self.esc_down = down

        animated = (now - self.shown_at < APPEAR_SECONDS + 0.05 or self.view.left(now) != self.drawn_left
                    or (self.fade_at is not None and now >= self.fade_at))
        if moved or (animated and now - self.drawn_at >= FRAME_SECONDS):
            self._draw_hud(now)
        if self.view.phase == "selecting":
            self.hud.raise_up()        # the sheet he drags on is topmost too, and may open after this

    def _close_hud(self):
        if self.hud:
            self.hud.destroy()
        self._forget_hud()


def run_overlay(events):
    OverlayRenderer(events).run()


def _unseen(events):
    """While a build is being checked on somebody's PC: Tk must start, and then nothing is drawn, so no practice answer is taken for a real one."""
    root = tk.Tk()
    root.withdraw()
    root.update()
    root.destroy()
    while True:
        painted = getattr(events.get(), "painted", None)
        if painted is not None:
            painted.set()


def start_overlay(events):
    thread = threading.Thread(
        target=_unseen if os.environ.get("WINSTON_TEST_API") and not os.environ.get("WINSTON_TEST_SHOW") else run_overlay, args=(events,), name="winston-screen-overlay", daemon=True
    )
    thread.start()
    return thread
