"""Show me where: choosing the right button, what may be sent, and the dimmed screen. No real window is looked at."""
from __future__ import annotations

import json
import os
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

os.environ["WINSTON_HOME"] = tempfile.mkdtemp(prefix="winston-showme-")
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from PIL import Image  # noqa: E402

import unseen  # noqa: E402,F401 - nothing here is drawn on the real screen
from winston import browserai, hud, screenoverlay, screenui, showme  # noqa: E402
from winston.config import Config  # noqa: E402
from winston.server import App  # noqa: E402
from winston.worker import JOB_APPROVALS, JOB_KINDS, Worker  # noqa: E402

AREA = (100, 100, 1100, 900)


def thing(name, rect, kind="button", password=False, off=False):
    return {"name": name, "kind": kind, "rect": rect, "password": password, "off": off}


OUTLOOK = [thing("New mail", (110, 120, 200, 150)), thing("Reply", (300, 120, 360, 150)), thing("Reply all", (370, 120, 450, 150)),
           thing("Invoice from craige@example.co.za", (110, 300, 500, 340), "row")]
SIGN_IN = [thing("Address and search bar", (150, 105, 900, 130), "box to type in"), thing("Email", (300, 300, 600, 340), "box to type in"),
           thing("Password", (300, 380, 600, 420), "box to type in", password=True), thing("Sign in", (300, 440, 400, 480)),
           thing("Client 62001234567", (300, 600, 500, 620), "link")]


class Claude:
    def __init__(self, *replies):
        self.replies, self.sent = list(replies), []

    def __call__(self, key, payload):
        self.sent.append(payload)
        reply = self.replies.pop(0)
        return {"content": [{"type": "text", "text": reply if isinstance(reply, str) else json.dumps(reply)}]}

    def text(self, n=0):
        return self.sent[n]["messages"][0]["content"][-1]["text"]

    def pictures(self, n=0):
        return [c for c in self.sent[n]["messages"][0]["content"] if c["type"] == "image"]


def find(question, items, claude=None, words="", image=Image.new("RGB", (1000, 800)), **cfg):
    cfg = {"screen_ai_enabled": claude is not None, **cfg}
    with patch.object(browserai, "load_key", return_value="k" if claude else ""):
        return showme.find(question, cfg, image=image, items=items, area=AREA, words=words, call=claude)


