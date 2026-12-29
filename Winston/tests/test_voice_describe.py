"""Describing a voice in Welcome, on the PC's side: his words become one description, the desk unit is asked, and only a pick is kept."""
from __future__ import annotations

import os
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
os.environ.setdefault("WINSTON_HOME", tempfile.mkdtemp(prefix="winston-voice-describe-"))

import unseen  # noqa: E402,F401 - nothing here is drawn on the real screen
from winston import helper  # noqa: E402
from winston.config import Config  # noqa: E402
from winston.server import App  # noqa: E402
from winston.worker import Worker  # noqa: E402


class Desk:
    """The worker's side of the desk unit, with every request it was asked to pass on."""

    def __init__(self):
        self.asked, self.events = [], []

    def event(self, text, *_):
        self.events.append(text)

    def voices(self, do, **fields):
        self.asked.append((do, fields))
        if do == "describe":
            return {"ok": True, "samples": ["own-1", "own-2", "own-3"], "left": 2}
        return {"ok": True, "voice": "voice-9"}


class Describing(unittest.TestCase):
    def test_claude_writes_the_description_from_his_words_alone(self):
        sent = []

        def claude(key, body):
            sent.append(body)
            return {"content": [{"type": "text", "text": 'An English man in his sixties with a low, dry voice. "Unhurried", exact and calm, with a faint smile. Studio quality.'}]}
        with patch.object(helper, "key_for", return_value="KEY"):
            written = helper.voice_description({}, "  dry   and slow, like a hotel manager ", call=claude)
        self.assertTrue(written.startswith("An English man in his sixties") and '"' not in written)
        self.assertEqual(sent[0]["messages"][0]["content"], "What he said: dry and slow, like a hotel manager")
        self.assertIn("Never name or point to a real person", sent[0]["system"])
        self.assertNotIn("Your manner", sent[0]["system"], "nothing of his is added to this request")

    def test_without_claude_his_own_words_are_still_enough(self):
        with patch.object(helper, "key_for", return_value=""):
            written = helper.voice_description({}, "older, dry, a little gravel")
        self.assertIn("older, dry, a little gravel", written)
        self.assertGreaterEqual(len(written), 40)
        with self.assertRaises(ValueError):
            helper.voice_description({}, " ")

    def test_welcome_asks_and_keeps_only_a_sample(self):
        desk = Desk()
        app = App(Config(), desk)
        with patch.object(helper, "voice_description", return_value="An older Englishman, dry and slow. Studio quality.") as wrote:
            found = app.action("voice-describe", {"words": "dry and slow"})
        wrote.assert_called_once()
        self.assertEqual(desk.asked[0], ("describe", {"description": "An older Englishman, dry and slow. Studio quality."}))
        self.assertEqual([s["id"] for s in found["samples"]], ["own-1", "own-2", "own-3"])
        self.assertEqual(found["left"], 2)
        self.assertEqual(app.action("voice-keep", {"voice": "own-2"}), {"voice": {"id": "voice-9", "name": "Your own"}})
        self.assertEqual(desk.asked[1], ("choose", {"voice": "own-2", "name": "Your own"}))
        for wrong in ({"voice": "voice-9"}, {"voice": ""}, {}, {"voice": "own-" + "1" * 20}):
            with self.assertRaises(ValueError):
                app.action("voice-keep", wrong)
        self.assertEqual(len(desk.asked), 2)

    def test_the_worker_passes_it_to_the_desk_unit_and_knows_the_new_voice_at_once(self):
        sent = []

        def request(message, timeout=0):
            sent.append((message, timeout))
            if message["do"] == "describe":
                return {"ok": True, "samples": ["own-1"], "left": 0, "voices": []}
            return {"ok": True, "voice": "voice-9", "voices": [{"id": "voice-9", "name": "Your own"}]}
        worker = Worker.__new__(Worker)
        import threading
        worker._lock, worker.state, worker._voice_status = threading.RLock(), {"code": "connected"}, {"say": False, "preview": True, "catalog": []}
        worker.transport = SimpleNamespace(simulated=False, request=request)
        self.assertEqual(worker.voices("describe", description="x" * 30)["samples"], ["own-1"])
        worker.voices("choose", voice="own-1", name="Your own")
        self.assertEqual(worker._voice_status["catalog"], [{"id": "voice-9", "name": "Your own", "playable": True}])
        self.assertEqual([m["op"] for m, _ in sent], ["voices", "voices"])
        self.assertGreaterEqual(sent[0][1], 110)
        with self.assertRaises(ValueError):
            worker.voices("six")
        worker.transport = SimpleNamespace(simulated=False, request=lambda message, timeout=0: {"ok": False, "error": "the ElevenLabs account has no credit left for this"})
        with self.assertRaises(RuntimeError) as told:
            worker.voices("describe", description="x" * 30)
        self.assertIn("no credit", str(told.exception))
        worker.transport = None
        with self.assertRaises(RuntimeError):
            worker.voices("describe", description="x" * 30)


if __name__ == "__main__":
    unittest.main()
