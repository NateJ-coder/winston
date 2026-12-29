"""The Pi tests, with stand-in sound and services. Nothing is recorded, spoken or sent here."""
import io
import json
import os
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

import numpy as np

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / "pi"), str(ROOT / "Winston" / "tools")]
import bench  # noqa: E402

rng = np.random.default_rng(4)


def sound(left, right, seconds=1):
    return rng.normal(size=(seconds * 48000, 2)) * [left, right]


class Microphones(unittest.TestCase):
    def test_left_right_and_swapped(self):
        quiet = sound(1e-4, 1e-4)
        self.assertTrue(bench.sides(quiet, sound(.02, .008), sound(.007, .02)).startswith("GOOD"))
        self.assertTrue(bench.sides(quiet, sound(.008, .02), sound(.02, .007)).startswith("SWAPPED"))
        self.assertTrue(bench.sides(quiet, sound(.02, .019), sound(.02, .019)).startswith("UNCLEAR"))
        self.assertIn("hardly louder", bench.sides(quiet, sound(1e-4, 1e-4), sound(1e-4, 1e-4)))

    def test_both_on_the_same_channel_or_dead(self):
        dead = np.zeros((48000, 2))
        self.assertIn("both microphones are silent", bench.sides(dead, dead, dead))
        self.assertIn("one belongs on ground", bench.sides(sound(1e-4, 0), sound(.02, 0), sound(.02, 0)))
        same = np.repeat(sound(.01, 0)[:, :1], 2, axis=1)
        self.assertIn("the same sound", bench.sides(same, same, same))


