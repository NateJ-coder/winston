"""When a setting stops a request Winston names it and says where it is; "open that setting" opens it. And the desk microphones' card."""
from __future__ import annotations

import os
import sys
import tempfile
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

os.environ["WINSTON_HOME"] = tempfile.mkdtemp(prefix="winston-settings-help-")
ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "Winston"))

import unseen  # noqa: E402,F401 - nothing here is drawn on the real screen
from winston import commands, preferences, settingshelp, winutil  # noqa: E402
from winston.config import Config  # noqa: E402
from winston.jobs import writemail  # noqa: E402
from winston.server import App  # noqa: E402
from winston.worker import Worker  # noqa: E402

PAGE = (ROOT / "Winston" / "winston" / "ui" / "index.html").read_text(encoding="utf-8")
SCRIPT = (ROOT / "Winston" / "winston" / "ui" / "app.js").read_text(encoding="utf-8")


def make_app():
    cfg = Config()
    cfg.set("welcome_complete", True)
    app = App(cfg, Worker(cfg))
    app.server = SimpleNamespace(server_address=("127.0.0.1", 4321))
    return app


class Naming(unittest.TestCase):
    def test_the_sentence_names_the_setting_as_settings_does_and_says_where(self):
        said = settingshelp.blocked("screen_look")
        self.assertEqual(said, "That’s switched off. It’s “Looking at your screen” in Settings, under “How you like things”. "
                               "Say or type “open that setting” at your PC and I’ll open it.")
        for key, (name, card, card_id) in settingshelp.SETTINGS.items():
            if key in preferences.BY_KEY:
                self.assertEqual(name, preferences.BY_KEY[key].name, "the same words as in Settings")
            if card_id:
                self.assertIn(f'<details class="card" id="{card_id}">', PAGE, key)
                self.assertIn(card, PAGE, key)

    def test_every_place_a_setting_stops_him_says_which(self):
        app = make_app()
        refused = app.action("show-me", {"question": "Where do I click to print?"})
        self.assertIn("“Looking at your screen” in Settings", refused["error"])
        self.assertEqual(app.blocked_setting, "likes")
        ctx = SimpleNamespace(simulated=False, w=SimpleNamespace(cfg=app.cfg, m365=None))
        self.assertIn("“Email and calendar”", writemail._cannot_send({"sending_mailbox": "x@example.invalid"}, ctx))
        preferences.change(app, "help_send", "off", "in a test")
        self.assertIn("It’s “Sending email” in Settings, under “How you like things”", writemail._cannot_send({"sending_mailbox": "x"}, ctx))
        from winston.jobs import reading
        self.assertIn("open that setting", reading.TICK_MAIL)
        from winston import desktop, showme
        self.assertIn("settingshelp.blocked(\"screen_look\"", Path(desktop.__file__).read_text(encoding="utf-8"))
        self.assertIn("settingshelp.blocked(\"screen_look\")", Path(showme.__file__).read_text(encoding="utf-8"))

    def test_open_that_setting_opens_it_and_switches_nothing(self):
        for line in ("open that setting", "Yes, open that setting", "show me the setting", "open settings", "please open the setting for me"):
            self.assertEqual((commands.parse(line) or [None])[0], "setting", line)
        for line in ("open the levy file", "setting", "open that"):
            self.assertNotEqual((commands.parse(line) or [None])[0], "setting", line)
        app = make_app()
        before = app.cfg.get("screen_analysis_enabled", False)
        settingshelp.blocked("screen_look", app)
        opened = []
        with patch.object(winutil, "launch_window", opened.append), patch.object(commands.screenoverlay, "mic", lambda *a, **k: True):
            self.assertEqual(commands.run(app, "setting"), "Settings is open on that setting")
            app.blocked_setting = ""
            commands.run(app, "setting")
            app.show_setting("../evil")
        self.assertEqual(opened, [f"http://127.0.0.1:4321/#t={app.token}&open=likes", f"http://127.0.0.1:4321/#t={app.token}", f"http://127.0.0.1:4321/#t={app.token}"])
        self.assertEqual(app.cfg.get("screen_analysis_enabled", False), before, "he switches it on himself")
        self.assertIn('.get("open")', SCRIPT)


