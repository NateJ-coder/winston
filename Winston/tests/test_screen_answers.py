"""What Winston can say about the screen, and what may leave the PC to find out. Claude is played by a script."""
from __future__ import annotations

import base64
import io
import json
import os
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

os.environ["WINSTON_HOME"] = tempfile.mkdtemp(prefix="winston-see-")
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from PIL import Image  # noqa: E402

import unseen  # noqa: E402,F401 - nothing here is drawn on the real screen
from winston import browserai, screenbundle, screenoverlay, screenvision as sv  # noqa: E402
from winston.config import Config  # noqa: E402
from winston.desktop import DesktopHelper, UnsupportedDesktopAction  # noqa: E402
from winston.server import App  # noqa: E402
from winston.worker import Worker  # noqa: E402


class Screen(unittest.TestCase):
    def setUp(self):
        self.temp = Path(tempfile.mkdtemp())
        self.pictures = []
        for n, colour in enumerate(("red", "green", "blue", "white", "black", "grey")):
            path = self.temp / f"{n}.png"
            Image.new("RGB", (3000, 1000), colour).save(path)
            self.pictures.append(str(path))
        self.cfg = {"screen_ai_enabled": True}
        self.sent = []

        def call(key, payload):
            self.sent.append((key, payload))
            return {"content": [{"type": "thinking", "thinking": "hm"}, {"type": "text", "text": "An invoice for R 4 512.30."}]}

        for target, value in ((browserai, {"call_api": call, "load_key": lambda: "sk-ant-test"}),):
            for name, fake in value.items():
                p = patch.object(target, name, fake)
                p.start()
                self.addCleanup(p.stop)

    def images(self):
        return [b for b in self.sent[-1][1]["messages"][0]["content"] if b["type"] == "image"]

    def bundle(self, text="Invoice"):
        return {"kind": "screen_selection", "expires": 9e9, "whole_screen": {"path": self.pictures[0]}, "selection": {"path": self.pictures[2]},
                "preload": {"items": [{"view": "whole_screen", "text": "My password is on this other window"}, {"view": "selection", "text": text}]}}

    def test_only_the_chosen_part_is_sent_and_smaller(self):
        answer = sv.look_at_bundle(self.bundle(), "What is this?", self.cfg)
        self.assertEqual((answer["answer"], answer["source"]), ("An invoice for R 4 512.30.", sv.SENT))
        self.assertEqual(len(self.images()), 1)
        image = Image.open(io.BytesIO(base64.b64decode(self.images()[0]["source"]["data"])))
        self.assertEqual((image.size, image.getpixel((5, 5))), ((1800, 600), (0, 0, 255)))
        payload = self.sent[-1][1]
        self.assertEqual(payload["model"], "claude-haiku-5-5")
        self.assertFalse({"temperature", "top_p", "top_k", "thinking"} & set(payload), "Haiku 5.5 refuses these")

    def test_nothing_is_sent_unless_he_allowed_it_and_there_is_a_key(self):
        self.assertIsNone(sv.look_at_bundle(self.bundle(), "?", {}))
        self.assertIsNone(sv.look_at_bundle(self.bundle(), "?", {"screen_ai_enabled": False}))
        with patch.object(browserai, "load_key", lambda: ""):
            self.assertIsNone(sv.look_at_bundle(self.bundle(), "?", self.cfg))
        self.assertEqual(self.sent, [])
        self.assertIs(Config().get("screen_ai_enabled"), False, "off on a new install")

    def test_secrets_stay_on_the_pc(self):
        for text in ("Your password", "Enter the one-time PIN", "OTP 552 118", "CVV", "Card 4111 1111 1111 1111", "5500-0000-0000-0004"):
            with self.assertRaises(sv.ScreenAnalysisError, msg=text) as caught:
                sv.look_at_bundle(self.bundle(text), "?", self.cfg)
            self.assertIn("didn't send it", str(caught.exception))
        self.assertEqual(self.sent, [])
        for text in ("Account 62014578812", "Invoice 2026-12-22 R 4 512.30", "Tel 010 593 0903", "Ref 1234 5678 9012 3456"):
            self.assertEqual(sv.private_reason(text), "", text)

    def test_watching_sends_a_few_pictures_in_order(self):
        frames = {"kind": "screen_watch", "expires": 9e9, "frames": [{"sequence": i, "path": p} for i, p in enumerate(self.pictures)]}
        sv.look_at_bundle(frames, "What happened?", self.cfg)
        colours = [Image.open(io.BytesIO(base64.b64decode(b["source"]["data"]))).getpixel((1, 1)) for b in self.images()]
        self.assertEqual(colours, [(255, 0, 0), (0, 0, 255), (255, 255, 255), (128, 128, 128)])

    def test_a_program_on_this_pc_comes_first(self):
        with patch.object(sv, "vision_analyse_bundle", return_value={"answer": "Local"}):
            answer = sv.look_at_bundle(self.bundle(), "?", {**self.cfg, "vision_provider_url": "http://127.0.0.1:1/x"})
        self.assertEqual((answer["answer"], answer["source"], self.sent), ("Local", sv.LOCAL, []))

    def test_he_is_told_the_truth_on_the_card(self):
        helper = DesktopHelper(SimpleNamespace(cfg=self.cfg, worker=SimpleNamespace(event=lambda *a: None)))
        said = []
        with patch.object(screenoverlay, "answer", side_effect=lambda *a: said.append(a)):
            helper._explain(self.bundle())
            self.cfg["screen_ai_enabled"] = False
            helper._explain(self.bundle("Levy  statement"))
            helper._explain(self.bundle(""))
            self.cfg["screen_ai_enabled"] = True
            helper._explain(self.bundle("password"))
            with patch.object(browserai, "call_api", side_effect=browserai.BrowserProblem("Claude couldn't be reached.")):
                helper._explain(self.bundle())
        self.assertEqual(said[0], ("An invoice for R 4 512.30.", sv.SENT, self.pictures[2]))
        self.assertTrue(said[1][0].startswith("I can read this: “Levy statement”"))
        self.assertIn("can't make out any words", said[2][0])
        self.assertIn("password", said[3][0])
        self.assertEqual(said[4][:2], ("Claude couldn't be reached.", sv.LOCAL))
        self.assertTrue(all(source == sv.LOCAL for _, source, _ in said[1:]))