class Parts(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.jobs = Path(tmp.name)
        (self.jobs / "talk").mkdir()
        self.said = []
        for p in (patch.object(bench, "JOBS", self.jobs), patch.object(bench, "say", lambda *w: self.said.append(" ".join(map(str, w)))), patch.object(bench, "ask", lambda what: "y")):
            p.start()
            self.addCleanup(p.stop)

    def state(self, **more):
        (self.jobs / "talk" / "state.json").write_text(json.dumps({"state": "waiting", "at": time.time(), "voice": "", "mic": "", **more}))

    def test_heat_and_power_are_said_in_plain_words(self):
        self.assertEqual(bench.warnings("throttled=0x0"), "no warnings")
        past = bench.warnings("throttled=0xe0000")                 # what his Pi reported on 28 December
        self.assertTrue(past.startswith("It has been too hot since it was switched on and slowed itself down. It is not slowed right now."), past)
        self.assertIn("check the fan", past)
        self.assertTrue(past.endswith("(throttled=0xe0000)"))
        self.assertNotIn("power supply", past)
        self.assertTrue(bench.warnings("throttled=0xe0008").startswith("It is too hot right now and has slowed itself down."))
        self.assertIn("power supply is too weak right now", bench.warnings("throttled=0x50005"))
        self.assertEqual(bench.warnings("throttled=0x10000"), "Its power supply has dipped since it was switched on. (throttled=0x10000)")
        self.assertEqual((bench.warnings(""), bench.warnings("VCHI initialization failed")), ("unknown", "VCHI initialization failed"))

    def test_words_are_scored(self):
        self.assertEqual(bench.score("Find the Azores levy", "find the azores levy."), 100)
        self.assertEqual(bench.score("Find the Azores levy", "find the others levy"), 75)
        self.assertEqual(bench.score("Find it", ""), 0)

    def test_the_voice_is_tried_through_the_running_service(self):
        self.assertFalse(bench.voice())
        self.state(voice="the voice account has no credit left")
        with patch.object(bench.time, "sleep"), patch.object(bench.time, "time", side_effect=(lambda c=iter(range(int(time.time()), 10**11)): next(c))):
            self.assertFalse(bench.voice())
        self.assertIn("no credit left", " ".join(self.said))
        self.assertEqual(json.loads((self.jobs / "talk" / "ask.json").read_text())["do"], "wake")

    def test_elevenlabs_is_asked_through_the_service(self):
        import winston_talk as t
        talk = t.Talk.__new__(t.Talk)
        talk.jobs, talk.clock, talk.seen_check = self.jobs, time.time, None
        got = []
        talk.online = lambda sound: got.append(sound) or {"text": "phone Zerilda"}
        with patch.object(bench.time, "sleep", lambda s: talk._listen_check()):
            self.assertEqual(bench.elevenlabs(np.full(16000, .5))["text"], "phone Zerilda")
            self.assertAlmostEqual(float(got[0].mean()), .5, 3)
            talk.online = lambda sound: 1 / 0
            self.assertIn("division", bench.elevenlabs(np.zeros(16000))["error"])
        self.assertEqual(list((self.jobs / "talk").glob("*.pcm")), [], "the sound is gone")
        with patch.object(bench.time, "sleep"), patch.object(bench.time, "time", side_effect=(lambda c=iter(range(int(time.time()), 10**11)): next(c))):
            self.assertIn("Let Winston talk", bench.elevenlabs(np.zeros(16000))["error"])

    def test_the_comparison_ends_in_a_choice(self):
        import winston_ears
        import winston_voiceid
        ears = type("E", (), {"_start": lambda s: None, "words": lambda s, x, beams=1: {"status": "heard", "text": "find the router"}})
        with patch.object(winston_ears, "Ears", ears), patch.object(winston_voiceid, "hear", lambda: (sound(.1, .05), 1.0)), \
             patch.object(bench, "elevenlabs", lambda s: {"text": bench.SENTENCES[1], "seconds": 1}), patch.object(bench, "ask", lambda what: "e"):
            self.assertTrue(bench.compare())
        self.assertIs(json.loads((self.jobs / "talk" / "hearing.json").read_text())["online"], True)
        self.assertIn("ElevenLabs:", " ".join(self.said))

    def test_the_background_checks_go_on_past_a_fault(self):
        fine = lambda: True
        with patch.multiple(bench, health=fine, mind=lambda: 1 / 0, local_model=fine, way_in=fine), patch.object(bench, "shell", lambda *a, **k: ""):
            self.assertFalse(bench.background())
        self.assertIn("Claude and the web: LOOK AT THIS; local model: good", self.said[-1])

    def test_the_touch_pad(self):
        import hardware_check as h
        taps = iter([[], [.1], [.1, .1], [.1] * 3, [3.0]])
        with patch.object(h, "pin", lambda: False), patch.object(h, "watch", lambda seconds, idle: next(taps)), patch.object(h, "run", lambda *a, **k: (0, "active")), \
             patch.object(h, "service_saw", lambda since: None), patch.object(bench.time, "sleep"):
            self.assertTrue(bench.hardware("touch"), self.said)
            self.assertIn("  >> Tap it once.", self.said)
            taps = iter([[]] * 5)
            self.assertFalse(bench.hardware("touch"))
        self.assertIn("check pin 11", " ".join(self.said))

    def test_heavy_tests_wait_for_him_to_cool_and_are_left_out_when_he_does_not(self):
        temps, slept, said = iter([70, 66, 61, 80] + [78] * 50), [], []
        heat = bench.Heat(lambda: f"temp={next(temps)}'C", slept.append, wait=20)
        with patch.object(bench, "say", said.append):
            self.assertTrue(heat.may("Piper", "voice"))
            self.assertEqual(slept, [5, 5])
            self.assertFalse(heat.may("Qwen", "all routes"))
        self.assertIn("SKIPPED|78 C after waiting 20 s", said[0])
        self.assertEqual(heat.highest, 80)
        self.assertTrue(bench.Heat(lambda: "").may("Piper", "voice"), "a Pi that doesn't say is tested as before")

    def test_a_broken_part_does_not_stop_the_others(self):
        with patch.dict(bench.TESTS, {"5": ("x", lambda: 1 / 0)}):
            self.assertFalse(bench.run("5"))
        self.assertIn("ZeroDivisionError", " ".join(self.said))
        self.assertIn("NOT RIGHT YET", self.said[-1])

    def test_everything_missing_is_reported_not_raised(self):
        with patch.object(bench, "shell", lambda *a, **k: ""):
            bench.run("1")
        self.assertIn("no speaker is connected", " ".join(self.said))


class Laptop(unittest.TestCase):
    def test_everything_it_imports_is_sent_and_nothing_secret(self):
        import tarfile

        import test_pi
        with tarfile.open(fileobj=io.BytesIO(test_pi.bundle())) as tar:
            self.assertEqual(sorted(tar.getnames()), sorted(test_pi.FILES))
        text = (ROOT / "pi" / "bench.py").read_text(encoding="utf-8")
        for never in ("sudo", "credentials", "systemd-creds", "x-api-key"):
            self.assertNotIn(never, text)

    def test_each_line_is_on_screen_and_in_the_record_at_once(self):
        import test_pi
        screen, log = io.BytesIO(), io.StringIO()
        test_pi.follow(io.BytesIO("één\nPASSED\n".encode()), log, screen)
        self.assertEqual((log.getvalue(), screen.getvalue().decode()), ("één\nPASSED\n",) * 2)


if __name__ == "__main__":
    unittest.main()
