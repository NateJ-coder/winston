"""Native renderer for Winston's screen overlay: one small glass card, top-left.

For screen analysis the card has two forms. While selecting or watching it is a click-through status
pill (eyes and a label). Otherwise it is the dialogue card: status header, response, collapsible evidence.

Everything else Winston does shows on the activity card instead: a see-through HUD drawn by hud.py and
put on screen with per-pixel transparency (HudWindow). It never takes a click and keeps away from the
pointer; Esc pressed twice stops what Winston is doing.

Glass: on Windows 11 with transparency effects on, the card is backed by the compositor's acrylic
blur. That uses SetWindowCompositionAttribute, which Microsoft does not document; the documented
DWMWA_SYSTEMBACKDROP_TYPE turns solid grey whenever its window is not focused, and this overlay
never takes focus by itself. Everywhere else the card is a plain translucent window: transparency,
not blur.
"""
from __future__ import annotations

import ctypes
import math
import queue
import random
import sys
import threading
import time
import tkinter as tk
from ctypes import wintypes
from pathlib import Path

from PIL import Image, ImageDraw, ImageTk

from . import hud
from .screencoord import active_monitor, pointer_monitor

# Logical (100% scale) pixels. Everything is multiplied by the monitor's scale.
INSET = 20
CARD_WIDTH = 336
CARD_MAX_HEIGHT = 360
CARD_MAX_SHARE = 0.6  # of the work area's height, so small displays keep most of their screen
HEADER_HEIGHT = 42
PAD = 14
EYES = (40, 18)
THUMB = (96, 60)
PILL_WIDTHS = {"watching": 150, "selecting": 322}
PILL_HINTS = {"selecting": "Drag a box  ·  Esc to cancel"}

# Winston's palette (desk/assets/winston-theme.css): a deep slate-blue glass, ivory words, amber for status.
# Dark enough that ivory text stays legible over a white page, and light enough to read as Winston's blue over a dark one.
GLASS_SURFACE = "#000000"  # black GDI pixels are where the acrylic shows through
SOLID_SURFACE = "#1d3140"
SOLID_ALPHA = 0.95
GLASS_TINT = 0xCC42301D  # AABBGGRR: #1d3042 at 80%
TEXT = "#f5ecdc"  # ivory
MUTED = "#c3b6a4"  # warm grey: earlier turns of the conversation
ACCENT = "#f8c487"  # amber: the status word
GLASS_ACCENT = "#b97a30"  # the acrylic adds its own light; this lands on amber over light and dark pages
HAIRLINE = "#3e5768"
SELECTION = "#4c7189"  # selected text, clearly visible against the glass
EYE_RIM = "#a8865e"  # bronze; stays darker than the pupils so they read as the bright part
EYE_FILL = "#13232d"
PUPIL = "#f8efe0"
LABEL_FONT = "Bahnschrift"  # the Briefing's narrow face for short labels; Segoe UI for reading
BORDER_COLORREF = 0x68573E  # 00BBGGRR
BLINK_SECONDS = 0.2


def _overlaps(a, b) -> bool:
    return a[0] < b[2] and b[0] < a[2] and a[1] < b[3] and b[1] < a[3]


