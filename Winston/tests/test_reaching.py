"""At his desk, busy, or away: how Winston reaches him, and going from one to the other. Nothing is spoken or sent."""
import os
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

os.environ["WINSTON_IGNORE_CALLS"] = "1"
os.environ.setdefault("WINSTON_HOME", tempfile.mkdtemp(prefix="winston-reaching-"))
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import unseen  # noqa: E402,F401 - nothing here is drawn on the real screen
from winston import quiet, reaching, screenoverlay  # noqa: E402

NOON = 1798542000.0


class Config(dict):
    def set(self, key, value):
        self[key] = value


class Reaching(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.enterContext(patch.dict(os.environ, {"WINSTON_HOME": folder.name}))
        self.idle, self.locked, self.now, self.who, self.why, self.show = 10, False, NOON, {}, "", False
        self.cards, self.lines, self.sent = [], [], []
        self.enterContext(patch.object(screenoverlay, "notice", side_effect=lambda title, text: self.cards.append(text)))
        self.enterContext(patch.object(quiet, "reason", side_effect=lambda cfg, now=None: self.why))
        self.cfg = Config()
        worker = SimpleNamespace(desk_tell=self.desk, transport=SimpleNamespace(simulated=False, request=self.request))
        self.reach = reaching.Reach(SimpleNamespace(cfg=self.cfg, worker=worker), clock=lambda: self.now,
                                    look=lambda: (self.idle, self.locked), presenting=lambda: self.show)

    def desk(self, do, **more):
        if do == "status":
            return {"who": self.who}
        self.lines += more["lines"]
        return {"ok": True}

    def request(self, message, timeout):
        self.sent.append(message["what"])
        return {"ok": True}

    def choose(self, **chosen):
        self.cfg["preferences"] = chosen

    def test_where_he_is(self):
        self.assertEqual(self.reach.state(), "desk")
        self.idle = 400
        self.assertEqual(self.reach.state(), "away")
        self.reach.seen()                                        # a tap on Winston, the PC untouched
        self.assertEqual(self.reach.state(), "desk")
        self.now += 301
        self.assertEqual(self.reach.state(), "away")
        self.who = {"him": self.now - 20}
        self.assertEqual(self.reach.state(), "desk")
        self.who = {"other": self.now - 20}                      # somebody else talking there isn't him
        self.assertEqual(self.reach.state(), "away")
        self.idle, self.locked = 5, True
        self.assertEqual(self.reach.state(), "away")
        self.locked, self.why = False, "call"
        self.assertEqual(self.reach.state(), "busy")
        self.why, self.show = "", True
        self.assertEqual(self.reach.state(), "busy")
        self.reach._look = lambda: 1 / 0
        self.assertEqual(self.reach.state(), "away", "when Windows doesn't say, nobody is assumed to be there")

    def test_at_his_desk_it_is_said_with_a_card(self):
        self.assertEqual(self.reach.tell("limit", "I've used today's voice."), "spoken")
        self.assertEqual((self.lines, self.cards), (["I've used today's voice."], ["I've used today's voice."]))
        self.choose(when_desk="card")
        self.assertEqual(self.reach.tell("limit", "Again."), "card")
        self.assertEqual(len(self.lines), 1)

    def test_on_a_call_a_card_only_or_later(self):
        self.why = "call"
        self.assertEqual(self.reach.tell("limit", "One."), "card")
        self.assertEqual(self.lines, [])
        self.choose(when_busy="hold")
        self.assertEqual(self.reach.tell("limit", "Two."), "held")
        self.assertEqual(self.cards, ["One."])
        self.assertEqual(self.reach.turn(), "", "not while he is still on it")
        self.why = ""
        self.assertEqual(self.reach.turn(), "spoken")
        self.assertEqual(self.lines, ["Two."])

    def test_away_it_waits_and_he_is_told_once_when_he_is_back(self):
        self.locked = True
        self.assertEqual(self.reach.tell("limit", "One."), "held")
        self.reach.tell("limit", "One.")
        self.reach.tell("job", "Two.")
        self.reach.tell("update", "Nate has an update.")
        self.assertEqual(self.reach.tell("rest", "I'm resting.", minor=True), "dropped")
        self.assertEqual((self.cards, self.lines, self.sent, self.reach.turn()), ([], [], [], ""))
        self.locked = False
        self.assertEqual(self.reach.turn(), "spoken")
        self.assertEqual(self.lines, ["2 things while you were away. One. Two."])
        self.assertEqual(self.reach.turn(), "")
        self.assertEqual(self.reach.held(), [])

    def test_whatsapp_only_when_it_matters_or_he_chose_it_and_never_with_the_text(self):
        self.locked = True
        self.assertEqual(self.reach.tell("limit", "Private words", matters=True), "whatsapp")
        self.assertEqual(self.sent, ["limit"])
        self.assertEqual(len(self.reach.held()), 1, "and told again at his desk: WhatsApp may not have got through")
        self.choose(when_away="whatsapp")
        self.reach.tell("something", "Other")
        self.assertEqual(self.sent, ["limit", "waiting"])
        self.choose(when_away="hold")
        self.assertEqual(self.reach.tell("limit", "Third", matters=True), "held")

    def test_private_things_are_not_said_in_front_of_others(self):
        self.who = {"other": self.now - 60}
        self.assertEqual(self.reach.tell("job", "The levy letter is ready.", private=True), "card")
        self.assertEqual(self.lines, [])
        self.assertEqual(self.reach.tell("job", "Done."), "spoken")
        self.who = {"other": self.now - 600}
        self.assertEqual(self.reach.tell("job", "The levy letter is ready.", private=True), "spoken")


if __name__ == "__main__":
    unittest.main()
