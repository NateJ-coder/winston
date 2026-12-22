"""System-tray icon: open, pause/resume, quit. Reflects the connection state."""
from __future__ import annotations

import threading
import time

import pystray
from PIL import Image, ImageDraw, ImageFont

from . import winutil

COLOURS = {
    "connected": (113, 145, 108), "connecting": (169, 121, 62), "reconnecting": (196, 140, 50),
    "paused": (150, 140, 130), "identity_changed": (185, 80, 60), "auth_failed": (185, 80, 60),
    "not_setup": (150, 140, 130), "starting": (169, 121, 62), "stopping": (150, 140, 130),
}


def make_icon(code: str) -> Image.Image:
    size = 64
    im = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    d.rounded_rectangle((2, 2, 61, 61), radius=14, fill=(57, 39, 31), outline=(173, 141, 101), width=3)
    try:
        font = ImageFont.truetype("georgia.ttf", 40)
    except OSError:
        font = ImageFont.load_default()
    d.text((32, 31), "W", fill=(248, 239, 228), font=font, anchor="mm")
    c = COLOURS.get(code, (150, 140, 130))
    d.ellipse((40, 40, 62, 62), fill=c, outline=(248, 239, 228), width=3)
    return im


class Tray:
    def __init__(self, app):
        self.app = app
        self.code = None
        menu = pystray.Menu(
            pystray.MenuItem("Open Winston", lambda: app.show_window(), default=True),
            pystray.MenuItem(lambda _: "Resume" if app.cfg.get("paused") else "Pause", self._toggle_pause),
            pystray.MenuItem(lambda _: "Let me talk again" if self._quiet() else "Be quiet for now", lambda: self._command("quiet_toggle")),
            pystray.MenuItem("Type to Winston", lambda: self._command("bar")),
            pystray.MenuItem("Mute Winston", self._toggle_mute,
                             checked=lambda _: bool(app.cfg.get("winston_muted", False))),
            pystray.Menu.SEPARATOR,
            pystray.MenuItem("Quit Winston…", self._quit),
        )
        self.icon = pystray.Icon("Winston", make_icon("starting"), "Winston", menu)

    def _toggle_pause(self):
        if self.app.cfg.get("paused"):
            self.app.worker.resume()
        else:
            self.app.worker.pause()

    def _quiet(self):
        from . import quiet
        return quiet.reason(self.app.cfg) in ("asked", "muted")

    def _command(self, name):
        from . import commands
        threading.Thread(target=commands.run, args=(self.app, name), name="winston-tray-command", daemon=True).start()

    def _toggle_mute(self):
        self.app.action("mute", {"muted": not self.app.cfg.get("winston_muted", False)})

    def _quit(self):
        if winutil.message_box("Quit Winston?\n\nThe worker will stop and no jobs will run on this PC "
                               "until Winston is opened again.", yes_no=True):
            self.app.quit_requested.set()

    def _refresh_loop(self):
        while True:
            st = self.app.worker.status()
            if st["code"] != self.code:
                self.code = st["code"]
                self.icon.icon = make_icon(self.code)
            tip = "Winston — " + st["label"]
            if st.get("simulated"):
                tip += " (demo)"
            self.icon.title = tip[:120]
            self.icon.update_menu()
            time.sleep(1)

    def run(self, on_ready):
        def setup(icon):
            icon.visible = True
            threading.Thread(target=self._refresh_loop, daemon=True).start()
            on_ready()
        self.icon.run(setup=setup)

    def stop(self):
        self.icon.stop()

    def notify(self, message: str, title="Winston"):
        self.icon.notify(message, title)