def overlay_layout(bounds, with_panel: bool, content_height: int | None = None,
                   avoid=None, pill_width: int = PILL_WIDTHS["watching"]):
    """Return the (x, y, width, height) of the card and of the eyes inside its header.

    The card sits top-left. Only when that would cover `avoid` (the selected area, as left, top,
    right, bottom) does it take the first free corner instead.
    """
    scale = bounds.scale_x
    inset = round(INSET * scale)
    room_x, room_y = bounds.width - 2 * inset, bounds.height - 2 * inset
    if with_panel:
        width = min(round(CARD_WIDTH * scale), room_x)
        tallest = min(round(CARD_MAX_HEIGHT * scale), round(bounds.height * CARD_MAX_SHARE), room_y)
        height = min(content_height or tallest, tallest)
    else:
        width = min(round(pill_width * scale), room_x)
        tallest = height = min(round(HEADER_HEIGHT * scale), room_y)

    left, top = bounds.left + inset, bounds.top + inset
    right, bottom = bounds.right - inset - width, bounds.bottom - inset
    x, y = left, top
    if avoid:
        # Judged at full height, so the card does not change corner as the answer grows.
        for corner_x, corner_y, at_bottom in (
            (left, top, False), (right, top, False), (left, bottom, True), (right, bottom, True),
        ):
            edge = corner_y - tallest if at_bottom else corner_y
            if not _overlaps((corner_x, edge, corner_x + width, edge + tallest), avoid):
                x, y = corner_x, corner_y - height if at_bottom else corner_y
                break
    eyes_width, eyes_height = (round(side * scale) for side in EYES)
    eyes = (x + round(PAD * scale), y + (round(HEADER_HEIGHT * scale) - eyes_height) // 2,
            eyes_width, eyes_height)
    return (x, y, width, height), eyes


# ---- the activity card (drawn by hud.py): see-through, never takes a click, keeps away from the pointer
CORNERS = ("top_left", "bottom_left", "top_right", "bottom_right")   # it starts on the left and prefers it
DODGE_PAUSE = 0.35           # seconds between moves, so it never flickers between corners
# Seconds the last line stays up before the card fades. Its full record stays in Winston's window.
FADE_AFTER = {"done": 8.0, "stopped": 8.0, "problem": 12.0, "waiting": 20.0, "notice": 10.0}
FADE_SECONDS = 0.6
APPEAR_SECONDS = 0.18        # a quick fade in, like a projector coming on
MIC_SECONDS = 2.5            # how long "Mic on" or "Mic off" stays before it fades
FRAME_SECONDS = 1 / 24       # the rings and clock are redrawn at most this often; slow rings need no more


def corner_position(bounds, size, corner="top_left"):
    """Top-left of a card of `size` (physical pixels) sitting in one corner of the monitor."""
    inset = round(INSET * bounds.scale_x)
    width, height = size
    x = bounds.left + inset if corner.endswith("left") else bounds.right - inset - width
    y = bounds.top + inset if corner.startswith("top") else bounds.bottom - inset - height
    return max(bounds.left, x), max(bounds.top, y)


def dodge_corner(bounds, current, pointer_area, size):
    """Where the card goes when the pointer comes near: the first free corner, left side first.

    The card stays where it lands; it does not drift back, so it only moves when it has to.
    """
    for corner in CORNERS:
        if corner == current:
            continue
        x, y = corner_position(bounds, size, corner)
        if not _overlaps((x, y, x + size[0], y + size[1]), pointer_area):
            return corner
    return current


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


class HudWindow:
    """A borderless, click-through window whose every pixel has its own transparency.

    Tk cannot draw that, so the image comes from hud.py and goes on screen with UpdateLayeredWindow.
    """

    def __init__(self, root):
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
                               | win32con.WS_EX_TRANSPARENT | win32con.WS_EX_NOACTIVATE
                               | win32con.WS_EX_TOOLWINDOW | win32con.WS_EX_TOPMOST)
        self.visible = False
        self.rect = (0, 0, 0, 0)
        self._surface = None   # (size, memory DC, bitmap, previous object, pixel pointer), kept between frames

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
        data = image.convert("RGBa").tobytes("raw", "BGRa")   # premultiplied, as Windows wants it
        ctypes.memmove(surface[4], data, len(data))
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
            self.user32.SetWindowPos(self.hwnd, wintypes.HWND(-1), 0, 0, 0, 0, 0x0013)  # topmost, no move
            self.visible = True
        return ok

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


def gaze_target(center, pointer, scale: float = 1.0):
    """Direction of the pointer from an eye, as (x, y) within the unit circle."""
    dx, dy = pointer[0] - center[0], pointer[1] - center[1]
    distance = math.hypot(dx, dy)
    if not distance:
        return 0.0, 0.0
    reach = min(distance / (160 * scale), 1)
    return dx / distance * reach, dy / distance * reach


