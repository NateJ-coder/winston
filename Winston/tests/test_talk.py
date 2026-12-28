"""Talking at the desk, with stand-in microphones, words, mind and voice. Nothing is recorded, sent or spoken here."""
import datetime as dt
import io
import json
import os
import sys
import tempfile
import threading
import time
import types
import unittest
import urllib.error
from pathlib import Path
from unittest.mock import Mock, patch

import numpy as np

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "pi"))
import winston_talk as t  # noqa: E402

NOON = dt.datetime(2026, 12, 28, 12, 30).timestamp()


class Clock:
    now = NOON

    def __call__(self):
        return self.now


class Desk(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.jobs = Path(tmp.name)
        for name in ("events", "talk", "preferences"):
            (self.jobs / name).mkdir()
        self.clock, self.said, self.shown = Clock(), [], []
        self.mic = Mock(problem="")
        self.mic.closed, self.mic.deaf = threading.Event(), threading.Event()
        self.mic.lent.return_value = False
        self.mind = Mock()
        self.mind.say.return_value = True
        self.answers = []
        self.mind.news.side_effect = lambda: {"items": [self.answers.pop(0)] if self.answers and self.mind.say.called else [], "last": 1}
        self.voice = Mock()
        self.voice.say.side_effect = lambda text, *a, **k: self.said.append(text) or True
        self.him = Mock(return_value=True)
        self.words = {"status": "heard", "text": ""}
        self.talk = t.Talk(self.mic, lambda both: dict(self.words), self.mind, self.voice, self.him, self.jobs,
                           packs=lambda manner: t.Pack(manner, places=(ROOT / "pi" / "packs",), pick=lambda ways: ways[0]), clock=self.clock,
                           say_on_pc=lambda text, done=False, first=True: self.shown.append((text, done)))
        quick = patch.object(t.time, "sleep", side_effect=lambda seconds: setattr(self.clock, "now", self.clock.now + seconds))
        quick.start()
        self.addCleanup(quick.stop)

    def prefs(self, **chosen):
        (self.jobs / "preferences" / "pc.json").write_text(json.dumps({"name": "Craige", "manner": "butler", "voice": "", "quiet": False, "at": 1, **chosen}))

    # ---- the one question an update asks
    def offer(self, key="a" * 32, age=0):
        (self.jobs / "talk" / "update.json").write_text(json.dumps({"id": key, "at": self.clock() - age}))
        self.talk._update_question()

    def told_pc(self):
        rows = [json.loads(p.read_text()) for p in (self.jobs / "events").glob("*.json")]
        for path in (self.jobs / "events").glob("*.json"):
            path.unlink()
        return [r["payload"] for r in rows if r["kind"] == "update_answer"]

    def test_an_update_is_asked_in_fixed_words_and_a_yes_counts_only_in_his_voice(self):
        self.offer()
        self.assertEqual(self.said, ["Nate has an update for me. It takes about two minutes. Shall I install it now?"])
        self.hear("Yes please.")                                 # no name needed: he was just asked
        self.assertEqual(self.told_pc(), [{"ask": "a" * 32, "answer": "yes"}])
        self.assertIn("installing it now", self.said[-1])
        self.mind.say.assert_not_called()
        self.offer()                                             # the same question isn't asked twice
        self.assertEqual(len([x for x in self.said if "Shall I" in x]), 1)
        for him in (Mock(return_value=False), None):             # somebody else, or no voice learned yet
            self.talk.verify = him
            self.offer(key=os.urandom(16).hex())
            self.hear("Yes, go ahead")
            self.assertEqual(self.told_pc()[0]["answer"], "unsure")
            self.assertIn("press Install on the card", self.said[-1])

    def test_an_update_yes_is_only_the_very_next_thing_and_only_for_half_a_minute(self):
        self.offer()
        self.answers[:] = ["It is noon."]
        self.hear("What time is it?")                            # something else: an ordinary question, and the update's is over
        self.assertEqual(self.told_pc(), [])
        self.mind.say.assert_called_once()
        self.hear("Yes")
        self.assertEqual(self.told_pc(), [])
        self.offer(key="b" * 32)
        self.clock.now += 40
        self.talk.open_until = self.clock.now + 5
        self.hear("Yes")
        self.assertEqual(self.told_pc(), [])
        for n, (words, answer) in enumerate((("No thank you", "no"), ("Not now", "no"), ("Do it tonight", "tonight"))):
            self.talk.open_until = 0
            self.offer(key=f"{n}" * 32)
            self.hear(words)
            self.assertEqual(self.told_pc()[0]["answer"], answer, words)

    def test_an_update_is_not_asked_when_quiet_closed_resting_talking_or_late(self):
        self.prefs(quiet=True)
        self.offer("1" * 32)
        self.prefs()
        self.talk.wanted = False
        self.offer("2" * 32)
        self.talk.wanted = True
        self.talk.stay()
        self.offer("3" * 32)
        self.talk.open_until = 0
        self.offer("4" * 32, age=60)
        with patch.object(self.talk, "resting", return_value=True):
            self.offer("5" * 32)
        self.offer("../../x")
        self.assertEqual(self.said, [])

    def test_the_pc_learns_when_he_or_somebody_else_was_heard_and_never_the_words(self):
        self.hear("Winston, what time is it?")
        self.talk._tell()
        state = json.loads((self.jobs / "talk" / "state.json").read_text())
        self.assertEqual(set(state["who"]), {"him"})
        self.him.return_value = False
        self.hear("Winston, and tomorrow?")
        self.talk._tell()
        self.assertEqual(set(json.loads((self.jobs / "talk" / "state.json").read_text())["who"]), {"him", "other"})
        self.assertNotIn("tomorrow", json.dumps(json.loads((self.jobs / "talk" / "state.json").read_text())))

    def test_online_listening_only_when_chosen_and_only_for_him(self):
        asked = []

        def online(both):
            asked.append(1)
            if online.fails:
                raise OSError("no internet")
            return {"status": "heard", "text": "Winston, phone Zerilda about the geyser."}
        online.fails = False
        self.talk.online = online
        self.hear("Winston, find the router about the Giza")
        self.assertEqual(asked, [])
        (self.jobs / "talk" / "hearing.json").write_text(json.dumps({"online": True}))
        self.talk.open_until = 0
        self.hear("the neighbours are loud tonight")
        self.assertEqual(asked, [], "not said to Winston, so it stays here")
        self.hear("Winston, find the router about the Giza")
        self.assertEqual((len(asked), self.mind.say.call_args[0][0]), (1, "phone Zerilda about the geyser"))
        online.fails = True
        self.hear("Winston, find the router about the Giza")
        self.assertEqual(self.mind.say.call_args[0][0], "find the router about the Giza")

    def test_what_goes_to_elevenlabs(self):
        import io
        import urllib.error

        import winston_ears as e
        sent = []

        class Reply(io.BytesIO):
            pass

        def opener(request, timeout):
            sent.append(request)
            return Reply(b'{"text": " Phone  Zerilda "}')
        names = self.jobs / "names.json"
        names.write_text(json.dumps({"people": ["Zerilda", "bad{term}"], "words": ["geyser"]}))
        ears = e.Online("k", self.jobs, names, opener, self.clock)
        self.assertEqual(ears.words(np.zeros(16000 * 3, "float32")), {"status": "heard", "text": "Phone Zerilda"})
        body = sent[0].data
        self.assertEqual((sent[0].full_url, sent[0].headers["Xi-api-key"]), ("https://api.elevenlabs.io/v1/speech-to-text", "k"))
        self.assertIn(b'name="keyterms"\r\n\r\nZerilda\r\n', body)
        self.assertNotIn(b"bad{", body)
        self.assertGreater(len(body), 96000)
        ears.DAILY = 5
        with self.assertRaisesRegex(e.Unavailable, "limit"):
            ears.words(np.zeros(16000 * 3, "float32"))
        self.assertEqual(len(sent), 1)

        def refuse(request, timeout):
            raise urllib.error.HTTPError("u", 401, "no", {}, None)
        with self.assertRaisesRegex(e.Unavailable, "allowed to listen"):
            e.Online("k", self.jobs, names, refuse, lambda: self.clock.now + 90000).words(np.zeros(16000, "float32"))

    def hear(self, text, status="heard"):
        self.words = {"status": status, "text": text}
        self.mic.next.return_value = (np.zeros((10, 2)), 2.0)
        self.talk.step(0)

    # ---- his name
    def test_what_is_not_for_him_goes_nowhere(self):
        self.hear("Zerilda, did the plumber phone back?")
        self.mind.say.assert_not_called()
        self.him.assert_not_called()
        self.assertEqual(self.said, [])

    def test_his_name_and_a_request_in_one_line(self):
        self.answers = ["I’ve queued the search on your PC."]
        self.hear("Winston, find the Azores levy statement.")
        self.mind.say.assert_called_once_with("find the Azores levy statement", True)
        self.assertEqual(self.said, ["I’ve queued the search on your PC."])

    def test_after_an_answer_he_can_go_on_without_the_name_for_a_while(self):
        self.answers = ["One.", "Two."]
        self.hear("Winston, what's on today?")
        self.hear("And tomorrow?")
        self.assertEqual(self.mind.say.call_count, 2)
        self.clock.now += t.OPEN_SECONDS + 1
        self.hear("Pass me the salt")
        self.assertEqual(self.mind.say.call_count, 2)

    def test_only_his_name_gets_a_greeting_once_and_then_a_short_yes(self):
        self.prefs()
        self.hear("Winston?")
        self.hear("Winston")
        self.assertEqual(self.said, ["Good afternoon, Craige. How may I help?", "Yes, Craige?"])
        self.mind.say.assert_not_called()

    def test_enough_and_hush_end_it_and_mic_off_closes_the_microphones(self):
        self.answers = ["One."]
        self.hear("Winston, what's on today?")
        self.hear("Thank you.")
        self.assertEqual(self.said[-1], "Very good.")
        self.hear("Is the kettle on?")
        self.assertEqual(self.mind.say.call_count, 1)
        self.hear("Winston, mic off")
        self.mic.next.return_value = None
        self.talk.step(0)
        self.assertTrue(self.mic.closed.is_set())

    def test_an_unclear_line_is_asked_again_once(self):
        self.answers = ["One."]
        self.hear("Winston, what's on today?")
        self.hear("mumble mumble", "unsure")
        self.hear("mumble mumble", "unsure")
        self.assertEqual(sum("quite catch" in s for s in self.said), 1)
        self.assertEqual(self.mind.say.call_count, 1)

    # ---- quiet, taps and other people's microphones
    def test_quiet_on_the_pc_closes_the_microphones_and_the_mouth(self):
        self.prefs(quiet=True)
        self.answers = ["Your search is done."]
        self.mind.say("x", True)
        self.mic.next.return_value = None
        self.talk.step(0)
        self.assertTrue(self.mic.closed.is_set())
        self.assertEqual(self.said, [])
        self.assertIn(("Your search is done.", False), self.shown)            # on the screen instead

    def tap(self, do):
        t.write(self.jobs / "talk" / "ask.json", {"id": str(time.monotonic_ns()), "do": do, "at": self.clock()})
        self.mic.next.return_value = None
        self.talk.step(0)

    def test_one_tap_opens_and_the_next_one_closes(self):
        self.answers = ["One."]
        self.tap("toggle")
        self.assertEqual(json.loads((self.jobs / "talk" / "state.json").read_text())["state"], "open")
        self.hear("what's on today")                                    # no name needed after a tap
        self.mind.say.assert_called_once()
        self.tap("toggle")
        self.assertTrue(self.mic.closed.is_set())
        self.assertEqual(json.loads((self.jobs / "talk" / "state.json").read_text())["state"], "closed")
        self.tap("toggle")
        self.assertFalse(self.mic.closed.is_set())

    def test_the_listening_test_hears_one_line_and_answers_nothing(self):
        self.answers = ["One."]
        self.tap("toggle"); self.tap("toggle")                          # the microphones are closed
        self.assertTrue(self.mic.closed.is_set())
        self.tap("hear")
        self.assertFalse(self.mic.closed.is_set(), "they hear for the test, though he had closed them")
        before = len(self.said)
        self.hear("Winston, what's on today?")
        self.mind.say.assert_not_called()
        self.assertEqual(len(self.said), before, "nothing is said back during the test")
        self.mic.next.return_value = None
        self.talk.step(0)
        state = json.loads((self.jobs / "talk" / "state.json").read_text())
        self.assertEqual((state["heard"]["clear"], state["state"]), (True, "closed"))
        self.assertNotIn("what's on", json.dumps(state), "the words stay on the desk")
        self.assertTrue(self.mic.closed.is_set(), "and they are closed again afterwards")

    def test_a_line_typed_on_his_pc_joins_the_same_conversation_once(self):
        self.answers = ["Two things today."]
        t.write(self.jobs / "talk" / "typed.json", {"id": "typed-1", "text": "what's on today?", "at": self.clock()})
        self.mic.next.return_value = None
        self.talk.step(0)
        self.talk.step(0)
        self.mind.say.assert_called_once_with("what's on today?", True)
        t.write(self.jobs / "talk" / "typed.json", {"id": "typed-2", "text": "old", "at": self.clock() - 100})
        self.talk.step(0)
        self.mind.say.assert_called_once()

    def test_touching_him_while_he_speaks_stops_him(self):
        with patch.object(t.threading.Event, "wait", side_effect=[False, False, True]):
            before = {"touch-1.json"}
            with patch.object(self.talk, "_interrupts", side_effect=[before, before, before | {"touch-2.json"}]):
                (self.jobs / "events" / "touch-2.json").write_text(json.dumps({"kind": "touch_interrupt"}))
                self.talk._watch_for_a_tap(threading.Event())
        self.voice.stop.assert_called_once()

    def test_at_rest_the_microphones_close_until_his_case_is_touched(self):
        (self.jobs / "talk").mkdir(exist_ok=True)
        (self.jobs / "talk" / "rest.json").write_text(json.dumps({"resting": True}))
        self.assertTrue(self.talk.resting())
        self.assertEqual(self.talk._name(), "resting")
        (self.jobs / "talk" / "rest.json").write_text(json.dumps({"resting": False}))
        self.assertNotEqual(self.talk._name(), "resting")

    # ---- when things go wrong
    def test_without_the_voice_his_words_still_show_on_the_pc(self):
        self.voice.say.side_effect = t.VoiceProblem("today's speaking limit is used up")
        self.answers = ["Your meeting is at ten."]
        self.hear("Winston, when is my meeting?")
        self.assertIn(("Your meeting is at ten.", False), self.shown)
        self.assertEqual(self.talk.trouble, "today's speaking limit is used up")

    # ---- explaining what is on his screen
    def explain(self, *lines, walk="a" * 32):
        t.write(self.jobs / "talk" / "tell.json", {"walk": walk, "lines": list(lines), "at": self.clock()})
        self.mic.next.return_value = None
        self.talk.step(0)
        return json.loads((self.jobs / "talk" / "state.json").read_text())["telling"]

    def test_he_explains_line_by_line_once_and_the_page_can_follow(self):
        where = []
        self.voice.say.side_effect = lambda text, *a, **k: where.append(json.loads((self.jobs / "talk" / "state.json").read_text())["telling"]["line"]) or self.said.append(text) or True
        self.assertEqual(self.explain("First.", "Second."), {"walk": "a" * 32, "line": 1, "state": "done"})
        self.assertEqual((self.said, where, self.shown), (["First.", "Second."], [0, 1], []))
        self.talk.step(0)
        self.assertEqual(len(self.said), 2, "not said again")
        self.answers = ["Flats are the same."]
        self.hear("and what about flats?")
        self.mind.say.assert_called_once_with("and what about flats?", True)

    def test_stop_on_the_page_ends_it(self):
        def say(text, *a, **k):
            self.said.append(text)
            t.write(self.jobs / "talk" / "tell.json", {"walk": None, "at": self.clock()})
            return False
        self.voice.say.side_effect = say
        self.assertEqual(self.explain("First.", "Second.")["state"], "cut")
        self.assertEqual(self.said, ["First."])

    def test_a_tap_ends_it_and_does_not_open_the_microphones(self):
        self.voice.say.side_effect = lambda text, *a, **k: self.said.append(text) and False
        self.assertEqual(self.explain("First.", "Second.")["state"], "cut")
        self.tap("toggle") if hasattr(self, "tap") else t.write(self.jobs / "talk" / "ask.json", {"id": "tap-1", "do": "toggle", "at": self.clock()})
        self.talk.step(0)
        self.assertEqual(self.said, ["First."], "no greeting")
        self.assertFalse(self.talk.wanted)

    def test_without_a_voice_or_when_quiet_the_page_carries_on_alone(self):
        self.voice.say.side_effect = t.VoiceProblem("today's speaking limit is used up")
        self.assertEqual(self.explain("First.", "Second."), {"walk": "a" * 32, "line": 0, "state": "silent"})
        self.prefs(quiet=True)
        self.assertEqual(self.explain("First.", walk="b" * 32)["state"], "silent")
        self.voice.say.side_effect = lambda text, *a, **k: self.said.append(text) or True
        t.write(self.jobs / "talk" / "tell.json", {"walk": "d" * 32, "lines": ["Asked for."], "anyway": True, "at": self.clock()})
        self.talk.step(0)
        self.assertEqual(self.said, ["Asked for."], "a quiet evening doesn't stop what he asked for")

    def test_an_old_explanation_is_not_started_late(self):
        t.write(self.jobs / "talk" / "tell.json", {"walk": "c" * 32, "lines": ["Late."], "at": self.clock() - 60})
        self.mic.next.return_value = None
        self.talk.step(0)
        self.assertEqual(self.said, [])

    def test_a_mind_that_is_away_is_said(self):
        self.mind.say.side_effect = ConnectionRefusedError
        self.hear("Winston, when is my meeting?")
        self.assertIn("can't manage that", self.said[-1])

    def test_a_voice_that_is_not_his_is_passed_on_as_such(self):
        self.him.return_value = False
        self.answers = ["One."]
        self.hear("Winston, send the email to Antonio")
        self.mind.say.assert_called_once_with("send the email to Antonio", False)


class Manner(unittest.TestCase):
    def pack(self, name, **kw):
        return t.Pack(name, places=(ROOT / "pi" / "packs",), **kw)

    def test_every_pack_has_every_scene_and_only_known_sounds(self):
        scenes = set(self.pack("butler").data["lines"])
        for name in ("butler", "friendly", "brief"):
            data = json.loads((ROOT / "pi" / "packs" / f"{name}.json").read_text(encoding="utf-8"))
            self.assertEqual(set(data["lines"]), scenes, name)
            self.assertIn(data["voice"], __import__("winston_voices").SLOTS)
            for ways in data["lines"].values():
                for way in ways:
                    self.assertNotIn("[", t.SOUND.sub("", way))
                    self.assertNotIn("{", way.replace("{name}", ""))

    def test_the_manners_match_the_ones_in_welcome(self):
        text = (ROOT / "Winston" / "winston" / "preferences.py").read_text(encoding="utf-8")
        for name in ("butler", "friendly", "brief"):
            self.assertIn(f'"{name}": ("{self.pack(name).data["name"]}"', text)

    def test_a_pack_of_his_own_wins_and_a_strange_name_cannot_leave_the_folder(self):
        with tempfile.TemporaryDirectory() as own:
            (Path(own) / "friendly.json").write_text(json.dumps({"lines": {"yes": ["Speak, friend."]}}))
            mine = t.Pack("friendly", places=(Path(own), ROOT / "pi" / "packs"))
            self.assertEqual(mine.line("yes"), "Speak, friend.")
            self.assertTrue(mine.line("goodbye"))
        self.assertEqual(self.pack("../../etc/passwd").data["name"], "Discreet and formal")

    def test_no_name_leaves_no_gap(self):
        self.assertEqual(self.pack("brief").line("good_morning"), "Morning.")

    def test_he_disapproves_rarely_and_never_about_anything_serious(self):
        clock = Clock()
        judge = t.Judge(self.pack("friendly"), clock, chance=lambda: 0)
        self.assertEqual(judge.scene("find that bloody file"), "judging_rude")
        self.assertEqual(judge.scene("find that bloody file"), "")                  # not twice in a row
        clock.now += 3600
        self.assertEqual(judge.scene("the damn attorney wants his money"), "")
        judge.scene("where is the azores report")
        self.assertEqual(judge.scene("Where is the Azores report?"), "judging_again")
        plain = t.Judge(self.pack("brief"), clock, chance=lambda: 0)
        self.assertEqual(plain.scene("find that bloody file"), "")


class Speaking(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder, self.sent, self.played = Path(tmp.name), [], []
        self.models = [{"model_id": "eleven_v4_turbo"}, {"model_id": "eleven_flash_v2_5"}]

        def opener(request, timeout):
            self.sent.append(request)
            if request.full_url.endswith("/models"):
                return io.BytesIO(json.dumps(self.models).encode())
            if request.full_url.endswith("/voices"):
                labels = {"language": "en", "gender": "male", "accent": "british", "age": "middle aged"}
                return io.BytesIO(json.dumps({"voices": [{"voice_id": f"v{n}", "name": f"Voice {n}", "labels": labels} for n in range(3)]}).encode())
            return io.BytesIO(b"\1\0" * 5000)

        def player():
            p = Mock(returncode=0)
            p.poll.return_value = 0
            p.stdin.write.side_effect = self.played.append
            return p
        self.voice = t.Voice("KEY", self.folder, limit=60, opener=opener, player=player, clock=Clock(), lead_ms=0)
        self.player, self.opener = player, opener

    def test_a_moment_of_quiet_comes_before_his_first_word(self):
        """A Bluetooth speaker dozes and swallows the start of a sentence; 400 ms of silence wakes it."""
        voice = t.Voice("KEY", self.folder, limit=60, opener=self.opener, player=self.player, clock=Clock())
        self.assertTrue(voice.say("Hello."))
        self.assertEqual(self.played[0], b"\0" * (t.RATE * 2 * 400 // 1000))
        self.assertEqual(sum(map(len, self.played[1:])), 10000)

    def spoken(self):
        return [json.loads(r.data) for r in self.sent if r.data]

    def test_links_marks_and_stray_directions_are_not_read_out(self):
        said = t.speakable("**Yes** & [laughs wildly] see https://x.org/a?b=c. It's R1 250.50 [clears throat]", False)
        self.assertEqual(said, "Yes and see It's 1250.50 rand")
        self.assertEqual(t.speakable("[clears throat] Quite.", True), "[clears throat] Quite.")

    def test_sounds_are_dropped_for_a_model_that_would_read_them(self):
        self.models = [{"model_id": "eleven_flash_v2_5"}]
        self.voice.say("[clears throat] Quite.")
        self.assertEqual((self.spoken()[0]["text"], self.spoken()[0]["model_id"]), ("Quite.", "eleven_flash_v2_5"))

    def test_a_kept_phrase_is_paid_for_once(self):
        self.assertTrue(self.voice.say("At your service.", keep=True))
        self.assertTrue(self.voice.say("At your service.", keep=True))
        self.assertEqual((len(self.spoken()), self.voice.used()), (1, 16))
        self.assertEqual(sum(map(len, self.played)), 20000)

    def test_the_daily_limit_holds_and_a_new_day_starts_again(self):
        self.voice.say("a" * 50)
        with self.assertRaisesRegex(t.VoiceProblem, "limit"):
            self.voice.say("b" * 50)
        self.assertEqual(len(self.spoken()), 1)
        self.voice.clock.now += 86400
        self.assertTrue(self.voice.say("b" * 50))

    def test_his_own_voice_is_used_and_the_key_stays_out_of_the_address(self):
        self.voice.say("Hello.", voice="v2")
        self.assertIn("/text-to-speech/v2/stream", self.sent[-1].full_url)
        self.assertNotIn("KEY", self.sent[-1].full_url)

    def test_an_account_without_credit_is_named(self):
        self.voice.known()
        self.voice.open = Mock(side_effect=urllib.error.HTTPError("u", 402, "", {}, io.BytesIO()))
        with self.assertRaisesRegex(t.VoiceProblem, "no credit"):
            self.voice.say("Hello.")

    def test_stopped_halfway_is_not_kept(self):
        self.voice.known()
        self.voice.player = lambda: Mock(returncode=0, poll=Mock(return_value=None), stdin=Mock(write=Mock(side_effect=lambda piece: self.voice.stop())))
        self.assertFalse(self.voice.say("Hello there.", keep=True))
        self.assertFalse(list(self.folder.glob("phrases/*")))


class StandingIn(unittest.TestCase):
    """Piper: the free voice on the desk unit that takes over when Winston's own is out. A different voice, and she says so once a day."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        self.piper, self.own, self.played, self.asked_of_her, self.shown = root / "piper", root / "own", [], [], []
        self.own.mkdir()
        (self.piper / ".venv" / "bin").mkdir(parents=True)
        (self.piper / ".venv" / "bin" / "python").write_text("")
        (self.piper / "voice.onnx").write_bytes(b"model")
        (self.piper / "voice.onnx.json").write_text(json.dumps({"audio": {"sample_rate": 22050}}))

        def player():
            p = Mock(returncode=0)
            p.poll.return_value = 0
            p.stdin.write.side_effect = self.played.append
            return p

        def run(args, **how):
            maker = Mock(stdout=io.BytesIO(b"\2\0" * 3000))
            maker.poll.return_value = 0
            maker.stdin.write.side_effect = lambda words: self.asked_of_her.append((args, words))
            return maker
        self.voice = t.Voice("KEY", self.own, player=player, clock=Clock(), lead_ms=0, piper=self.piper, run=run)
        self.mind = Mock()
        self.mind._ask.return_value = {"ok": True}
        self.me = types.SimpleNamespace(voice=self.voice, mind=self.mind, clock=self.voice.clock,
                                        on_pc=lambda text, done=False, first=True: self.shown.append(text))

    def out(self, text, why="today's speaking limit is used up"):
        return t.Talk._stand_in(self.me, text, why)

    def said(self):
        return [words.decode().strip() for _args, words in self.asked_of_her]

    def test_she_says_who_she_is_once_a_day_and_then_just_answers(self):
        self.assertTrue(self.out("Your meeting is at ten."))
        self.assertTrue(self.out("It is in the boardroom."))
        self.assertEqual(self.said(), [t.HER_HELLO, "Your meeting is at ten.", "It is in the boardroom."])
        self.assertIn("-m", self.asked_of_her[0][0])
        self.assertEqual(sum(map(len, self.played)), 18000)
        self.voice.clock.now += 86400
        self.out("Good morning.")
        self.assertEqual(self.said()[-2:], [t.HER_HELLO, "Good morning."])

    def test_nate_is_told_once_and_the_note_on_his_screen_comes_once(self):
        self.out("One.")
        self.out("Two.")
        self.mind._ask.assert_called_once_with({"op": "limit", "what": "speaking aloud"})
        self.assertEqual(self.shown, ["You've reached today's speaking limit. I've WhatsApped Nate. Piper is standing in for my voice."])

    def test_without_her_the_note_says_the_answers_stay_on_the_screen(self):
        (self.piper / "voice.onnx").unlink()
        self.assertTrue(self.out("One."))
        self.assertEqual((self.said(), self.shown), ([], ["You've reached today's speaking limit. I've WhatsApped Nate. I'll answer on your screen until tomorrow."]))

    def test_when_the_service_is_only_out_of_reach_nobody_is_alerted(self):
        self.out("One.", "the voice service can't be reached (URLError)")
        self.assertEqual((self.said(), self.shown), ([t.HER_HELLO_AWAY, "One."], []))
        self.mind._ask.assert_not_called()

    def test_a_fault_at_the_speaker_silences_her_too(self):
        self.assertTrue(self.out("One.", "the speaker isn't answering"))
        self.assertEqual((self.said(), self.shown), ([], []))

    def test_a_voice_file_made_for_another_speed_is_not_used(self):
        (self.piper / "voice.onnx.json").write_text(json.dumps({"audio": {"sample_rate": 16000}}))
        self.assertFalse(self.voice.stand_in_ready())

    def test_she_is_a_different_voice_and_says_so(self):
        self.assertIn("Piper here", t.HER_HELLO)
        self.assertIn("standing in", t.HER_HELLO)


class Hearing(unittest.TestCase):
    def lines(self, plan, **flags):
        """plan: a string, one letter a tenth of a second: s speech, . quiet."""
        pieces = [np.full((10, 2), .5 if c == "s" else 1e-6, "float32") for c in ".." + plan]
        with tempfile.TemporaryDirectory() as folder:
            mic = t.Mic(lambda: iter(pieces), lambda p: float(np.abs(p).mean()), Path(folder) / "wanted")
            mic.closed.clear()
            if flags.get("lent"):
                mic.wanted.touch()
            if flags.get("deaf"):
                mic.deaf.set()
            mic._listen()
        found = []
        while line := mic.next(0):
            found.append(line[1])
        return found

    def test_lines_are_cut_at_the_pauses_and_short_ones_count(self):
        self.assertEqual(self.lines("....sssss.......ssssssssss........"), [.5, 1.0])

    def test_a_knock_is_not_a_line(self):
        self.assertEqual(self.lines("...s..........ss........"), [])

    def test_nothing_is_heard_while_he_speaks_or_the_microphones_are_lent(self):
        self.assertEqual(self.lines("...ssssssss........", deaf=True), [])
        self.assertEqual(self.lines("...ssssssss........", lent=True), [])


@unittest.skipUnless(hasattr(__import__("socket"), "AF_UNIX") and os.name == "posix", "needs the Pi's kind of socket")
class DeskLine(unittest.TestCase):
    """The socket between talking and the WhatsApp gateway, for real."""

    def setUp(self):
        import test_whatsapp_pilot as pilot
        self.pilot = pilot.Pilot("test_maintainer_and_cancellation")
        self.pilot.setUp()
        self.addCleanup(self.pilot.doCleanups)
        import winston_whatsapp
        self.gateway = self.pilot.gateway
        self.path = Path(tempfile.mkdtemp()) / "desk.sock"
        server = winston_whatsapp.open_desk(self.gateway, self.path)
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        self.mind = t.Mind(str(self.path))
        self.mind.news()

    def ask(self, text, him=True):
        self.assertTrue(self.mind.say(text, him))
        self.gateway.process_one()
        return " ".join(self.mind.news()["items"])

    def test_a_limit_reached_at_the_desk_goes_to_nate_once_a_day_in_approved_words(self):
        import winston_maintenance as m
        self.enterContext(patch.dict(os.environ, {"WINSTON_NATE_TEMPLATES": "1"}))
        with self.gateway.store.connect() as db:
            self.assertFalse(self.mind._ask({"op": "limit", "what": "lookups"})["ok"])           # Nate isn't set to get alerts yet: nothing is queued, nothing breaks
            db.execute("UPDATE contacts SET events=? WHERE role='maintainer'", (json.dumps(list(m.EVENTS)),))
        self.assertEqual(self.mind._ask({"op": "limit", "what": "speaking aloud"})["state"], "queued")
        self.assertEqual(self.mind._ask({"op": "limit", "what": "speaking aloud"})["state"], "already recorded")
        with self.gateway.store.connect() as db:
            row = dict(db.execute("SELECT * FROM outbox WHERE body LIKE 'Winston limit:%'").fetchone())
        self.assertEqual((row["role"], row["kind"]), ("maintainer", "maintenance"))
        self.assertEqual(m.template(row), (m.TEMPLATES["limit"], {"1": m.NAME, "2": "speaking aloud"}))
        self.assertFalse(self.mind._ask({"op": "limit", "what": "!!"})["ok"])

    def test_the_other_notes_to_nate_have_approved_words_too(self):
        import winston_maintenance as m
        self.enterContext(patch.dict(os.environ, {"WINSTON_NATE_TEMPLATES": "1"}))
        bug = {"event": "maintenance_incident", "body": "Winston technical alert: a PC job failed or was rejected. Reference: technical-job/j1. No client content included."}
        self.assertEqual(m.template(bug), (m.TEMPLATES["bug"], {"1": m.NAME, "2": "a PC job failed or was rejected (reference technical-job/j1)."}))
        note = {"event": "operator_feedback", "body": "Craige asked me to let you know: the printer is out of toner"}
        self.assertEqual(m.template(note), (m.TEMPLATES["message"], {"1": m.NAME, "2": "the printer is out of toner"}))
        self.assertIsNone(m.template({"event": "maintenance_daily", "body": "Daily report"}))
        for said in ("Let Nate know the printer is out", "tell Nate that the printer is out", "Send Nate a message saying the printer is out", "message Nate: the printer is out"):
            self.assertEqual(m.PREFIX.sub("", said, count=1), "the printer is out", said)
        self.assertIsNone(m.PREFIX.match("tell me about Nate"))

    def test_only_its_own_user_can_open_it(self):
        self.assertEqual(self.path.stat().st_mode & 0o777, 0o600)

    def test_it_is_the_same_mind_and_nothing_goes_to_twilio(self):
        self.gateway.dialogue = Mock()
        self.gateway.dialogue.plan.return_value = ("search_files", {"query": "Azores"})
        self.assertIn("queued the search", self.ask("find the Azores file"))
        self.assertTrue(self.gateway.dialogue.plan.call_args.kwargs["spoken"])
        self.assertTrue(self.ask("stop"))
        self.pilot.provider.messages.create.assert_not_called()

    def test_old_answers_are_not_read_out_again(self):
        self.ask("status")
        self.assertEqual(self.mind.news()["items"], [])
        fresh = t.Mind(str(self.path))
        self.assertEqual(fresh.news()["items"], [])

    def test_send_needs_his_own_voice(self):
        self.gateway.dialogue = Mock()
        self.gateway.dialogue.plan.return_value = ("write_email", {"to": "Antonio", "subject": "Hi", "message": "Hello Antonio"})
        with patch("winston_whatsapp.submit_email", return_value={"job_id": "job-1"}) as submit:
            self.assertIn("only draft it", self.ask("send an email to Antonio saying hello", him=False))
            self.assertEqual(submit.call_args.args[3], "unknown voice")
            self.ask("send an email to Antonio saying hello", him=True)
            self.assertEqual(submit.call_args.args[3], "his voice")

    def test_a_web_answer_is_spoken_without_links(self):
        import winston_whatsapp
        found = self.pilot.FOUND
        self.gateway.dialogue = Mock(key="k")
        self.gateway.dialogue.plan.return_value = ("look_up_online", {"question": "What is the repo rate?"})
        with patch.object(winston_whatsapp.lookup_web, "search", return_value=found):
            self.ask("what's the repo rate")
            self.gateway.look_up()
            self.gateway._looking.join(5)
            said = " ".join(self.mind.news()["items"])
        self.assertEqual(said, "The example rate is 9.99%. That's according to South African Reserve Bank.")


@unittest.skipUnless(os.name == "posix", "installs on the Pi only")
class Installing(unittest.TestCase):
    def setUp(self):
        import shutil
        import install_talk
        self.module = install_talk
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root, self.stage, self.calls, self.said = Path(tmp.name) / "pi", Path(tmp.name) / "stage", [], []
        self.stage.mkdir()
        sys.path.insert(0, str(ROOT / "Winston" / "tools"))
        import setup_talk
        for name in setup_talk.FILES:                         # exactly what the laptop sends
            shutil.copy(ROOT / "pi" / name, self.stage / Path(name).name)
        for name, text in (("opt/winston/ears/model/model.bin", "x"), ("opt/winston/whatsapp/current/winston_whatsapp.py", "def open_desk(): pass"),
                           ("etc/winston/credentials.encrypted/ELEVENLABS_API_KEY", "x"), ("etc/systemd/system/x", ""), ("var/lib/winston/jobs/x", ""), ("var/lib/winston/voiceid/voice.json", "{}")):
            (self.root / name).parent.mkdir(parents=True, exist_ok=True)
            (self.root / name).write_text(text)
        self.starts = True

        def run(what, **kw):
            self.calls.append(what)
            if what[:2] == ["systemctl", "restart"] and self.starts:
                t.write(self.root / "var/lib/winston/jobs/talk/state.json", {"state": "waiting", "at": time.time() + 1, "mic": ""})
            return Mock(returncode=0)
        here = patch.object(install_talk, "HERE", self.stage)
        here.start()
        self.addCleanup(here.stop)
        self.installer = install_talk.Installer(self.root, run, self.said.append, uid=1000, patience=1.5)

    def test_it_installs_everything_the_program_imports(self):
        self.installer.apply(5000)
        place = self.root / "opt/winston/talk/current"
        self.assertTrue((place / "packs" / "friendly.json").is_file())
        unit = (self.root / "etc/systemd/system/winston-talk.service").read_text()
        self.assertNotIn("@UID@", unit)
        self.assertIn("/run/user/1000", unit)
        self.assertIn("WINSTON_VOICE_DAILY=5000", unit)
        self.assertEqual((self.root / "var/lib/winston/voiceid/voice.json").stat().st_mode & 0o777, 0o640)
        import subprocess
        ran = subprocess.run([sys.executable, "-c", "import winston_talk, winston_ears, winston_voiceid, winston_voices; print(winston_talk.Pack('friendly').data['name'])"],
                             cwd=place, capture_output=True, text=True)
        self.assertEqual(ran.stdout.strip(), "Warm and dry", ran.stderr)

    def test_one_that_does_not_start_is_taken_back(self):
        self.starts = False
        with self.assertRaises(self.module.Problem):
            self.installer.apply()
        self.assertFalse((self.root / "etc/systemd/system/winston-talk.service").exists())
        self.assertFalse((self.root / "opt/winston/talk/current").exists())

    def test_it_waits_for_the_steps_before_it(self):
        (self.root / "opt/winston/ears/model/model.bin").unlink()
        with self.assertRaisesRegex(self.module.Problem, "speech model"):
            self.installer.apply()


class WhileBusy(unittest.TestCase):
    """A tap and the PC's view of the microphones must not wait for Winston to finish what he is doing."""
    setUp, prefs = Desk.setUp, Desk.prefs

    def tap(self, do):
        (self.jobs / "talk" / "ask.json").write_text(json.dumps({"id": os.urandom(8).hex(), "do": do, "at": self.clock()}))

    def state(self):
        return json.loads((self.jobs / "talk" / "state.json").read_text())

    def busy_with(self, during):
        """He says something; while Winston is working out the words, `during` runs, the way the pulse would."""
        self.prefs()
        self.words = {"status": "heard", "text": "Winston, what is the levy at Azores?"}
        real = self.talk.ears

        def slow(both):
            during()
            return real(both)
        self.talk.ears = slow
        self.mic.next.return_value = (np.zeros(16000, dtype="float32"), 1.0)
        self.talk.step(0)

    def test_the_pc_is_kept_told_while_he_is_busy(self):
        seen = []

        def during():
            self.clock.now += 200                         # a long answer: the PC gives up on anything older than 90 seconds
            self.talk._asked_by_tap(busy=True)
            self.talk._tell()
            seen.append(self.state())
        self.answers = ["It is nine hundred rand."]
        self.busy_with(during)
        self.assertEqual(seen[0]["state"], "open")
        self.assertGreater(seen[0]["at"], NOON + 199)
        self.assertEqual(self.said[-1], "It is nine hundred rand.")

    def test_a_tap_while_he_is_busy_closes_the_microphones_at_once_and_stops_his_voice(self):
        def during():
            self.tap("toggle")
            self.talk._asked_by_tap(busy=True)
            self.talk._tell()
            self.assertEqual(self.state()["state"], "closed")
        self.answers = ["It is nine hundred rand."]
        self.busy_with(during)
        self.assertTrue(self.mic.closed.is_set())
        self.voice.stop.assert_called()
        self.assertEqual(self.said, [])                   # what he said as he tapped is dropped, unheard
        self.mind.say.assert_not_called()
        self.mic.next.return_value = None
        self.tap("toggle")                                # and the next tap opens them again, with a greeting
        self.talk.step(0)
        self.assertFalse(self.mic.closed.is_set())
        self.assertEqual(self.state()["state"], "open")
        self.assertEqual(len(self.said), 1)

    def test_a_tap_during_the_wait_for_an_answer_ends_it(self):
        self.prefs()
        self.words = {"status": "heard", "text": "Winston, what is the levy at Azores?"}
        self.mic.next.return_value = (np.zeros(16000, dtype="float32"), 1.0)
        polls = []

        def news():
            polls.append(1)
            if len(polls) == 3:
                self.tap("close")
                self.talk._asked_by_tap(busy=True)
            return {"items": [], "last": 1}
        self.mind.news.side_effect = news
        self.talk.step(0)
        self.assertLess(len(polls), 6)
        self.assertFalse(self.talk.wanted)
        self.assertFalse(self.talk.busy)

    def test_the_pulse_runs_only_while_he_is_busy_and_survives_a_stumble(self):
        over, calls = threading.Event(), []
        with patch.object(self.talk, "_asked_by_tap", side_effect=lambda busy=False: calls.append(busy) or (_ for _ in ()).throw(OSError("disk"))), \
                patch.object(t, "log"):
            worker = threading.Thread(target=self.talk.pulse, args=(over, .01), daemon=True)
            worker.start()
            threading.Event().wait(.08)
            self.assertEqual(calls, [])                   # idle: the loop itself handles taps, with the greeting
            self.talk.busy = True
            threading.Event().wait(.15)
            over.set()
            worker.join(2)
        self.assertGreater(len(calls), 2)
        self.assertTrue(all(calls))
        self.assertFalse(worker.is_alive())


class FaceCheckOnThePi(unittest.TestCase):
    """The desk unit holds a tap back for the camera only when his PC switched the face check on."""

    def setUp(self):
        import winston_touch
        self.touch = winston_touch
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.state = Path(tmp.name)

    def choice(self, **record):
        (self.state / "camera-sync").mkdir(exist_ok=True)
        (self.state / "camera-sync" / "pc.json").write_text(json.dumps({"device": "pc", "revision": 3, **record}))

    def test_the_pc_decides_whether_the_camera_is_asked(self):
        self.assertFalse(self.touch.camera_asked(self.state, "pc"))         # nothing chosen yet, as before Welcome is finished
        self.choice(enabled=False)
        self.assertFalse(self.touch.camera_asked(self.state, "pc"))
        self.choice(enabled=True)
        self.assertTrue(self.touch.camera_asked(self.state, "pc"))
        self.assertFalse(self.touch.camera_asked(self.state, "another-pc"))
        (self.state / "camera-sync" / "pc.json").write_text("not json")
        self.assertFalse(self.touch.camera_asked(self.state, "pc"))

    def test_a_missing_camera_holds_nothing_back_until_he_asks_for_the_check(self):
        nothing = self.state / "no-verifier-here"
        allowed = self.touch._presence(nothing, profile="craig", root=self.state, asked=False)
        self.assertEqual(allowed, {"enabled": False, "status": "disabled", "wake_allowed": True})
        refused = self.touch._presence(nothing, profile="craig", root=self.state, asked=True)
        self.assertEqual((refused["status"], refused["wake_allowed"]), ("camera_unavailable", False))

    def test_an_allowed_tap_wakes_the_pi_so_the_next_tap_is_an_ordinary_one(self):
        wake = self.touch.WakeBoundary(900)
        first = self.touch.event_for_gesture("one", 100, device="pc", idle_level=1, wake=wake,
                                             presence=lambda: self.touch._presence(self.state / "none", profile="craig", root=self.state, asked=False))
        second = self.touch.event_for_gesture("one", 105, device="pc", idle_level=1, wake=wake, presence=lambda: self.fail("asked again"))
        self.assertEqual((first["kind"], first["payload"]["wake_allowed"], second["kind"]), ("winston_wake", True, "touch_pressed"))


if __name__ == "__main__":
    unittest.main()
