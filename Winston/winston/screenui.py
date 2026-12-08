"""Native renderer for Winston's screen overlay: one small glass card, top-left.

The card has two forms. While selecting or watching it is a click-through status pill (eyes and a
label). Otherwise it is the dialogue card: status header, response, collapsible evidence.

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
        self._forget_card()

    def _forget_card(self):
        self.card = None
        self.card_key = None
        self.eyes = self.eyes_photo = self.eyes_drawn = None
        self.dialogue = None
        self.evidence = None
        self.evidence_images = []
        self.shown_text = ""
        self.drag_anchor = None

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
                    self.state = self.events.get_nowait()
                    changed = True
            except queue.Empty:
                pass
            if changed:
                self._render()
            self._animate()
        finally:
            self.root.after(16, self._poll)

    def _px(self, value) -> int:
        return round(value * self.scale)

    def _font(self, size, *style, family="Segoe UI"):
        return (family, -self._px(size), *style)  # negative: pixels, not points

    # ---- content

    def _render(self):
        state = self.state
        if state.phase == "idle":
            self._destroy_card()
        else:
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
        earlier = len(self.shown_text) + 2 if (
            self.shown_text and text.startswith(self.shown_text + "\n\n")) else 0
        self.shown_text = text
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