def draw_eyes(size, gaze, openness: float, surface: str) -> Image.Image:
    """Both eyes, drawn oversize and reduced because Tk's own ovals are not antialiased."""
    over = 4
    width, height = size[0] * over, size[1] * over
    image = Image.new("RGB", (width, height), surface)
    draw = ImageDraw.Draw(image)
    radius = height / 2 - over / 2
    line = max(1, round(height / 15))
    middle = height / 2
    squash = max(openness, 0.1)
    for center, (gaze_x, gaze_y) in zip((radius + over / 2, width - radius - over / 2), gaze):
        draw.ellipse((center - radius, middle - radius * squash,
                      center + radius, middle + radius * squash),
                     fill=EYE_FILL, outline=EYE_RIM, width=line)
        if openness > 0.45:
            pupil = radius * 0.36
            travel = radius - pupil - line * 1.6
            x, y = center + gaze_x * travel, middle + gaze_y * travel * squash
            draw.ellipse((x - pupil, y - pupil * squash, x + pupil, y + pupil * squash),
                         fill=PUPIL)
    return image.resize(size, Image.Resampling.LANCZOS)


class _AccentPolicy(ctypes.Structure):
    _fields_ = [("state", ctypes.c_int), ("flags", ctypes.c_int),
                ("gradient", ctypes.c_uint), ("animation", ctypes.c_int)]


class _CompositionData(ctypes.Structure):
    _fields_ = [("attribute", ctypes.c_int), ("data", ctypes.c_void_p), ("size", ctypes.c_size_t)]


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


def glass_supported() -> bool:
    if sys.getwindowsversion().build < 22000:
        return False
    import winreg
    try:
        with winreg.OpenKey(
            winreg.HKEY_CURRENT_USER,
            r"Software\Microsoft\Windows\CurrentVersion\Themes\Personalize",
        ) as key:
            return bool(winreg.QueryValueEx(key, "EnableTransparency")[0])
    except OSError:
        return False


def _apply_glass(hwnd) -> bool:
    try:
        margins = (ctypes.c_int * 4)(-1, -1, -1, -1)
        if ctypes.windll.dwmapi.DwmExtendFrameIntoClientArea(wintypes.HWND(hwnd), margins):
            return False
        policy = _AccentPolicy(4, 0, GLASS_TINT, 0)  # ACCENT_ENABLE_ACRYLICBLURBEHIND
        data = _CompositionData(19, ctypes.addressof(policy), ctypes.sizeof(policy))
        return bool(ctypes.windll.user32.SetWindowCompositionAttribute(
            wintypes.HWND(hwnd), ctypes.byref(data)))
    except (AttributeError, OSError):
        return False


def _round_corners(hwnd):
    """Windows 11 rounded corners, hairline border and soft shadow. Older versions ignore it."""
    for attribute, value in ((33, 2), (34, BORDER_COLORREF)):
        setting = ctypes.c_int(value)
        try:
            ctypes.windll.dwmapi.DwmSetWindowAttribute(
                wintypes.HWND(hwnd), attribute, ctypes.byref(setting), ctypes.sizeof(setting))
        except (AttributeError, OSError):
            return