class DeskMicrophones(unittest.TestCase):
    def test_the_card_is_about_the_microphones_on_his_desk(self):
        card = PAGE[PAGE.index('id="micCard"'):PAGE.index('id="taps"')]
        self.assertIn("My microphones", card)
        self.assertIn("This PC’s own microphone isn’t used.", card)
        self.assertNotIn("data-microphone", PAGE, "the choice of a PC microphone is gone from Settings")
        app = make_app()
        asked = []
        for state, words in (("waiting", "Say “Winston”"), ("open", "I’m listening"), ("closed", "They’re off"), ("", "can’t reach my microphones")):
            with patch.object(app.worker, "desk_talk", lambda do, state=state: asked.append(do) or state):
                said = app.action("desk-microphones", {})
                self.assertEqual((said["reached"], said["state"]), (bool(state), state))
                self.assertIn(words, said["said"])
        with patch.object(app.worker, "desk_talk", lambda do: asked.append(do) or "open"):
            app.action("desk-microphones", {"do": "toggle"})
        self.assertEqual(asked[-1], "toggle")
        self.assertTrue(app.cfg.get("listening_available"))
        with self.assertRaises(ValueError):
            app.action("desk-microphones", {"do": "record"})
        for heard, words in (("clear", "heard you clearly"), ("unclear", "not clearly enough"), ("nothing", "heard nothing"), ("old", "needs its update"), ("", "can’t reach")):
            with patch.object(app.worker, "desk_hear", lambda heard=heard: heard):
                self.assertIn(words, app.action("desk-microphones", {"do": "hear"})["said"])
        from winston import commands
        typed = []
        with patch.object(app.worker, "desk_type", lambda text: typed.append(text) or True):
            said = commands.say(app, "what did the trustees say about the gate motor?")
        self.assertEqual((said["handled"], typed), (True, ["what did the trustees say about the gate motor?"]), "the Ask box hands what it has no command for to the conversation")
        self.assertFalse(commands.say(app, "what did the trustees say about the gate motor?")["handled"], "and says so plainly when the desk unit can't be reached")
        self.assertIn("Practice only", app.action("nate-number", {"number": "082 123 4567"})["message"])
        with patch.dict(app.cfg._data, {"mode": "pi"}):
            with patch.object(app.worker, "desk_type", lambda text: typed.append(text) or True):
                self.assertTrue(app.action("ask-desk", {"text": "what is on tomorrow?"})["handled"])
                self.assertFalse(app.action("ask-desk", {"text": "x" * 601})["handled"])
            self.assertFalse(app.action("ask-desk", {"text": "what is on tomorrow?"})["handled"])
            self.assertEqual(typed[-1], "what is on tomorrow?")
            sent = []
            desk = SimpleNamespace(simulated=False, request=lambda msg, timeout=10: sent.append(msg) or {"ok": True})
            with patch.object(app.worker, "transport", desk), patch.object(app.cfg, "set", lambda key, value: sent.append((key, value))):
                self.assertIn("doesn’t look like", app.action("nate-number", {"number": "call me"})["error"])
                self.assertIn("Saved", app.action("nate-number", {"number": "082 123 4567"})["message"])
            self.assertEqual(sent[0], {"op": "maintainer_number", "number": "+27821234567"})
            self.assertIn(("nate_alert_number", "+27821234567"), sent)
        replies = [{"ok": True, "available": True, "now": 100.0}, {"ok": True, "heard": {"at": 90.0, "clear": True}}, {"ok": True, "heard": {"at": 104.0, "clear": False}}]
        line = SimpleNamespace(simulated=False, request=lambda msg, timeout=8: replies.pop(0))
        with patch.object(app.worker, "transport", line), patch.dict(app.worker.state, {"code": "connected"}):
            self.assertEqual(app.worker.desk_hear(pause=lambda s: None), "unclear", "a line heard before the test began doesn't count")
        line.request = lambda msg, timeout=8: {"ok": False, "error": "unknown request"}
        with patch.object(app.worker, "transport", line), patch.dict(app.worker.state, {"code": "connected"}):
            self.assertEqual(app.worker.desk_hear(pause=lambda s: None), "old")

    def test_a_meeting_question_is_at_the_top_and_goes_away_by_itself(self):
        taps = PAGE[PAGE.index('id="taps"'):PAGE.index('id="typed"')]
        self.assertNotIn("meetingActions", taps)
        self.assertLess(PAGE.index('id="meetingActions"'), PAGE.index('<details class="card" id="microsoft">'))
        self.assertNotIn('$("taps").open = true', SCRIPT)
        app = make_app()
        app.cfg.set("meeting_prompt_pending", True)
        app.cfg.set("meeting_prompt_at", time.time())
        self.assertTrue(app.meeting_question())
        app.cfg.set("meeting_prompt_at", time.time() - 61)
        self.assertFalse(app.meeting_question())
        self.assertFalse(app.cfg.get("meeting_prompt_pending"), "a question nobody answered is dropped")
        app.cfg.set("meeting_prompt_pending", True)
        app.cfg.set("meeting_prompt_at", 0)
        self.assertFalse(app.status()["touch"]["meeting_prompt_pending"], "one left over from another day never shows")


if __name__ == "__main__":
    unittest.main(verbosity=1)