class Watching(unittest.TestCase):
    def helper(self, **cfg):
        return DesktopHelper(SimpleNamespace(cfg={"screen_analysis_enabled": True, **cfg}, worker=SimpleNamespace(event=lambda *a: None)))

    def test_stopping_halfway_keeps_nothing(self):
        folder = Path(tempfile.mkdtemp())
        (folder / "frame.png").write_bytes(b"x")
        shown, stopped = [], threading.Event()
        stopped.set()
        with patch.object(screenoverlay, "watching", return_value=lambda: shown.append("off")), \
                patch.object(screenoverlay, "watch_stopped", return_value=stopped), \
                patch.object(screenoverlay, "observation") as told, patch.object(screenbundle, "preload_watch") as read, \
                patch.object(screenbundle, "watch_frames", return_value={"frames": [{"path": str(folder / "frame.png")}]}):
            with self.assertRaises(UnsupportedDesktopAction):
                self.helper()._execute({"kind": "watch_screen", "payload": {"duration": 5}})
        self.assertEqual((shown, folder.exists(), told.called, read.called), (["off"], False, False, False))

    def test_stop_ends_the_wait_at_once(self):
        stop = threading.Event()
        stop.set()
        with patch.object(screenbundle.ImageGrab, "grab", return_value=Image.new("RGB", (4, 4))):
            self.assertEqual(screenbundle.watch_frames(duration=30, stop=stop)["frames"], [])

    def test_switched_off_or_too_small_is_explained_not_ignored(self):
        with patch.object(screenoverlay, "notice", return_value="shown") as told, patch("winston.winutil.presenting", return_value=False):
            with self.assertRaises(UnsupportedDesktopAction):
                self.helper(screen_analysis_enabled=False)._execute({"kind": "select_screen", "payload": {}})
        self.assertIn("switched off", told.call_args[0][1])
        with patch.object(screenoverlay, "selecting", return_value=lambda: True), patch.object(screenoverlay, "observation") as told, \
                patch.object(screenbundle, "select_rectangle", return_value={"bounds": [5, 5, 9, 9]}):
            with self.assertRaises(UnsupportedDesktopAction):
                self.helper()._execute({"kind": "select_screen", "payload": {}})
        self.assertIn("too small", told.call_args[0][0])


class Settings(unittest.TestCase):
    def test_the_key_is_saved_encrypted_and_never_shown(self):
        cfg = Config()
        app = App(cfg, Worker(cfg))
        app.tray = None
        key = "sk-ant-" + "a1B2" * 8
        self.assertIn("error", app.action("ai-key", {"key": "hello"}))
        self.assertFalse(app.status()["capabilities"]["ai_key_saved"])
        app.action("ai-key", {"key": key})
        app.action("screen-ai", {"enabled": True})
        status = app.status()
        self.assertTrue(status["capabilities"]["ai_key_saved"] and status["capabilities"]["screen_ai_enabled"])
        self.assertNotIn(key, json.dumps(status, default=str))
        self.assertEqual(browserai.load_key(), key)
        for path in Path(os.environ["WINSTON_HOME"]).rglob("*"):
            if path.is_file():
                self.assertNotIn(key.encode(), path.read_bytes(), path.name)
        app.action("ai-key", {})
        self.assertEqual(browserai.load_key(), "")


if __name__ == "__main__":
    unittest.main()
