"""One tap opens or closes the microphone, a tap while Winston talks cuts him off and closes it,
and a small see-through tag says which."""
from __future__ import annotations

import os
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

os.environ["WINSTON_HOME"] = tempfile.mkdtemp(prefix="winston-mic-")
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import unseen  # noqa: E402,F401 - nothing here is drawn on the real screen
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
    """The microphones are the ones on his desk. The PC asks the desk unit, shows what it answered, and never opens its own."""

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.cfg = Cfg(welcome_complete=True, listening_available=False)
        self.phase = "idle"
        self.stopped, self.tags, self.toasts, self.events, self.notes, self.asked = [], [], [], [], [], []
        self.store = Store(Path(self.temp.name) / "state.db")
        self.desk = "waiting"                       # how the desk unit's microphones stand; "" when it can't be reached

        def stop_speaking(how):
            self.stopped.append(how)
            self.phase = "stopped"

        def desk_talk(do):
            self.asked.append(do)
            if not self.desk:
                return ""
            self.desk = "closed" if do == "close" or (do == "toggle" and self.desk == "open") else "open"
            return self.desk

        worker = SimpleNamespace(store=self.store, event=lambda *a: self.events.append(a),
                                 stop_speaking=stop_speaking, desk_talk=desk_talk)
        tray = SimpleNamespace(icon=SimpleNamespace(visible=True), notify=lambda *a: self.toasts.append(a))
        self.helper = DesktopHelper(SimpleNamespace(
            cfg=self.cfg, worker=worker, tray=tray, microphone_lock=threading.RLock(),
            audio=SimpleNamespace(busy=lambda: False)))
        self.voice = self.helper.voice = Voice(self.cfg)
        for name, value in (("state", lambda: SimpleNamespace(phase=self.phase, speaking=self.phase == "talking")),
                            ("mic", lambda text: self.tags.append(text) or True),
                            ("notice", lambda title, text: self.notes.append(text) or True)):
            p = patch.object(screenoverlay, name, value)
            p.start()
            self.addCleanup(p.stop)
        self.addCleanup(self.temp.cleanup)
        self.addCleanup(self.store._db.close)

    def do(self, kind, **payload):
        self.helper._execute({"kind": kind, "payload": payload})

    def test_taps_alternate_on_the_desk_microphones(self):
        for expected in ("Mic on", "Mic off", "Mic on"):
            self.do("touch_listen_toggle")
            self.assertEqual(self.tags[-1], expected)
        self.assertEqual(self.asked, ["toggle"] * 3)
        self.assertTrue(self.cfg["listening_available"])
        self.assertFalse(self.voice.on)             # this PC's own microphone was never opened
        self.assertEqual((self.notes, self.toasts), ([], []))

    def test_when_the_desk_unit_cannot_be_reached_he_is_told_so_and_the_pc_microphone_stays_shut(self):
        self.desk = ""
        for kind in ("touch_listen_toggle", "touch_listen_wake", "touch_listen_off"):
            self.do(kind)
        self.assertEqual(self.notes, ["I can’t reach my microphones on the desk just now."] * 3)
        self.assertEqual(self.tags, [])             # never "Mic not available", and never a guess at "Mic on"
        self.assertFalse(self.voice.on)
        self.assertFalse(self.cfg["listening_available"])
        self.assertEqual(self.store.desktop_requests(), [])
        with patch.object(screenoverlay, "notice", return_value=None):      # the card can't be shown: a Windows notification instead
            self.do("touch_listen_toggle")
        self.assertEqual(self.toasts, [("I can’t reach my microphones on the desk just now.", "Winston")])

    def test_a_quiet_close_says_nothing(self):
        self.desk = "open"
        self.do("touch_listen_off", quietly=True)
        self.desk = ""
        self.do("touch_listen_off", quietly=True)
        self.assertEqual((self.tags, self.notes, self.asked), ([], [], ["close", "close"]))

    def test_a_pc_microphone_left_open_by_an_older_version_is_closed(self):
        self.voice.start()
        self.do("touch_listen_toggle")
        self.assertFalse(self.voice.on)
        self.assertEqual(self.tags, ["Mic on"])

    def test_a_meeting_question_just_asked_comes_first_and_says_so(self):
        self.do("meeting_prompt")
        self.assertTrue(self.cfg["meeting_prompt_pending"])
        self.assertIn("Shall I record this meeting?", self.notes[-1], "the question is put where he is looking")
        self.notes.clear()
        with self.assertRaises(Exception):
            self.do("touch_listen_wake")
        self.assertEqual((self.asked, self.notes), ([], ["I’m waiting for your answer about recording the meeting. Answer it at the top of my Settings window, or tap me again in a minute."]))
        self.assertEqual(self.tags, [], "never “Mic not available”")
        self.do("touch_listen_off")                 # closing is always allowed
        self.assertEqual(self.asked, ["close"])

    def test_a_meeting_question_nobody_answered_never_keeps_the_microphones_shut(self):
        # As on his PC on 28 December: a question left pending from days before made every tap fail.
        for left in ({"meeting_prompt_pending": True}, {"meeting_prompt_pending": True, "meeting_prompt_at": time.time() - 61},
                     {"meeting_recording": True}, {"meeting_recording": True, "meeting_prompt_pending": True, "meeting_prompt_at": 5}):
            self.cfg.update({"meeting_prompt_pending": False, "meeting_recording": False, "meeting_prompt_at": 0, **left})
            self.asked.clear(), self.tags.clear(), self.notes.clear()
            self.desk = "waiting"
            self.do("touch_listen_toggle")
            self.assertEqual((self.asked, self.tags, self.notes), (["toggle"], ["Mic on"], []), left)
            self.assertFalse(self.cfg["meeting_prompt_pending"] or self.cfg["meeting_recording"], left)

    def test_a_tap_left_over_from_last_time_is_not_replayed(self):
        for name, status in (("a", "pending"), ("b", "running"), ("c", "retry")):
            self.store.enqueue_desktop_request(name, "touch_listen_toggle", {})
            if status != "pending":
                self.store.mark_desktop_request(name, status)
        self.store.enqueue_desktop_request("note", "desktop_notification", {})
        self.store.recover_desktop_requests()
        self.assertEqual(self.store.next_desktop_request()["id"], "note")
        self.assertEqual({self.store.desktop_request(n)["status"] for n in "abc"}, {"failed"})

    def test_words_and_fallback(self):
        self.cfg["listening_available"] = True
        self.helper._execute({"kind": "listening_notification", "payload": {"active": True}})
        self.assertEqual(self.tags, ["Mic on"])
        with patch.object(screenoverlay, "mic", return_value=False):
            self.cfg["listening_available"] = False
            self.helper._execute({"kind": "listening_notification", "payload": {"active": False}})
        self.assertEqual(self.toasts, [("Mic off", "Winston")])

    # ---- the face check
    def wake(self, name, checks, listening=False, **payload):
        self.cfg["listening_available"] = listening
        fake = SimpleNamespace(cfg=Cfg(self.cfg, camera_checks_enabled=checks), store=self.store, event=lambda *a: self.events.append(a),
                               touch_practice_active=lambda: False)
        Worker._on_event(fake, SimpleNamespace(request=lambda *a, **k: {}), {"id": name, "kind": "winston_wake", "payload": payload})
        return self.store.desktop_request(f"pi-event:{name}")

    def test_the_camera_never_blocks_a_tap_unless_he_switched_the_face_check_on(self):
        for at, status in enumerate(("no_face", "camera_unavailable", "no_match", "inconclusive", "disabled")):
            asked = self.wake(f"off-{at}", False, status=status, wake_allowed=status == "disabled", wake_gesture="one")
            self.assertEqual(asked["kind"], "touch_listen_wake", status)
        self.assertEqual(self.wake("off-two", False, status="camera_unavailable", wake_allowed=False, wake_gesture="two")["kind"], "touch_listen_wake")

    def test_with_the_face_check_on_a_refused_tap_says_why(self):
        self.assertEqual(self.wake("match", True, status="match", wake_allowed=True, wake_gesture="one")["kind"], "touch_listen_wake")
        # The desk unit isn't checking faces at taps (that part isn't set up there): a face learned in Welcome never stops his taps.
        self.assertEqual(self.wake("unchecked", True, status="disabled", wake_allowed=True, wake_gesture="one")["kind"], "touch_listen_wake")
        for status, words in (("no_match", "couldn’t see that it was you"), ("camera_unavailable", "camera isn’t working"),
                              ("something new", "couldn’t see that it was you")):
            request = self.wake(f"on-{status}", True, status=status, wake_allowed=False, wake_gesture="one")
            self.assertEqual((request["kind"], request["payload"]["presence"]), ("touch_refused", status))
            self.helper._execute(request)
            self.assertIn(words, self.notes[-1])
        self.assertEqual(self.asked, [])            # refused: the microphones were not touched

    def test_closing_needs_no_face(self):
        self.assertEqual(self.wake("close", True, listening=True, status="no_face", wake_allowed=False, wake_gesture="one")["kind"], "touch_listen_off")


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
