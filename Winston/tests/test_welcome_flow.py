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
sys.path.insert(0, str(Path(__file__).resolve().parent))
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

        # Everything he chose must still be there after Welcome closes and the app starts again: read back from the file, not from memory.
        from winston import preferences
        words = "  I start at seven.\r\n\r\n\r\n\r\nTell me about arrears first.   Never phone a trustee after six.  "
        app.action("welcome-progress", {"stage": "about", "settings": {"about": words, "name": "Craige"}})
        halfway = App(Config(), Worker()).action("welcome-progress", {})
        check("his own words are kept the moment he leaves that step, tidied",
              halfway["stage"] == "about" and halfway["settings"]["about"] == "I start at seven.\n\nTell me about arrears first. Never phone a trustee after six.")
        chosen = {"name": "Craige", "about": words, "personality": {"id": "brief"}, "voice": {"id": "dry", "library": ""},
                  "choices": {"camera": "enrolled", "voiceId": "enrolled", "microsoft365": "connected"}}
        app.action("welcome-finish", {"settings": chosen})
        del app
        again = Config()                                   # a new start: nothing but what is on disk
        later = App(again, Worker())
        state = later.action("welcome-progress", {})
        kept = state["settings"]
        check("after closing and starting again Welcome is finished and stays closed",
              state["complete"] and again.get("welcome_complete") is True)
        check("after closing and starting again every choice is as he left it",
              kept["name"] == "Craige" and kept["personality"]["id"] == "brief" and kept["voice"]["id"] == "dry"
              and kept["choices"] == chosen["choices"] and kept["about"] == halfway["settings"]["about"]
              and again.get("touch_shortcuts")["two"] == "open_today" and again.get("idle_minutes") == 20)
        check("and Winston uses them: his name, manner and voice, and his own words in what Claude is told",
              preferences.get(again, "name") == "Craige" and preferences.get(again, "manner") == "brief" and preferences.get(again, "voice") == "dry"
              and "<<I start at seven." in preferences.manner_note(again) and preferences.BASE in preferences.manner_note(again)
              and preferences.for_pi(later)["about"] == kept["about"])
        check("words that are not text, or far too long, never get in",
              preferences.clean_about({"x": 1}) == "" and len(preferences.clean_about("a" * 5000)) == preferences.ABOUT_MOST
              and "about_note" and preferences.about_note("") == "")
        later.action("welcome-settings", {"settings": {"about": "  Call me CJ.  "}})
        check("he can change his words in Settings, and nothing else moves",
              Config().get("welcome_settings")["about"] == "Call me CJ." and Config().get("welcome_complete") is True
              and Config().get("welcome_settings")["personality"]["id"] == "brief" and Config().get("touch_shortcuts")["two"] == "open_today")
        # His signature: kept locked on this PC, still there after a restart, and gone when he deletes it.
        import base64
        from winston import signature
        png = "data:image/png;base64," + base64.b64encode(signature.PNG + b"\0" * 600).decode()
        locker = dict(lock=lambda data: bytes(b ^ 0x5A for b in data), unlock=lambda data: bytes(b ^ 0x5A for b in data))
        later.signature = signature.Signature(**locker)
        check("a signature that isn't a picture is refused", "error" in later.action("signature-save", {"picture": "data:text/html;base64,AAAA"})
              and "error" in later.action("signature-save", {}) and not later.signature.saved())
        check("his signature is saved locked, and never as the picture itself",
              later.action("signature-save", {"picture": png})["saved"] is True and signature.PNG not in later.signature.file.read_bytes()
              and later.signature.file.parent == Path(os.environ["WINSTON_HOME"]) / "signature")
        fresh = App(Config(), Worker())
        fresh.signature = signature.Signature(**locker)
        check("after closing and starting again the signature is still saved", fresh.signature.status()["saved"] is True)
        # Signing a PDF through the page: only the file he picked, only after his fingerprint, on a copy, and written down.
        import test_signdoc
        from winston import signdoc
        fresh.action("signature-save", {"picture": "data:image/png;base64," + base64.b64encode(test_signdoc.squiggle()).decode()})
        asked = test_signdoc.Hello()
        fresh.signer = signdoc.Signer(fresh.signature, asked)
        paper = test_signdoc.pdf(home / "Minutes.pdf")
        check("the page can't sign anything before he has chosen a document",
              "error" in fresh.action("sign-place", {"page": 0, "x": .5, "y": .5, "wide": .28}) and "error" in fresh.action("sign-page", {"page": 0}) and not asked.asked)
        with patch.dict(os.environ, {"WINSTON_TEST_API": "1"}):
            chosen = fresh.action("sign-choose", {"path": str(paper)})
        check("he chooses the document and sees the page", chosen.get("pages") == 2 and chosen.get("ink") == "" and chosen.get("saved") is True
              and fresh.action("sign-page", {"page": 1}).get("picture", "").startswith("data:image/png;base64,"))
        check("without the test switch the page can never name a file itself",
              fresh.action("sign-place", {"path": str(home / "Other.pdf"), "page": 0, "x": .5, "y": .5, "wide": .28}).get("name") == "Minutes (signed).pdf")
        check("his fingerprint was asked for that one use, the copy sits beside the original, and the use is written down without the signature",
              asked.asked == [("Winston wants to use your signature: sign Minutes.pdf", True)] and (home / "Minutes (signed).pdf").is_file()
              and [use["document"] for use in fresh.action("sign-uses", {})["uses"]] == ["Minutes.pdf"] and "Signed a copy" in fresh.worker.events[-1])
        asked.says = "I didn't get your fingerprint, so I haven't started."
        check("no fingerprint, no copy", "error" in fresh.action("sign-place", {"page": 0, "x": .5, "y": .5, "wide": .28}) and not (home / "Minutes (signed 2).pdf").exists())
        with patch.dict(os.environ, {"WINSTON_TEST_API": "1"}):
            will = fresh.action("sign-choose", {"path": str(test_signdoc.pdf(home / "Last will.pdf", "This is the last will and testament of"))})
        check("a will is refused and never reaches his fingerprint", will.get("ink") == "a will" and "needs your pen" in fresh.action("sign-place", {"page": 0, "x": .5, "y": .5, "wide": .28}).get("error", "")
              and len(asked.asked) == 2)

        class Finger:
            def __init__(self, there, answer):
                self.there, self.answer, self.asked = there, answer, []

            def ready(self):
                return self.there

            def confirm(self, message, always=False):
                self.asked.append((message, always))
                return self.answer
        yes, no, none = Finger(True, ""), Finger(True, "I didn't get your fingerprint"), Finger(False, "")
        check("it comes out only straight after his fingerprint", fresh.signature.release(yes, "the Azores minutes").startswith(signature.PNG)
              and yes.asked == [("Winston wants to use your signature: the Azores minutes", True)])
        refused = []
        for finger in (no, none):
            try:
                fresh.signature.release(finger, "x")
            except signature.SignatureProblem as problem:
                refused.append(str(problem))
        check("a refused fingerprint, or a PC without Windows Hello, keeps it locked", len(refused) == 2 and "Windows Hello isn't set up" in refused[1])
        check("nothing about the picture is written to the record", not any("iVBOR" in e or "base64" in e for e in later.worker.events) if hasattr(later, "worker") else True)
        if os.name == "nt":                                   # the real lock: Windows, for this account
            real = signature.Signature(folder=Path(os.environ["WINSTON_HOME"]) / "real-signature")
            real.save(png)
            locked = real.file.read_bytes()
            check("Windows really locks it, and unlocks it again for this account",
                  signature.PNG not in locked and len(locked) > 600 and real.unlock(locked) == base64.b64decode(png.split(",", 1)[1]))
            real.delete()
        check("he can delete it in Settings", fresh.action("signature-delete", {})["saved"] is False and not fresh.signature.file.exists())
        ui = (ROOT / "winston" / "ui" / "app.js").read_text(encoding="utf-8") + (ROOT / "winston" / "ui" / "index.html").read_text(encoding="utf-8")
        check("Settings has the box for his words", 'id="aboutWords"' in ui and '"welcome-settings", { settings: { about:' in ui)
        check("Settings shows the signature and can delete it", 'id="deleteSignature"' in ui and '"signature-delete"' in ui)
        app = later
        after = again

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
