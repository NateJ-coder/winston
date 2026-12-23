"""The Pi's hardware test, on made-up signals, and what the laptop does with its report. No Pi, sound or camera."""
import array
import base64
import io
import math
import sys
import tempfile
import unittest
import wave
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / "pi"), str(ROOT / "Winston" / "tools")]
import hardware_check as pi  # noqa: E402
import test_pi as laptop  # noqa: E402


def tone(db, frequency=700):
    """A note of this loudness on top of the slow rumble and offset these microphones have."""
    top = 2 ** 31 * 10 ** (db / 20) * math.sqrt(2)
    return array.array("i", (int(top * math.sin(2 * math.pi * frequency * i / pi.RATE) + 4e6 * math.sin(2 * math.pi * 40 * i / pi.RATE) + 5e6) for i in range(pi.RATE)))


def touches(at, seconds, idle):
    now = [0.0]
    return pi.watch(seconds, idle, read=lambda: any(a <= now[0] < b for a, b in at) != idle, clock=lambda: now[0], nap=lambda s: now.__setitem__(0, now[0] + s))


class Microphones(unittest.TestCase):
    def test_loudness_ignores_the_rumble(self):
        self.assertAlmostEqual(pi.level(pi.cleaned(tone(-40))), -40, delta=1.5)

    def test_the_card_is_found_and_a_camera_is_not_taken_for_it(self):
        self.assertEqual(pi.mic_card("card 2: sndrpigooglevoi [snd_rpi_googlevoicehat_soundcar], device 0"), "2")
        self.assertFalse(pi.mic_card("card 0: Camera [Web Camera], device 0"))

    def test_verdicts(self):
        good = [ok for _, ok, _ in pi.judge_mics((-60, -60), (-30, -45), (-45, -30), (-50, -49))]
        dead = [ok for _, ok, _ in pi.judge_mics((-200, -60), (-200, -45), (-200, -30), (-200, -49))]
        self.assertEqual((good, dead), ([True] * 3, [False, True, False]))
        self.assertIn("swapped", pi.judge_mics((-60, -60), (-45, -30), (-30, -45), (-50, -49))[2][2])

    def test_the_recording_can_be_played(self):
        with wave.open(io.BytesIO(pi.voice_file(tone(-50), tone(-52)))) as w:
            self.assertEqual((w.getnchannels(), w.getframerate(), w.getsampwidth()), (1, 16000, 2))


class Touch(unittest.TestCase):
    def test_taps_are_counted_whichever_way_the_pin_rests(self):
        for idle in (True, False):
            self.assertTrue(pi.judge_taps(2, touches([(1, 1.1), (1.3, 1.4)], 4, idle))[0])
            self.assertFalse(pi.judge_taps(1, touches([], 4, idle))[0])
            self.assertTrue(pi.judge_taps("hold", touches([(1, 3)], 5, idle))[0])
            self.assertFalse(pi.judge_taps("hold", touches([(1, 1.5), (1.6, 3)], 5, idle))[0])


class Camera(unittest.TestCase):
    def test_verdicts(self):
        compile(pi.CAMERA, "camera", "exec")
        self.assertTrue(pi.judge_still([90, 0, .1, 1280, 720, 110, 200])[0])
        self.assertIn("dark", pi.judge_still([90, 0, .1, 1280, 720, 9, 200])[1])
        self.assertTrue(pi.judge_moved([270, 0, .05])[0])
        self.assertFalse(pi.judge_moved([100, 3, 2.0])[0])


class Laptop(unittest.TestCase):
    def test_steps_are_spoken_and_only_the_two_files_are_kept(self):
        spoken = []
        speaker = type("Speaker", (), {"say": lambda _, text: spoken.append(text)})()
        with tempfile.TemporaryDirectory() as folder:
            laptop.OUT = Path(folder)
            photo = base64.b64encode(b"picture").decode()
            log = io.StringIO()
            self.assertFalse(laptop.follow(["SAY Tap it once."], speaker, log))
            self.assertTrue(laptop.follow([f"FILE photo.jpg {photo}", f"FILE ../evil.cmd {photo}", "RESULT everything passed"], speaker, log))
            self.assertEqual([p.name for p in Path(folder).iterdir()], ["photo.jpg"])
        self.assertEqual(spoken, ["Tap it once."])
        self.assertNotIn(photo, log.getvalue())


if __name__ == "__main__":
    unittest.main()
