"""The line he can type to Winston from any program. Ctrl+Alt+W opens it; Esc, Enter or a click elsewhere closes it.

It is the only thing Winston puts on the screen that takes the keyboard, and only because he asked for it. It runs on
the overlay's thread (screenui.py); what he typed runs aside, so the line never freezes.
"""
from __future__ import annotations

import queue
import threading
import tkinter as tk
from dataclasses import dataclass

from . import commands, hud, mailwords, screenoverlay
from .screencoord import active_monitor

WIDTH = 560
ROWS = 8


@dataclass(frozen=True)
class Bar:
    app: object


def rows_for(text: str) -> list[tuple[str, str]]:
    """The commands that fit what he has typed so far, as (word, what it does)."""
    typed = text.strip().casefold()
    shown = [(word, about) for _, word, about in commands.SHOWN]
    return shown[:ROWS] if not typed else [row for row in shown if row[0].casefold().startswith(typed)][:ROWS]


class BarWindow:
    def __init__(self, root, app, on_close):
        import win32gui
        from .screenui import COLOUR, _round_corners, keep_private

        self.app, self.on_close, self.closed = app, on_close, False
        self.colour, self.before = COLOUR, win32gui.GetForegroundWindow()
        self.rows, self.picked, self.answers = [], -1, queue.Queue()
        bounds = active_monitor()
        self.scale = scale = bounds.scale_x * hud.LOOK.size
        px = self.px = lambda value: round(value * scale)
        top = self.top = tk.Toplevel(root)
        top.withdraw()
        top.overrideredirect(True)
        top.attributes("-topmost", True)
        top.configure(bg=COLOUR["SURFACE"], highlightthickness=max(1, px(1)), highlightbackground=COLOUR["EDGE"], highlightcolor=COLOUR["EDGE"])
        top.update_idletasks()
        self.hwnd = int(top.wm_frame(), 16)
        keep_private(self.hwnd)
        _round_corners(self.hwnd)

        self.words = tk.StringVar(top)
        self.box = tk.Entry(top, textvariable=self.words, bg=COLOUR["SURFACE"], fg=COLOUR["IVORY"], insertbackground=COLOUR["IVORY"], relief="flat", bd=0,
                            highlightthickness=0, font=("Segoe UI", -px(23)), insertwidth=max(2, px(2)), selectbackground="#4c7189", selectforeground="#ffffff")
        self.hint = tk.Label(top, text="Tell Winston what to do", bg=COLOUR["SURFACE"], fg=COLOUR["SOFT"], bd=0, font=("Segoe UI", -px(23)))
        self.box.pack(fill="x", padx=px(22), pady=(px(16), px(14)))
        self.note = tk.Label(top, bg=COLOUR["SURFACE"], fg=COLOUR["AMBER"], bd=0, justify="left", anchor="w", font=("Segoe UI", -px(17)), wraplength=px(WIDTH - 44))
        self.list = tk.Frame(top, bg=COLOUR["SURFACE"])
        self.list.pack(fill="x", padx=px(10), pady=(0, px(12)))
        self.words.trace_add("write", lambda *_: self._typed())
        self.box.bind("<Return>", lambda _e: self.enter())
        self.box.bind("<Escape>", lambda _e: self.close())
        self.box.bind("<Down>", lambda _e: self._move(1))
        self.box.bind("<Up>", lambda _e: self._move(-1))
        self.hint.bind("<Button-1>", lambda _e: self.box.focus_force())
        self._typed()
        width = min(px(WIDTH), bounds.width - px(40))
        self.place = (width, bounds.left + (bounds.width - width) // 2, bounds.top + round(bounds.height * 0.22))
        self._fit()
        top.deiconify()
        top.lift()
        try:
            win32gui.SetForegroundWindow(self.hwnd)
        except win32gui.error:
            pass
        self.box.focus_force()
        # A program that is still taking the keyboard back must not close it straight away.
        top.after(300, lambda: self.closed or top.bind("<FocusOut>", self._left))

    def _fit(self):
        self.top.update_idletasks()
        width, x, y = self.place
        self.top.geometry(f"{width}x{self.top.winfo_reqheight()}+{x}+{y}")

    def _left(self, _event):
        self.top.after(50, lambda: self.closed or self.top.focus_get() is not None or self.close(back=False))

    def _typed(self):
        text = self.words.get()
        self.hint.place_forget() if text else self.hint.place(in_=self.box, x=self.px(2), y=0)
        self.note.pack_forget()
        self._show([(word, about, (lambda w=word: self.enter(w))) for word, about in rows_for(text)])

    def _show(self, rows):
        self.rows, self.picked = rows, -1
        for child in self.list.winfo_children():
            child.destroy()
        for index, (word, about, do) in enumerate(rows):
            row = tk.Frame(self.list, bg=self.colour["SURFACE"], cursor="hand2")
            name = tk.Label(row, text=word, bg=self.colour["SURFACE"], fg=self.colour["IVORY"], bd=0, font=("Segoe UI Semibold", -self.px(18)), width=8 if about else 0, anchor="w")
            name.pack(side="left", padx=(self.px(12), self.px(14)), pady=self.px(7))
            what = tk.Label(row, text=about, bg=self.colour["SURFACE"], fg=self.colour["SOFT"], bd=0, font=("Segoe UI", -self.px(17)), anchor="w")
            what.pack(side="left", fill="x")
            for part in (row, name, what):
                part.bind("<Button-1>", lambda _e, run=do: run())
                part.bind("<Enter>", lambda _e, i=index: self._pick(i))
            row.pack(fill="x")
        if hasattr(self, "place"):
            self._fit()

    def _pick(self, index):
        self.picked = index
        for at, row in enumerate(self.list.winfo_children()):
            shade = self.colour["TRACK"] if at == index else self.colour["SURFACE"]
            for part in (row, *row.winfo_children()):
                part.configure(bg=shade)

    def _move(self, step):
        if self.rows:
            self._pick((self.picked + step) % len(self.rows) if self.picked >= 0 else 0 if step > 0 else len(self.rows) - 1)
        return "break"

    def enter(self, line=None):
        if line is None and self.picked >= 0:
            return self.rows[self.picked][2]()
        line = (line or self.words.get()).strip()
        if not line:
            return
        rows = rows_for(line)
        if commands.parse(line) is None and len(rows) == 1:
            line = rows[0][0]                                   # "qui" is enough
        if line.casefold() in commands.STARTS:                  # he finishes the sentence himself
            self.words.set(commands.STARTS[line.casefold()])
            self.box.icursor("end")
            self.box.focus_force()
            return self._tell(mailwords.EXAMPLE, ok=True)
        if commands.parse(line) or commands.SHOW_ME.match(line):
            self.close()                                        # out of the way first: it may look at the screen
            threading.Thread(target=self._quickly, args=(line,), name="winston-command", daemon=True).start()
            return
        self._tell("One moment.")
        threading.Thread(target=lambda: self.answers.put(self._say(line)), name="winston-command", daemon=True).start()
        self._wait()

    def _say(self, line):
        try:
            return commands.say(self.app, line)
        except Exception as exc:
            self.app.worker.event(f"The command line failed: {type(exc).__name__}: {exc}", "warn")
            return {"said": "Something went wrong on my side. Please try it another way."}

    def _quickly(self, line):
        said = self._say(line)
        if said.get("command") == "show-me" and said.get("said"):
            screenoverlay.notice("", said["said"])

    def _wait(self):
        if self.closed:
            return
        try:
            answer = self.answers.get_nowait()
        except queue.Empty:
            self.top.after(60, self._wait)
            return
        said = answer.get("said") or "Done."
        choices = answer.get("choices") or []
        self._tell(said, ok=bool(answer.get("handled")))
        if choices:
            self._show([(c["label"], "", (lambda c=c: self._choose(c))) for c in choices])
        elif answer.get("undo"):
            self._show([("Undo", "Change it back", lambda: self.enter("undo that"))])
        elif answer.get("handled"):
            self._show([])
        self.box.selection_range(0, "end")

    def _choose(self, choice):
        from . import preferences
        try:
            preferences.change(self.app, choice["key"], choice["value"], "because you asked")
            said, ok = "Done. " + preferences._line(self.app, choice["key"]), True
        except ValueError as exc:
            said, ok = str(exc), False
        self._tell(said, ok=ok)
        self._show([("Undo", "Change it back", lambda: self.enter("undo that"))] if ok else [])

    def _tell(self, text, ok=False):
        self.note.configure(text=text, fg=self.colour["IVORY"] if ok else self.colour["AMBER"])
        self.note.pack(fill="x", padx=self.px(22), pady=(0, self.px(12)), before=self.list)
        self._fit()

    def close(self, back=True):
        if self.closed:
            return
        self.closed = True
        self.top.destroy()
        if back and self.before:
            import win32gui
            try:
                win32gui.SetForegroundWindow(self.before)
            except win32gui.error:
                pass
        self.on_close()
