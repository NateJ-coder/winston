"""One tap opens or closes the microphone, a tap while Winston talks cuts him off and closes it,
and a small see-through tag says which."""
from __future__ import annotations

import os
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

os.environ["WINSTON_HOME"] = tempfile.mkdtemp(prefix="winston-mic-")
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from winston import hud, screenoverlay  # noqa: E402
from winston.desktop import DesktopHelper  # noqa: E402
from winston.screenoverlay import OverlayController  # noqa: E402
from winston.store import Store  # noqa: E402
from winston.worker import Worker  # noqa: E402


class Voice:
    def __init__(self, cfg):
        self.cfg, self.on = cfg, False

    def active(self):
        return self.on

    def start(self):
        self.on = True
        self.cfg["listening_available"] = True

    def stop(self):
        self.on = False
        self.cfg["listening_available"] = False

    def interrupt(self):
        pass


class Cfg(dict):
    def set(self, key, value):
        self[key] = value


class MicTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.cfg = Cfg(welcome_complete=True, listening_available=False)
        self.phase = "idle"
        self.stopped, self.tags, self.toasts, self.events = [], [], [], []
        self.store = Store(Path(self.temp.name) / "state.db")

        def stop_speaking(how):
            self.stopped.append(how)
            self.phase = "stopped"

        worker = SimpleNamespace(store=self.store, event=lambda *a: self.events.append(a),
                                 stop_speaking=stop_speaking, desk_talk=lambda do: "")
        tray = SimpleNamespace(icon=SimpleNamespace(visible=True), notify=lambda *a: self.toasts.append(a))
        self.helper = DesktopHelper(SimpleNamespace(
            cfg=self.cfg, worker=worker, tray=tray, microphone_lock=threading.RLock(),
            audio=SimpleNamespace(busy=lambda: False)))
        self.voice = self.helper.voice = Voice(self.cfg)
        for name, value in (("state", lambda: SimpleNamespace(phase=self.phase, speaking=self.phase == "talking")),
                            ("mic", lambda text: self.tags.append(text) or True)):
            p = patch.object(screenoverlay, name, value)
            p.start()
            self.addCleanup(p.stop)
        self.addCleanup(self.temp.cleanup)
        self.addCleanup(self.store._db.close)

    def do(self, kind):
        self.helper._execute({"kind": kind, "payload": {}})
        for request in reversed(self.store.desktop_requests()):
            if request["kind"] == "listening_notification" and request["status"] == "pending":
                self.helper._execute(request)
                self.store.mark_desktop_request(request["id"], "done")

    def tap(self):
        self.do("touch_interrupt")
        self.do("touch_listen_toggle")

    def test_taps_alternate(self):
        self.tap()
        self.assertTrue(self.voice.on)
        self.tap()
        self.assertFalse(self.voice.on)
        self.assertEqual(self.tags, ["Mic off"])     # "Mic on" comes from the recognizer once it is ready
        self.tap()
        self.assertTrue(self.voice.on)
        self.assertEqual((self.stopped, self.toasts), ([], []))

    def test_tap_while_talking_stops_him_and_closes_the_mic(self):
        for mic_open in (True, False):
            for order in (("touch_interrupt", "touch_listen_toggle"), ("touch_listen_toggle", "touch_interrupt")):
                with self.subTest(mic_open=mic_open, order=order):
                    self.voice.start() if mic_open else self.voice.stop()
                    self.phase, self.tags[:], self.stopped[:] = "talking", [], []
                    for kind in order:
                        self.do(kind)
                    self.assertFalse(self.voice.on)
                    self.assertEqual((self.stopped, self.tags), (["tap"], ["Mic off"]))
                    self.tap()
                    self.assertTrue(self.voice.on, "the next tap opens it again")

    def test_a_tap_left_over_from_last_time_is_not_replayed(self):
        for name, status in (("a", "pending"), ("b", "running"), ("c", "retry")):
            self.store.enqueue_desktop_request(name, "touch_listen_toggle", {})
            if status != "pending":
                self.store.mark_desktop_request(name, status)
        self.store.enqueue_desktop_request("note", "desktop_notification", {})
        self.store.recover_desktop_requests()
        self.assertEqual(self.store.next_desktop_request()["id"], "note")
        self.assertEqual({self.store.desktop_request(n)["status"] for n in "abc"}, {"failed"})

    def test_off_never_opens(self):
        self.do("touch_listen_off")
        self.assertFalse(self.voice.on)
        self.voice.start()
        self.do("touch_listen_off")
        self.assertFalse(self.voice.on)

    def test_words_and_fallback(self):
        self.cfg["listening_available"] = True
        self.helper._execute({"kind": "listening_notification", "payload": {"active": True}})
        self.cfg["listening_available"] = False
        self.helper._execute({"kind": "listening_notification", "payload": {"unavailable": True}})
        self.assertEqual(self.tags, ["Mic on", "Mic not available"])
        with patch.object(screenoverlay, "mic", return_value=False):
            self.helper._execute({"kind": "listening_notification", "payload": {"active": False}})
        self.assertEqual(self.toasts, [("Inactive", "Winston")])

    def test_closing_needs_no_face(self):
        for open_now, expected in ((True, "touch_listen_off"), (False, "touch_noop")):
            self.cfg["listening_available"] = open_now
            fake = SimpleNamespace(cfg=self.cfg, store=self.store, event=lambda *a: None,
                                   touch_practice_active=lambda: False)
            name = f"wake-{open_now}"
            Worker._on_event(fake, SimpleNamespace(request=lambda *a, **k: {}), {
                "id": name, "kind": "winston_wake",
                "payload": {"status": "no_face", "wake_allowed": False, "wake_gesture": "one"}})
            self.assertEqual(self.store.desktop_request(f"pi-event:{name}")["kind"], expected)


class TagTests(unittest.TestCase):
    def test_tag_leaves_the_card_alone_and_clears_for_a_screenshot(self):
        controller, sent = OverlayController(), []

        class Alive:
            def is_alive(self):
                return True

        def put(item):
            sent.append(item)
            if getattr(item, "painted", None):
                item.painted.set()

        controller._thread = Alive()
        controller._events = SimpleNamespace(put=put)
        self.assertFalse(controller.mic("Mic on"))
        controller.activity_enabled = True
        controller.activity("working", "Searching", fresh=True)
        before = controller.state
        self.assertTrue(controller.mic("Mic on"))
        self.assertIs(controller.state, before)
        self.assertEqual(sent[-1].text, "Mic on")
        with controller.out_of_sight():
            self.assertTrue(any(isinstance(item, hud.MicTag) and not item.text for item in sent))

    def test_glass_is_twenty_percent_and_words_are_white(self):
        for scale in (1.0, 1.5):
            image = hud.mic_tag("Mic off", scale)
            self.assertEqual(image.getpixel((round(8 * scale), image.height // 2))[3], round(255 * 0.2))
            self.assertIn((255, 255, 255, 255), {colour for _, colour in image.getcolors(100000)})


if __name__ == "__main__":
    unittest.main()