class OverlayRenderer:
    def __init__(self, events):
        self.events = events
        self.state = None
        self.root = None
        self.evidence_open = True
        self.gaze = [(0.0, 0.0), (0.0, 0.0)]
        self.next_blink = time.time() + random.uniform(4.5, 7.5)
        self.corner = "top_left"  # outlives hiding for a screenshot, so that doesn't send the card home
        self.mic = self.mic_image = None   # the microphone tag: its window and picture
        self.mic_at = self.mic_drawn = 0.0
        self.mic_bounds = None
        self._forget_card()
        self._forget_hud()

    def _forget_card(self):
        self.card = None
        self.card_key = None
        self.eyes = self.eyes_photo = self.eyes_drawn = None
        self.dialogue = None
        self.evidence = None
        self.evidence_images = []
        self.shown_text = ""
        self.drag_anchor = None

    def _forget_hud(self):
        self.hud = None            # the window
        self.painter = None        # hud.Hud, which draws its frames
        self.view = None
        self.hud_bounds = None
        self.hud_size = (0, 0)
        self.shown_at = None
        self.drawn_at = 0.0
        self.moved_at = 0.0
        self.fade_at = None
        self.hud_anchor = None     # where a drag began, for keeping out of its way
        self.hud_gaze = [(0.0, 0.0), (0.0, 0.0)]
        self.eyes_drawn_hud = None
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
                    self.state = item
                    changed = True
                    if item.painted:   # a capture follows
                        self._close_mic()
            except queue.Empty:
                pass
            if changed:
                self._render()
            self._animate()
            self._animate_hud()
            self._animate_mic()
        finally:
            self.root.after(16, self._poll)

    # ---- the microphone tag

    def _show_mic(self, tag):
        if not tag.text:
            self._close_mic()
            if tag.painted:
                self.root.update_idletasks()
                try:
                    ctypes.windll.dwmapi.DwmFlush()
                except (AttributeError, OSError):
                    pass
                tag.painted.set()
            return
        self.mic_bounds = active_monitor()
        self.mic_image = hud.mic_tag(tag.text, self.mic_bounds.scale_x)
        self.mic_at = time.time()
        if self.mic is None:
            self.mic = HudWindow(self.root)
        self._draw_mic(self.mic_at)

    def _draw_mic(self, now):
        x, y = corner_position(self.mic_bounds, self.mic_image.size)
        size = self.mic_image.size
        taken = [self.hud.rect] if self.hud and self.hud.visible else []
        if self.card:
            left, top = self.card.winfo_rootx(), self.card.winfo_rooty()
            taken.append((left, top, left + self.card.winfo_width(), top + self.card.winfo_height()))
        for rect in taken:   # the corner is in use: sit just under whatever is there
            if _overlaps((x, y, x + size[0], y + size[1]), rect):
                y = rect[3] + round(8 * self.mic_bounds.scale_x)
        age = now - self.mic_at
        alpha = min(1.0, age / APPEAR_SECONDS, 1 - (age - MIC_SECONDS) / FADE_SECONDS)
        self.mic.draw(self.mic_image, (x, y), max(0.02, alpha))
        self.mic_drawn = now

    def _animate_mic(self):
        if self.mic is None:
            return
        now = time.time()
        if now - self.mic_at >= MIC_SECONDS + FADE_SECONDS:
            self._close_mic()
        elif now - self.mic_drawn >= FRAME_SECONDS:
            self._draw_mic(now)

    def _close_mic(self):
        if self.mic:
            self.mic.destroy()
        self.mic = self.mic_image = None

    def _px(self, value) -> int:
        return round(value * self.scale)

    def _font(self, size, *style, family="Segoe UI"):
        return (family, -self._px(size), *style)  # negative: pixels, not points

    # ---- content

    def _render(self):
        state = self.state
        if state.phase in hud.PHASES:
            self._destroy_card()
            self._render_hud(state)
        elif state.phase == "idle":
            self._destroy_card()
            self._close_hud()
        else:
            self._close_hud()
            compact = state.phase in PILL_WIDTHS
            # While selecting, the foreground window is the crosshair sheet across every monitor.
            bounds = pointer_monitor() if state.phase == "selecting" else active_monitor()
            key = (state.phase if compact else "card", bounds.scale_x)
            if key != self.card_key:
                self._destroy_card()
                self._build_card(key, bounds, compact)
            self.status.configure(text=state.phase.replace("_", " ").upper())
            if not compact:
                self._update_response(state.dialogue or "Preparing screen analysis…")
                self._update_evidence(state)
            self._position(bounds)
        if state.painted:
            self.root.update_idletasks()
            try:
                ctypes.windll.dwmapi.DwmFlush()
            except (AttributeError, OSError):
                pass
            state.painted.set()

    def _build_card(self, key, bounds, compact):
        self.card_key, self.scale, self.bounds = key, bounds.scale_x, bounds
        card = self.card = tk.Toplevel(self.root)
        card.withdraw()
        card.overrideredirect(True)
        card.attributes("-topmost", True)
        card.update_idletasks()
        self.hwnd = int(card.wm_frame(), 16)
        glass = glass_supported() and _apply_glass(self.hwnd)
        surface = self.surface = GLASS_SURFACE if glass else SOLID_SURFACE
        card.configure(bg=surface)
        if not glass:
            card.attributes("-alpha", SOLID_ALPHA)
            if sys.getwindowsversion().build < 22000:
                card.configure(highlightthickness=1, highlightbackground=HAIRLINE,
                               highlightcolor=HAIRLINE)
        _round_corners(self.hwnd)

        header = self.header = tk.Frame(card, bg=surface, height=self._px(HEADER_HEIGHT))
        header.pack(fill="x")
        header.pack_propagate(False)
        self.eyes = tk.Label(header, bg=surface, bd=0)
        self.eyes.place(x=self._px(PAD), rely=0.5, anchor="w")
        self.status = tk.Label(header, fg=GLASS_ACCENT if glass else ACCENT, bg=surface, bd=0,
                               font=self._font(12, "bold", family=LABEL_FONT))
        self.status.pack(side="left", padx=(self._px(PAD + EYES[0] + 10), 0))
        if compact:
            tk.Label(header, text=PILL_HINTS.get(key[0], ""), fg=TEXT, bg=surface, bd=0,
                     font=self._font(13, family=LABEL_FONT)).pack(side="left", padx=self._px(12))
            self._click_through()
            return

        card.bind("<Escape>", lambda _event: self._close_from_ui())
        card.bind("<Button-1>", lambda _event: card.focus_force())
        self._button(header, "✕", self._close_from_ui, 12).pack(side="right", padx=self._px(8))

        self.evidence = tk.Frame(card, bg=surface)
        tk.Frame(self.evidence, bg=HAIRLINE, height=1).pack(fill="x", padx=self._px(PAD))
        self.evidence_toggle = self._button(self.evidence, "", self._toggle_evidence, 11)
        self.evidence_toggle.pack(anchor="w", padx=self._px(PAD - 6), pady=self._px(4))
        self.thumbs = tk.Frame(self.evidence, bg=surface)

        body = self.body = tk.Frame(card, bg=surface)
        body.pack(fill="both", expand=True, padx=(self._px(PAD), self._px(5)),
                  pady=(0, self._px(10)))
        self.scroll = tk.Frame(body, bg=surface, width=self._px(5))
        self.scroll.pack(side="right", fill="y")
        self.scroll_thumb = tk.Frame(self.scroll, bg="#56707f", cursor="arrow")
        self.scroll_thumb.bind("<B1-Motion>", self._drag_scroll)
        self.dialogue = tk.Text(
            body, height=1, width=1, wrap="word", relief="flat", bd=0, highlightthickness=0,
            bg=surface, fg=TEXT, selectbackground=SELECTION, selectforeground="#ffffff",
            font=self._font(14), padx=0, pady=0, cursor="arrow",
            spacing2=self._px(2), spacing3=self._px(2), yscrollcommand=self._scrolled,
        )
        self.dialogue.tag_configure("earlier", foreground=MUTED)
        self.dialogue.configure(state="disabled")
        self.dialogue.pack(side="left", fill="both", expand=True)
        # Text only wraps, and so can only be measured, in a mapped window.
        card.geometry("+-32000+-32000")
        card.deiconify()

    def _button(self, parent, text, command, size):
        return tk.Button(
            parent, text=text, command=command, relief="flat", bd=0, highlightthickness=0,
            bg=self.surface, fg=MUTED, activebackground="#2b4556", activeforeground=TEXT,
            padx=self._px(6), pady=self._px(2), font=self._font(size),
        )

    def _click_through(self):
        """The pill only reports status, so clicks and drags reach whatever is under it."""
        import win32con
        import win32gui

        style = win32gui.GetWindowLong(self.hwnd, win32con.GWL_EXSTYLE)
        win32gui.SetWindowLong(
            self.hwnd, win32con.GWL_EXSTYLE,
            style | win32con.WS_EX_LAYERED | win32con.WS_EX_TRANSPARENT | win32con.WS_EX_NOACTIVATE)
        alpha = 255 if self.surface == GLASS_SURFACE else round(SOLID_ALPHA * 255)
        win32gui.SetLayeredWindowAttributes(self.hwnd, 0, alpha, win32con.LWA_ALPHA)

    def _update_response(self, text):
        """Show the conversation with the newest part bright and scrolled to its start."""
        if text == self.shown_text:
            return
        shown, self.shown_text = self.shown_text, text
        earlier = len(shown) + 2 if shown and text.startswith(shown + "\n\n") else 0
        self.dialogue.configure(state="normal")
        self.dialogue.delete("1.0", "end")
        self.dialogue.insert("end", text[:earlier], "earlier")
        self.dialogue.insert("end", text[earlier:])
        self.dialogue.mark_set("newest", f"1.0+{earlier}c")
        self.dialogue.mark_gravity("newest", "left")
        self.dialogue.configure(state="disabled")

    def _update_evidence(self, state):
        for child in self.thumbs.winfo_children():
            child.destroy()
        self.evidence_images = []
        for label, path in (("Full screen", state.whole_path),
                            ("Selected area", state.selection_path)):
            photo = self._thumbnail(path)
            if photo is None:
                continue
            self.evidence_images.append(photo)
            cell = tk.Frame(self.thumbs, bg=self.surface)
            cell.pack(side="left", anchor="s", padx=(0, self._px(12)))
            tk.Label(cell, image=photo, bg=HAIRLINE, bd=0, padx=1, pady=1).pack(anchor="w")
            tk.Label(cell, text=label, fg=MUTED, bg=self.surface, bd=0,
                     font=self._font(12, family=LABEL_FONT)).pack(anchor="w", pady=(self._px(3), 0))
        self._show_evidence()

    def _show_evidence(self):
        if not self.evidence_images:
            self.evidence.pack_forget()
            return
        self.evidence.pack(side="bottom", fill="x", before=self.body)
        self.evidence_toggle.configure(text="Evidence  " + ("▾" if self.evidence_open else "▸"))
        if self.evidence_open:
            self.thumbs.pack(anchor="w", padx=self._px(PAD), pady=(0, self._px(12)))
        else:
            self.thumbs.pack_forget()

    def _thumbnail(self, raw_path):
        if not raw_path:
            return None
        try:
            with Image.open(Path(raw_path)) as source:
                image = source.convert("RGB")
        except OSError:  # bundles expire; the card outlives them
            return None
        image.thumbnail((self._px(THUMB[0]), self._px(THUMB[1])), Image.Resampling.LANCZOS)
        if self.surface == GLASS_SURFACE:
            # The glass adds its own light to what is drawn on it; leave room or whites clip.
            image = image.point(lambda value: round(value * 0.74))
        return ImageTk.PhotoImage(image, master=self.root)

    def _toggle_evidence(self):
        self.evidence_open = not self.evidence_open
        self._show_evidence()
        self._position(active_monitor())

    def _scrolled(self, first, last):
        first, last = float(first), float(last)
        if last - first >= 0.999:
            self.scroll_thumb.place_forget()
        else:
            self.scroll_thumb.place(relx=0, rely=first, relwidth=1, relheight=last - first)

    def _drag_scroll(self, event):
        height = max(1, self.scroll.winfo_height())
        offset = event.y_root - self.scroll.winfo_rooty() - self.scroll_thumb.winfo_height() / 2
        self.dialogue.yview_moveto(offset / height)

    def _close_from_ui(self):
        from . import screenoverlay
        screenoverlay.close()

    # ---- placement and motion

    def _position(self, bounds):
        compact = self.dialogue is None
        avoid = self.state.selection_bounds

        def place(content_height=None):
            (x, y, width, height), _eyes = overlay_layout(
                bounds, not compact, content_height, avoid,
                PILL_WIDTHS.get(self.state.phase, CARD_WIDTH))
            self.card.geometry(f"{width}x{height}+{x}+{y}")
            self.card.update_idletasks()

        place()
        if not compact:
            # Text wraps to the real width first, then the card shrinks to what it needs.
            text = self.dialogue.tk.call(
                self.dialogue, "count", "-update", "-ypixels", "1.0", "end")
            evidence = self.evidence.winfo_reqheight() if self.evidence_images else 0
            place(self.header.winfo_reqheight() + int(text) + self._px(12) + evidence)
            self.dialogue.yview("newest")
        self._animate()
        if compact:
            self.card.deiconify()

    # ---- the activity card (HUD)

    def _render_hud(self, state):
        if state.hidden:   # Winston is about to take a screenshot
            if self.hud:
                self.hud.hide()
            return
        view = hud.view_of(state)
        if self.hud is None or (self.view and view.started != self.view.started):
            # A new task or a new thing said: it opens on the monitor he is working on.
            bounds = active_monitor()
            if self.hud is None:
                self.hud = HudWindow(self.root)
                self.shown_at = None
            if self.painter is None or self.painter.scale != bounds.scale_x:
                self.painter = hud.Hud(bounds.scale_x)
            self.hud_bounds = bounds
        self.view = view
        delay = FADE_AFTER.get(state.phase)
        self.fade_at = time.time() + delay if delay else None   # anything new brings it back to full
        self._draw_hud(time.time())

    def _eyes_key(self, now):
        return (round(self._openness(now), 2), *(round(axis, 2) for eye in self.hud_gaze for axis in eye))

    def _draw_hud(self, now):
        self.eyes_drawn_hud = self._eyes_key(now)
        image = self.painter.frame(self.view, now, self.hud_gaze, self.eyes_drawn_hud[0])
        self.hud_size = image.size
        alpha = 1.0
        if self.shown_at is None:
            self.shown_at = now
        alpha = min(alpha, (now - self.shown_at) / APPEAR_SECONDS)
        if self.fade_at is not None and now > self.fade_at:
            alpha = min(alpha, 1 - (now - self.fade_at) / FADE_SECONDS)
        position = corner_position(self.hud_bounds, image.size, self.corner)
        self.hud.draw(image, position, max(0.02, alpha))
        self.drawn_at = now

    def _openness(self, now):
        if now >= self.next_blink + BLINK_SECONDS:
            self.next_blink = now + random.uniform(4.5, 7.5)
        blink = (now - self.next_blink) / BLINK_SECONDS
        return 1 - math.sin(math.pi * blink) if 0 <= blink <= 1 else 1.0

    def _animate_hud(self):
        """Keep away from the pointer, listen for Esc twice, turn the rings, and fade when finished."""
        if self.hud is None or self.view is None or not self.hud.visible:
            return
        import win32api
        import win32con

        try:
            pointer = win32api.GetCursorPos()
        except win32api.error:  # the lock screen and UAC own the pointer
            return
        now = time.time()
        if self.fade_at is not None and now >= self.fade_at + FADE_SECONDS:
            self._close_hud()
            self.corner = "top_left"   # the next card starts back on the left
            return

        if win32api.GetAsyncKeyState(win32con.VK_LBUTTON) < 0:
            self.hud_anchor = self.hud_anchor or pointer
        else:
            self.hud_anchor = None
        scale = self.hud_bounds.scale_x
        area = drag_area(self.hud_anchor, pointer, scale)
        moved = False
        if _overlaps(self.hud.rect, area) and now - self.moved_at >= DODGE_PAUSE:
            corner = dodge_corner(self.hud_bounds, self.corner, area, self.hud_size)
            if corner != self.corner:
                self.corner, self.moved_at, moved = corner, now, True

        down = win32api.GetAsyncKeyState(win32con.VK_ESCAPE) < 0
        if down and not self.esc_down and self.view.phase in hud.ACTIVE and self.escape.press(now):
            from . import screenoverlay
            screenoverlay.request_stop("esc")
        self.esc_down = down

        eyes, looking = self.painter.eyes_at(self.view), False
        if eyes:   # the notice card's eyes follow the pointer; redrawn only when they move or blink
            left, top = self.hud.rect[0] + eyes[0], self.hud.rect[1] + eyes[1]
            for index, offset in enumerate((8, 26)):
                target = gaze_target((left + offset * scale, top + 8 * scale), pointer, scale)
                self.hud_gaze[index] = tuple(
                    now_at + (goal - now_at) * 0.16 for now_at, goal in zip(self.hud_gaze[index], target))
            looking = self._eyes_key(now) != self.eyes_drawn_hud
        animated = (self.view.running or looking or now - self.shown_at < APPEAR_SECONDS + 0.05
                    or (self.fade_at is not None and now >= self.fade_at))
        if moved or (animated and now - self.drawn_at >= FRAME_SECONDS):
            self._draw_hud(now)

    def _close_hud(self):
        if self.hud:
            self.hud.destroy()
        self._forget_hud()

    def _animate(self):
        if not self.card:
            return
        import win32api
        import win32gui

        try:
            pointer = win32api.GetCursorPos()
        except win32api.error:  # the lock screen and UAC own the pointer
            return
        now = time.time()
        if now >= self.next_blink + BLINK_SECONDS:
            self.next_blink = now + random.uniform(4.5, 7.5)
        blink = (now - self.next_blink) / BLINK_SECONDS
        openness = 1 - math.sin(math.pi * blink) if 0 <= blink <= 1 else 1.0

        size = tuple(self._px(side) for side in EYES)
        left, top = self.eyes.winfo_rootx(), self.eyes.winfo_rooty()
        for index, center in enumerate((size[1] / 2, size[0] - size[1] / 2)):
            target = gaze_target((left + center, top + size[1] / 2), pointer, self.scale)
            self.gaze[index] = tuple(
                now_at + (goal - now_at) * 0.16 for now_at, goal in zip(self.gaze[index], target))
        drawn = (round(openness, 2), *(round(axis, 2) for eye in self.gaze for axis in eye))
        if drawn != self.eyes_drawn:
            self.eyes_drawn = drawn
            image = draw_eyes(size, self.gaze, openness, self.surface)
            if self.eyes_photo is None:
                self.eyes_photo = ImageTk.PhotoImage(image, master=self.root)
                self.eyes.configure(image=self.eyes_photo)
            else:
                self.eyes_photo.paste(image)
        if self.state.phase == "selecting":
            self._clear_the_drag(pointer)
            # The crosshair sheet is topmost too and may open after the pill.
            win32gui.SetWindowPos(self.hwnd, -1, 0, 0, 0, 0, 0x0013)  # no size, move or activate

    def _clear_the_drag(self, pointer):
        """Move the pill to a free corner when the pointer or the dragged box comes near it."""
        import win32api
        import win32con

        if win32api.GetAsyncKeyState(win32con.VK_LBUTTON) < 0:
            self.drag_anchor = self.drag_anchor or pointer
        else:
            self.drag_anchor = None
        area = drag_area(self.drag_anchor, pointer, self.scale)
        x, y = self.card.winfo_rootx(), self.card.winfo_rooty()
        if _overlaps((x, y, x + self.card.winfo_width(), y + self.card.winfo_height()), area):
            (x, y, width, height), _eyes = overlay_layout(
                self.bounds, False, avoid=area, pill_width=PILL_WIDTHS["selecting"])
            self.card.geometry(f"{width}x{height}+{x}+{y}")

    def _destroy_card(self):
        if self.card:
            self.card.destroy()
        self._forget_card()


def run_overlay(events):
    OverlayRenderer(events).run()


def start_overlay(events):
    thread = threading.Thread(
        target=run_overlay, args=(events,), name="winston-screen-overlay", daemon=True
    )
    thread.start()
    return thread
