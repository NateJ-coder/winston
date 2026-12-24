"""Learning his voice on the Pi, with made-up voices: two steady hums stand in for two people. No microphone, no model, nothing kept.

How well real people are told apart was measured separately; the numbers are at the top of pi/winston_voiceid.py.
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

import numpy as np

ROOT = Path(__file__).resolve().parents[2]
os.environ.setdefault("WINSTON_HOME", tempfile.mkdtemp(prefix="winston-voiceid-"))
sys.path[:0] = [str(ROOT / "Winston"), str(ROOT / "pi")]
import winston_voiceid as v  # noqa: E402
from winston import itshim  # noqa: E402
from winston.transport import TransportError  # noqa: E402

HIM, HER = 220, 420


def said(pitch, seconds=3.0, loud=0.02):
    """Half a second of quiet, a voice that rises and falls, and the pause after it."""
    rng = np.random.default_rng(int(pitch))
    t = np.arange(int(v.RATE * (seconds + 2.5))) / v.RATE
    speaking = (t > 0.6) & (t < 0.6 + seconds)
    voice = sum(np.sin(2 * np.pi * pitch * k * t) / k for k in range(1, 6)) * loud * speaking
    both = np.stack([voice + rng.standard_normal(len(t)) * 1e-5 + 0.01, voice * 0.8 + rng.standard_normal(len(t)) * 1e-5], 1).astype("float32")
    return lambda: (both[i:i + v.PIECE] for i in range(0, len(both) - v.PIECE, v.PIECE))


def describe(samples):
    """Which pitch it hears, as a direction: near ones point the same way."""
    peak = np.argmax(np.abs(np.fft.rfft(samples))) * 16000 / len(samples)
    return [np.cos(peak / 130), np.sin(peak / 130), *[0.05] * 62]


class Learning(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.private = Path(folder.name) / "voiceid"
        self.voices = v.Voices(self.private, describe=describe)

    def hear(self, what, sound):
        self.voices.source = sound
        return self.voices.do(what)

    def learn(self):
        self.voices.do("begin")
        for _ in range(6):
            self.assertEqual(self.hear("listen", said(HIM))["status"], "heard")
        self.assertEqual(self.voices.do("finish")["status"], "learned")

    def test_it_knows_him_and_nobody_else(self):
        self.assertEqual(self.hear("check", said(HIM))["why"], "not_learned")
        self.learn()
        self.assertTrue(self.voices.do("status")["learned"])
        self.assertTrue(self.hear("check", said(HIM))["match"])
        self.assertFalse(self.hear("check", said(HER))["match"])

    def test_a_short_word_or_silence_is_never_him(self):
        self.learn()
        self.assertEqual(self.hear("check", said(HIM, 0.8)), {"match": False, "why": "short"})
        self.assertEqual(self.hear("check", said(HIM, loud=0)), {"match": False, "why": "nothing"})

    def test_what_goes_wrong_while_learning(self):
        self.voices.do("begin")
        self.assertEqual(self.hear("listen", said(HIM, loud=0))["status"], "nothing")
        self.assertEqual(self.hear("listen", said(HIM, 0.8))["status"], "short")
        self.assertEqual(self.hear("listen", said(HIM, loud=0.7))["status"], "loud")
        self.assertEqual(self.hear("listen", said(HIM))["status"], "heard")
        self.assertEqual(self.hear("listen", said(HER))["status"], "different")
        self.assertEqual(self.voices.do("finish"), {"status": "more", "lines": 1})
        self.assertFalse(self.voices.file.exists())

    def test_only_numbers_are_kept_and_they_can_be_deleted(self):
        self.learn()
        self.assertEqual([p.name for p in self.private.iterdir()], ["voice.json"])
        self.assertEqual(set(json.loads(self.voices.file.read_text())), {"voice", "lines", "at"})
        self.assertLess(self.voices.file.stat().st_size, 4096)
        if os.name == "posix":
            self.assertEqual(self.voices.file.stat().st_mode & 0o777, 0o600)
        self.assertFalse(self.voices.do("forget")["learned"])
        self.assertFalse(list(self.private.iterdir()))

    def test_a_pi_without_the_parts_says_so(self):
        bare = v.Voices(self.private, root=self.private / "nothing")
        self.assertFalse(bare.do("status")["available"])
        with self.assertRaises(v.Unavailable):
            bare.do("begin")


class Asking(unittest.TestCase):
    def test_the_gate_needs_his_agreement(self):
        with tempfile.TemporaryDirectory() as folder:
            def gate(*messages):
                run = subprocess.Popen([sys.executable, str(ROOT / "pi" / "winston_job_gate.py"), "--device", "x", "--state-dir", str(Path(folder) / "jobs")],
                                       stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True, env=os.environ | {"WINSTON_VOICEID_ROOT": folder})
                out = []
                for message in messages:
                    run.stdin.write(json.dumps(message) + "\n")
                    run.stdin.flush()
                    out.append(json.loads(run.stdout.readline()))
                run.stdin.close()
                run.wait(10)
                run.stdout.close()
                return out
            status, sneaky, begin = gate({"op": "voiceid", "do": "status"}, {"op": "voiceid", "do": "listen"}, {"op": "voiceid", "do": "begin", "consent": True})
        self.assertEqual((status["ok"], status["available"]), (True, False))
        self.assertIn("agreed", sneaky["error"])
        self.assertIn("can't learn voices yet", begin["error"])

    def test_the_pc_says_plainly_when_it_cannot(self):
        def refuse(*_a, **_k):
            raise TransportError("unsupported operation")
        worker = SimpleNamespace(transport=None, state={"code": "connected"}, refresh_voiceid=lambda: None, event=lambda *_: None)
        app = SimpleNamespace(worker=worker, cfg={})
        with self.assertRaisesRegex(RuntimeError, "isn't connected"):
            itshim.action(app, "voiceid-status", {})
        worker.transport = SimpleNamespace(simulated=False, request=refuse)
        with self.assertRaisesRegex(RuntimeError, "needs its update"):
            itshim.action(app, "voiceid-status", {})
        self.assertIn("ask me to", itshim.action(app, "voiceid-begin", {})["error"])


if __name__ == "__main__":
    unittest.main()
