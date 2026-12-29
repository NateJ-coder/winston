"""Voices made for Winston from a description, with a stand-in for ElevenLabs. Nothing is sent, and nothing is played."""
import base64
import io
import json
import sys
import tempfile
import threading
import time
import unittest
import urllib.error
from pathlib import Path
from unittest.mock import Mock, patch

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "pi"))
import winston_talk as t  # noqa: E402
import winston_voicemaker as m  # noqa: E402
from winston_job_gate import Gate  # noqa: E402

LABELS = {"language": "en", "gender": "male", "accent": "british", "age": "middle aged"}


class Clock:
    now = 1798450000.0

    def __call__(self):
        return self.now


class ElevenLabs:
    """What the account holds, and every request made of it."""

    def __init__(self):
        self.sent, self.voices, self.refuse, self.count = [], [{"voice_id": "stock1", "name": "Stock", "labels": LABELS}], None, 0

    def __call__(self, request, timeout):
        body = json.loads(request.data) if request.data else None
        self.sent.append((request.full_url.split("/v1/")[1], body))
        assert request.headers["Xi-api-key"] == "KEY"
        if self.refuse and body is not None:
            raise urllib.error.HTTPError(request.full_url, self.refuse, "no", {}, None)
        path = self.sent[-1][0]
        if path == "models":
            return io.BytesIO(json.dumps([{"model_id": "eleven_flash_v2_5"}]).encode())
        if path == "voices":
            return io.BytesIO(json.dumps({"voices": self.voices}).encode())
        if path == "text-to-voice/design":
            self.count += 1
            previews = [{"generated_voice_id": f"gen{self.count}x{n}", "audio_base_64": base64.b64encode(bytes([n]) * 2048).decode()} for n in (1, 2, 3)]
            return io.BytesIO(json.dumps({"previews": previews, "text": body["text"]}).encode())
        if path == "text-to-voice":
            voice = "voice-" + body["generated_voice_id"]
            self.voices.append({"voice_id": voice, "name": body["voice_name"], "labels": body["labels"]})
            return io.BytesIO(json.dumps({"voice_id": voice}).encode())
        return io.BytesIO(b"\1\0" * 4000)                      # speech