class ChoosingTests(unittest.TestCase):
    def test_without_claude_it_uses_the_names(self):
        self.assertEqual(find("where do I click to reply?", OUTLOOK)["rect"], (300, 120, 360, 150))
        self.assertEqual(find("I can't log in here", SIGN_IN)["rect"], (300, 300, 600, 340), "not the browser's own address bar")
        self.assertEqual(find("I can't log in", SIGN_IN)["source"], showme.LOCAL)
        with self.assertRaises(showme.CantShow) as told:
            find("how do I change my signature", OUTLOOK)
        self.assertIn("Settings", str(told.exception))

    def test_claude_picks_from_the_list_so_the_box_is_exact(self):
        claude = Claude({"say": "Press Reply all.", "item": 3, "sure": True})
        found = find("answer everyone", OUTLOOK, claude)
        self.assertEqual((found["rect"], found["say"], found["source"]), ((370, 120, 450, 150), "Press Reply all.", showme.SENT))
        self.assertEqual((len(claude.sent), len(claude.pictures())), (1, 1))
        self.assertIn("2. button “Reply” at [200, 20, 260, 50]", claude.text())

    def test_a_password_box_means_no_picture_and_no_content(self):
        claude = Claude({"say": "Type your email here.", "item": 2, "sure": True})
        found = find("I can't log in", SIGN_IN, claude)
        self.assertEqual((found["rect"], found["source"]), ((300, 300, 600, 340), showme.SENT_NAMES))
        self.assertEqual(claude.pictures(), [])
        self.assertNotIn("62001234567", claude.text())

    def test_private_words_keep_the_picture_here(self):
        claude = Claude({"say": "Press Reply.", "item": 2, "sure": True})
        self.assertEqual(find("reply", OUTLOOK, claude, words="Your one-time pin is 4411")["rect"], (300, 120, 360, 150))
        self.assertEqual(claude.pictures(), [])
        self.assertNotIn("Invoice", claude.text())
        with self.assertRaises(showme.CantShow):
            find("reply", [], Claude(), words="CVV 123")

    def test_a_position_from_the_picture_is_scaled_and_snapped(self):
        big = Image.new("RGB", (3200, 1600))
        claude = Claude({"say": "Here.", "item": None, "box": [100, 10, 128, 24], "sure": True})
        self.assertEqual(find("reply", OUTLOOK, claude, image=big)["rect"], (300, 120, 360, 150))
        claude = Claude({"say": "Here.", "box": [400, 400, 460, 440], "sure": True}, "no")
        found = find("the round thing", OUTLOOK, claude)
        self.assertEqual(found["rect"], (500, 500, 560, 540))
        self.assertTrue(found["say"].startswith("I think it's here."), "a guess says that it is one")

    def test_unsure_asks_the_stronger_model_once(self):
        claude = Claude({"say": "Maybe.", "item": 1, "sure": False}, {"say": "Press Reply.", "item": 2, "sure": True})
        self.assertEqual(find("reply", OUTLOOK, claude)["say"], "Press Reply.")
        self.assertEqual([p["model"] for p in claude.sent], ["claude-haiku-5-5", "claude-opus-5-6"])
        claude = Claude({"say": "Maybe.", "item": 1, "sure": False})
        self.assertIn("I think", find("reply", OUTLOOK, claude, helper_enabled=False)["say"])

    def test_not_in_this_window(self):
        claude = Claude({"say": "Open Outlook first.", "item": None, "sure": True}, {"say": "Open Outlook first.", "sure": True})
        self.assertEqual(find("send mail", OUTLOOK, claude), {"say": "Open Outlook first.", "rect": None, "source": showme.SENT})

    def test_odd_answers_never_make_a_box(self):
        for odd in ("nothing", "[1]", {"item": 2}, {"say": "x", "item": 99}, {"say": "x", "item": True}, {"say": "x", "box": [1, 2, 3]},
                    {"say": "x", "box": [5, 5, 5, 5]}, {"say": "x", "box": ["a", 1, 2, 3]}):
            self.assertIsNone(showme._choose(odd if isinstance(odd, str) else json.dumps(odd), OUTLOOK, AREA, 1.0).get("rect"), odd)

    def test_things_outside_the_window_are_left_out(self):
        self.assertEqual(showme._inside([thing("a", (0, 0, 50, 50)), thing("b", (1080, 200, 1300, 240))], AREA), [thing("b", (1080, 200, 1100, 240))])


