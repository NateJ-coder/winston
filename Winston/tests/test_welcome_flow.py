"""First-run Welcome: progress is resumable, only Finish completes it, and the pages are served."""
from __future__ import annotations

import os
import re
import sys
import tempfile
import urllib.request
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
DESK = ROOT.parent / "desk"

from winston.config import Config  # noqa: E402
from winston.server import App  # noqa: E402

RESULTS = []


def check(name, ok, detail=""):
    RESULTS.append((name, bool(ok)))
    print(f"{'PASS' if ok else 'FAIL'} {name}" + (f" — {detail}" if detail else ""), flush=True)


class Worker:
    def __init__(self):
        self.events = []

    def event(self, text, *_):
        self.events.append(text)


def main():
    home = Path(tempfile.mkdtemp(prefix="winston-welcome-flow-"))
    with patch.dict(os.environ, {"WINSTON_HOME": str(home)}):
        cfg = Config()
        cfg.set("welcome_settings", {"name": "Craige", "wake": {"idleMinutes": 20, "briefingMorning": "08:30"}})
        cfg.set("touch_shortcuts", {"one": "none", "two": "screen", "three": "none", "hold": "none"})
        app = App(cfg, Worker())
        revision = cfg.get("camera_choice_revision")

        fresh = app.action("welcome-progress", {})
        check("a new Welcome starts at hello and is not complete",
              fresh["stage"] == "hello" and not fresh["complete"] and fresh["settings"]["name"] == "Craige")

        saved = app.action("welcome-progress", {"stage": "intro", "settings": {
            "personality": {"id": "friendly"}, "voice": {"id": "warm"},
            "taps": {"one": {"action": "talk"}}, "privacy": {"cameraChecks": True},
        }})
        check("Use these preferences saves progress without completing Welcome",
              saved["stage"] == "intro" and not saved["complete"] and not Config().get("welcome_complete"))
        check("progress never changes taps, camera consent or the camera revision",
              Config().get("touch_shortcuts")["one"] == "listen_toggle"
              and not Config().get("camera_checks_enabled")
              and Config().get("camera_choice_revision") == revision
              and "privacy" not in Config().get("welcome_settings"))
        check("unknown stages are refused",
              "error" in app.action("welcome-progress", {"stage": "camera-capture"}))

        app.action("welcome-progress", {"stage": "microsoft365", "settings": {"choices": {"camera": "skipped"}}})
        reopened = App(Config(), Worker()).action("welcome-progress", {})
        check("reopening resumes at the saved step with the choices so far",
              reopened["stage"] == "microsoft365"
              and reopened["settings"]["personality"]["id"] == "friendly"
              and reopened["settings"]["choices"]["camera"] == "skipped")

        done = app.action("welcome-finish", {"settings": {"choices": {"camera": "skipped"}}})
        after = Config()
        check("only Finish marks Welcome complete, keeping taps and desk preferences",
              done["complete"] and after.get("welcome_complete")
              and after.get("touch_shortcuts")["two"] == "open_today"
              and after.get("touch_shortcuts")["one"] == "listen_toggle"
              and after.get("idle_minutes") == 20
              and after.get("welcome_settings")["wake"]["briefingMorning"] == "08:30"
              and after.get("welcome_settings")["personality"]["id"] == "friendly")
        check("Finish keeps camera checks off when the face step was skipped",
              not after.get("camera_checks_enabled"))

        after.set("camera_checks_enabled", True)
        after.set("camera_pi_status", "enabled")
        after.set_root("private-root", "Documents", "C:\\Documents")
        before_restart = after.snapshot()
        restarted_app = App(after, Worker())
        refused = restarted_app.action("welcome-restart", {})
        check("Welcome restart requires an explicit confirmation",
              "error" in refused and Config().get("welcome_complete"))
        restarted = restarted_app.action("welcome-restart", {"confirm": True})
        restored = Config().snapshot()
        preserved_keys = ("welcome_settings", "camera_checks_enabled", "camera_pi_status",
                          "camera_choice_revision", "roots", "sender", "pi")
        check("restarting Welcome returns to hello and preserves preferences and connections",
              restarted["stage"] == "hello" and not restarted["complete"]
              and all(restored[key] == before_restart[key] for key in preserved_keys))

        hosted = App(after, Worker())
        port = hosted.serve()
        try:
            def get(path):
                with urllib.request.urlopen(f"http://127.0.0.1:{port}{path}", timeout=5) as response:
                    return response.read().decode("utf-8")
            welcome = get("/Welcome%20UI/welcome.html")
            taps = get("/Welcome%20UI/taps.html")
            script = get("/Welcome%20UI/welcome.js")
            setup = get("/index.html")
            check("the packaged Welcome page is the first-run flow, with the Microsoft 365 component",
                  "Welcome to Winston" in welcome and "welcome.js" in welcome and "m365.js" in welcome
                  and "data-m365-connect" in welcome and "data-m365-skip" in welcome)
            check("Setup stores its token before loading the Microsoft 365 component",
                  setup.index('src="app.js"') < setup.index('src="/Welcome%20UI/m365.js"')
                  and "data-m365-account" in setup and "data-m365-connect" in setup)
            check("Settings opens the page for choosing and trying the taps, and its scripts are there",
                  "taps.html" in get("/app.js") and "What should each tap do?" in taps and "Try your taps" in taps
                  and all(get("/Welcome%20UI/" + name) for name in re.findall(r'<script src="([\w-]+\.js)"', taps)))
            left = [name for name in ("personalise.html", "casing.js", "tools-list.js", "winston-bridge.js", "pi.webp") if (DESK / "Welcome UI" / name).exists()]
            check("the old personalising pages, the casing sketch and the old home screen are gone", not left and not (DESK / "Old UI").exists(), str(left))
            check("Welcome only marks completion through welcome-finish",
                  "welcome-finish" in get("/Welcome%20UI/welcome-runtime.js")
                  and "complete: true" not in script)
        finally:
            hosted.server.shutdown()

    failed = [name for name, ok in RESULTS if not ok]
    print(f"\n{len(RESULTS) - len(failed)}/{len(RESULTS)} passed")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
