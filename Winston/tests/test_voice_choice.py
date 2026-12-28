"""Choosing a voice: when the desk unit doesn't answer with its voices, Welcome and Settings say so and offer to try again."""
import os
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from types import SimpleNamespace

os.environ.setdefault("WINSTON_HOME", tempfile.mkdtemp(prefix="winston-voice-choice-"))
ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / "Winston"), str(ROOT / "core")]

from winston.transport import TransportError  # noqa: E402
from winston.worker import Worker  # noqa: E402

SIX = [{"id": f"voice-{n}", "name": name, "playable": True} for n, name in enumerate(("Concierge", "Sommelier", "Tailor", "Doctor", "Manager", "Cleaner"))]


class Refresh(unittest.TestCase):
    def worker(self, answer, code="connected", simulated=False):
        self.asked = []

        def request(message, timeout=None):
            self.asked.append(message["op"])
            if isinstance(answer, Exception):
                raise answer
            return answer
        w = SimpleNamespace(transport=SimpleNamespace(simulated=simulated, request=request), state={"code": code}, _lock=threading.RLock(),
                            _voice_status={"say": False, "preview": False, "catalog": [], "reason": "old"})
        for name in ("refresh_voices", "voice_status", "_ask_voices"):
            setattr(w, name, getattr(Worker, name).__get__(w))
        return w

    def test_try_again_asks_the_desk_unit_now_and_gets_the_voices(self):
        w = self.worker({"ok": True, "catalog": SIX, "preview": True, "reason": None})
        found = w.refresh_voices()
        self.assertEqual((self.asked, [v["name"] for v in found["catalog"]], found["preview"]), (["voice_status"], [v["name"] for v in SIX], True))

    def test_when_it_does_not_answer_there_are_no_voices_and_a_reason(self):
        for answer in (TransportError("no reply from the Pi"), {"ok": False, "error": "My voice isn't running"}, RuntimeError("line dropped")):
            found = self.worker(answer).refresh_voices()
            self.assertEqual(found["catalog"], [], answer)
            self.assertTrue(found["reason"], answer)

    def test_not_connected_asks_nothing_and_says_so(self):
        w = self.worker({"ok": True, "catalog": SIX, "preview": True}, code="reconnecting")
        self.assertEqual((w.refresh_voices()["catalog"], self.asked), ([], []))
        self.assertIn("not connected", w.refresh_voices()["reason"])


class Pages(unittest.TestCase):
    """The words and the button are in the pages he sees. How the pages look is checked by screenshot."""

    def test_welcome_says_it_cannot_reach_the_voices_and_offers_try_again(self):
        page = (ROOT / "desk" / "Welcome UI" / "welcome.js").read_text(encoding="utf-8")
        flow = (ROOT / "desk" / "Welcome UI" / "welcome-flow.js").read_text(encoding="utf-8")
        self.assertIn("I can't reach my voices on the desk just now.", flow)
        self.assertIn('action("Try again"', page)
        self.assertIn("R.voice.again()", page)
        self.assertIn("unreached.hidden = !R.connected || R.caps.voices.length > 0", page)       # shown exactly when the list is empty
        self.assertIn('api("voice-refresh"', (ROOT / "desk" / "Welcome UI" / "welcome-runtime.js").read_text(encoding="utf-8"))

    def test_settings_lists_the_made_voices_or_says_why_not(self):
        page = (ROOT / "Winston" / "winston" / "ui" / "app.js").read_text(encoding="utf-8")
        self.assertNotIn("Not connected yet", page)
        self.assertIn("I can’t reach my voices on the desk just now.", page)
        self.assertIn("data-voice-again", page)
        self.assertIn('if name == "voice-refresh":', (ROOT / "Winston" / "winston" / "server.py").read_text(encoding="utf-8"))

    def test_settings_gets_the_made_voices_as_choices(self):
        from winston import preferences
        app = SimpleNamespace(worker=SimpleNamespace(voice_status=lambda: {"catalog": SIX}))
        self.assertEqual(preferences._voices(app), [(v["id"], v["name"]) for v in SIX])


if __name__ == "__main__":
    unittest.main()