class Making(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder, self.account, self.clock = Path(tmp.name), ElevenLabs(), Clock()
        self.maker = m.Maker("KEY", self.folder, opener=self.account, clock=self.clock)

    def test_the_six_are_one_type_and_copy_nobody(self):
        self.assertEqual(len(m.SIX), 6)
        for name, description in m.SIX.items():
            self.assertEqual(m.tidy(description), " ".join(description.split()), name)
            self.assertIn("English", description)
        self.assertGreaterEqual(len(m.LINE), 100)
        for wrong in ("Make him sound like the hotel manager from the film", "the voice of a famous actor, deep and slow", "an impression of my uncle Bob please"):
            with self.assertRaises(m.Problem):
                m.tidy(wrong)
        with self.assertRaises(m.Problem):
            m.tidy("deep")

    def test_the_six_are_made_once_and_running_again_costs_nothing(self):
        said = []
        first = self.maker.six(said.append)
        self.assertEqual(list(first["voices"]), list(m.SIX))
        self.assertEqual(first["new"], list(m.SIX))
        self.assertEqual(sum(path == "text-to-voice/design" for path, _ in self.account.sent), 6)
        kept = [body for path, body in self.account.sent if path == "text-to-voice"]
        self.assertEqual([b["labels"][m.LABEL] for b in kept], list(m.SIX))
        self.assertTrue(all(b["generated_voice_id"].endswith("x1") for b in kept), "the first sample of each is the one kept")
        self.assertIn("Making Quiet Valet…", said)
        before = len(self.account.sent)
        again = self.maker.six()
        self.assertEqual(again["new"], [])
        self.assertEqual([path for path, _ in self.account.sent[before:]], ["voices"], "only a free look at the account")

    def test_a_refusal_stops_at_once_and_says_why(self):
        self.account.refuse = 401
        with self.assertRaises(m.Problem) as told:
            self.maker.six()
        self.assertIn("Voices: Write", str(told.exception))
        self.assertEqual(sum(body is not None for _, body in self.account.sent), 1, "one refusal, and no second try")
        self.account.refuse = 402
        with self.assertRaises(m.Problem) as told:
            self.maker.describe("An older English man, dry and slow, with a low voice.")
        self.assertIn("no credit", str(told.exception))

    def test_his_own_description_gives_samples_and_only_the_one_he_picks_is_kept(self):
        found = self.maker.describe("An older English man, dry and slow, with a low voice.")
        self.assertEqual(found, {"samples": ["own-1", "own-2", "own-3"], "left": 2})
        clips = sorted((self.folder / "made").glob("*.mp3"))
        self.assertEqual(len(clips), 3)
        self.assertTrue(Path(self.maker.sample("own-2")["clip"]).is_file())
        self.assertFalse([body for path, body in self.account.sent if path == "text-to-voice"], "nothing is kept until he picks")
        voice = self.maker.choose("own-2", "Your own")
        self.assertEqual(voice, "voice-gen1x2")
        self.assertEqual(self.maker.made(), {"Your own": "voice-gen1x2"})
        self.assertFalse(list((self.folder / "made").glob("*.mp3")), "the samples he didn't take are gone")
        with self.assertRaises(m.Problem):
            self.maker.sample("own-1")

    def test_three_tries_a_day_and_a_failed_one_counts(self):
        words = "An older English man, dry and slow, with a low voice."
        self.maker.describe(words)
        self.account.refuse = 429
        with self.assertRaises(m.Problem):
            self.maker.describe(words)
        self.account.refuse = None
        self.assertEqual(self.maker.describe(words)["left"], 0)
        with self.assertRaises(m.Problem) as told:
            self.maker.describe(words)
        self.assertIn("limit", str(told.exception))
        self.assertEqual(sum(path == "text-to-voice/design" for path, _ in self.account.sent), 3)
        self.clock.now += 86400
        self.assertEqual(self.maker.left(), 3)

    def test_the_voice_he_chose_is_the_one_winston_speaks_with(self):
        self.maker.six()
        played = []

        def player():
            p = Mock(returncode=0)
            p.poll.return_value = 0
            p.stdin.write.side_effect = played.append
            return p
        voice = t.Voice("KEY", self.folder, opener=self.account, player=player, clock=self.clock)
        self.assertEqual(list(voice.made()), list(m.SIX))
        wanted = voice.made()["Night Porter"]
        self.assertEqual(voice.choose(wanted, "Stock"), wanted)
        self.assertEqual(voice.choose("Night Porter", ""), wanted, "by name too")
        self.assertTrue(voice.say("Good morning.", wanted))
        self.assertIn(f"text-to-speech/{wanted}/stream", self.account.sent[-1][0])


class Asked(unittest.TestCase):
    """The PC asks the Pi's gate; the gate asks the talking program through a file; the key stays there."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.jobs, self.clock = Path(tmp.name), Clock()
        for name in ("events", "talk", "preferences"):
            (self.jobs / name).mkdir()
        self.account, self.played = ElevenLabs(), []
        own = Path(tmp.name) / "own"
        own.mkdir()

        def player():
            p = Mock(returncode=0)
            p.poll.return_value = 0
            p.stdin.write.side_effect = self.played.append
            return p
        self.voice = t.Voice("KEY", own, opener=self.account, player=player, clock=self.clock)
        mic = Mock(problem="")
        mic.closed, mic.deaf = threading.Event(), threading.Event()
        mic.lent.return_value, mic.next.return_value = False, None
        mind = Mock()
        mind.news.return_value = {"items": []}
        self.talk = t.Talk(mic, lambda both: {}, mind, self.voice, None, self.jobs, clock=self.clock)
        self.gate = Gate(self.jobs, "fixture")
        t.write(self.jobs / "talk" / "state.json", {"state": "waiting", "at": time.time()})
        self.over = threading.Event()

        def loop():
            while not self.over.is_set():
                self.clock.now = time.time()
                self.talk._voices()
                time.sleep(.02)
        self.runner = threading.Thread(target=loop, daemon=True)
        self.runner.start()
        self.addCleanup(lambda: (self.over.set(), self.runner.join(2)))

    def ask(self, **what):
        return self.gate.handle({"op": "voices", **what})

    def test_welcome_gets_the_voices_hears_one_and_keeps_his_own(self):
        self.assertEqual(self.gate.handle({"op": "voice_status"})["catalog"], [])
        with patch.dict(Gate.VOICE_WAITS, {"six": 20}):
            made = self.ask(do="six")
        self.assertTrue(made["ok"], made)
        self.assertEqual([v["name"] for v in made["voices"]], list(m.SIX))
        status = self.gate.handle({"op": "voice_status"})
        self.assertTrue(status["preview"] and all(v["playable"] for v in status["catalog"]) and len(status["catalog"]) == 6)
        self.assertTrue(self.gate.handle({"op": "voice_preview", "voice": status["catalog"][2]["id"]})["ok"])
        self.assertTrue(self.played, "the line was spoken in that voice")
        self.assertFalse(self.gate.handle({"op": "voice_preview", "voice": "somebody-elses-voice"})["ok"])

        found = self.ask(do="describe", description="An older English man, dry and slow, with a low voice.")
        self.assertEqual((found["ok"], found["samples"], found["left"]), (True, ["own-1", "own-2", "own-3"], 2))
        with patch.object(t.subprocess, "run", return_value=Mock(stdout=b"\1\0" * 9000)):
            self.assertTrue(self.gate.handle({"op": "voice_preview", "voice": "own-2"})["ok"])
        kept = self.ask(do="choose", voice="own-2")
        self.assertEqual(kept["voice"], "voice-gen7x2")
        self.assertIn({"id": "voice-gen7x2", "name": "Your own"}, kept["voices"])
        refused = self.ask(do="describe", description="Make him sound like the man from the film")
        self.assertFalse(refused["ok"])
        self.assertIn("copy", refused["error"])

    def test_the_list_of_voices_survives_a_bad_moment_and_is_fetched_when_it_is_missing(self):
        with patch.dict(Gate.VOICE_WAITS, {"six": 20}):
            self.assertTrue(self.ask(do="six")["ok"])
        listed = self.jobs / "talk" / "voices-list.json"
        listed.unlink()                                   # the talking program started before the voices were made
        status = self.gate.handle({"op": "voice_status"})
        self.assertEqual([v["name"] for v in status["catalog"]], list(m.SIX))
        with patch.object(self.voice, "made", return_value={}):          # the voice account can't be read for a moment
            self.talk._tell_voices()
            self.assertLess(self.talk._voices_told, self.clock() - 200)   # it looks again within a minute
        self.assertEqual(len(json.loads(listed.read_text())["voices"]), 6)
        self.assertEqual(len(self.gate.handle({"op": "voice_status"})["catalog"]), 6)

    def test_only_what_is_asked_properly_gets_through(self):
        for wrong in ({"do": "delete"}, {"do": "describe"}, {"do": "describe", "description": "x" * 1001}, {"do": "list", "key": "x"},
                      {"do": "choose", "voice": ""}, {"do": "play", "voice": 3}):
            self.assertEqual(self.ask(**wrong), {"ok": False, "error": "unknown request"}, wrong)
        t.write(self.jobs / "talk" / "state.json", {"state": "off", "at": time.time()})
        self.assertEqual(self.ask(do="list"), {"ok": False, "error": "My voice isn't running"})
        self.assertFalse(self.gate.handle({"op": "voice_status"})["preview"])


if __name__ == "__main__":
    unittest.main()