class ScreenTests(unittest.TestCase):
    def test_everything_is_dimmed_but_the_target(self):
        screen, target = (0, 0, 1280, 720), (400, 300, 500, 330)
        image = hud.point_image(screen, target, "Press this one.")
        self.assertEqual(image.size, (1280, 720))
        self.assertEqual(image.getpixel((10, 10)), hud.DIM)
        self.assertEqual(image.getpixel((450, 315))[3], 0)
        self.assertEqual(image.getpixel((450, 300 - hud.BOX_ROOM + 1))[:3], hud.AMBER)

    def test_the_words_never_cover_the_target(self):
        screen = (1920, 0, 3840, 1080)
        for target in ((1920, 0, 2000, 30), (3700, 1040, 3840, 1080), (2800, 500, 2900, 540), (1920, 400, 3840, 460), (1920, 1040, 1980, 1080)):
            x, y = hud.beside(screen, target, (376, 160), 14)
            self.assertFalse(screenui._overlaps((x, y, x + 376, y + 160), target), target)
            self.assertTrue(1920 <= x and x + 376 <= 3840 and 0 <= y and y + 160 <= 1080)

    def watch(self, *, keys=(), rect=(1, 1, 9, 9), front=7, age=2.0, down_before=False):
        renderer = screenui.OverlayRenderer(None)
        renderer.pointed = screenoverlay.OverlayState(phase="pointing", started=time.time() - age, window=7)
        renderer.point_place, renderer.point_down = (1, 1, 9, 9), down_before
        api = SimpleNamespace(GetAsyncKeyState=lambda key: -1 if key in keys else 0)
        gui = SimpleNamespace(IsIconic=lambda h: False, GetWindowRect=lambda h: rect, GetForegroundWindow=lambda: front, GetWindowText=lambda h: "Other", error=OSError)
        with patch.dict(sys.modules, {"win32api": api, "win32gui": gui}):
            renderer._watch_pointing()
        return renderer.pointed is None

    def test_when_the_box_goes(self):
        self.assertFalse(self.watch())
        self.assertTrue(self.watch(keys=(0x01,)), "his click")
        self.assertFalse(self.watch(keys=(0x01,), down_before=True), "a button held from before")
        self.assertTrue(self.watch(keys=(0x1B,)), "Esc")
        self.assertTrue(self.watch(rect=(2, 1, 9, 9)), "the window moved")
        self.assertTrue(self.watch(front=8), "another window came in front")
        self.assertFalse(self.watch(front=8, age=0.5), "Winston's own window is still stepping aside")
        self.assertTrue(self.watch(age=61))

    def test_state(self):
        control = screenoverlay.OverlayController()
        control.activity_enabled = True
        with patch.object(control, "_send"):
            first = control.point("Here", (1, 2, 3, 4), (0, 0, 9, 9), 5)
            self.assertIsNone(control.activity("done", "x"), "the finished task doesn't take the box away")
            second = control.point("There", (1, 2, 3, 4), (0, 0, 9, 9), 5)
            if first.started != second.started:
                control.stop_pointing(first.started)
                self.assertEqual(control.state.phase, "pointing")
            control.stop_pointing(second.started)
            self.assertEqual((control.state.phase, control.state.target), ("idle", None))

    def test_spoken_answer_and_notification_do_not_replace_the_highlight(self):
        control = screenoverlay.OverlayController()
        control.activity_enabled = True
        with patch.object(control, "_send"):
            control.activity("talking", "One moment.")
            point = control.point("Here", (1, 2, 3, 4), (0, 0, 9, 9), 5)
            control.speech("Press here.", first=True)
            control.speech("", over="done")
            self.assertIs(control.state, point)
            self.assertIsNone(control.notice("Mail", "A message arrived."))
            self.assertIs(control.state, point)
            control.activity("working", "Starting another task", fresh=True)
            self.assertEqual(control.state.phase, "working")


class AskingTests(unittest.TestCase):
    def setUp(self):
        self.cfg = Config()
        self.app = App(self.cfg, Worker(self.cfg))

    def test_it_needs_the_screen_switch_and_a_question(self):
        self.cfg.set("screen_analysis_enabled", False)
        self.assertIn("Settings", self.app.action("show-me", {"question": "show me where to click"})["error"])
        self.assertIn("error", self.app.action("show-me", {"question": " "}))
        with self.assertRaises(showme.CantShow):
            showme.show("x", self.cfg)

    def test_it_looks_once_at_a_time(self):
        self.cfg.set("screen_analysis_enabled", True)
        hold = threading.Event()
        with patch.object(showme, "answer", lambda q, app: hold.wait(5)):
            self.assertEqual(self.app.action("show-me", {"question": "show me where"}), {"ok": True})
            self.assertIn("still looking", self.app.action("show-me", {"question": "show me where"})["error"])
            hold.set()

    def test_by_voice_it_asks_first(self):
        self.assertIn("screen_point", JOB_KINDS)
        self.assertEqual(JOB_APPROVALS["screen_point"], "ask")


if __name__ == "__main__":
    unittest.main()
