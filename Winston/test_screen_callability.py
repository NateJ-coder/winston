"""Screen-pointing requests through the real dialogue gateway and approval gate."""
import sys
import threading
import unittest
from pathlib import Path
from unittest.mock import Mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "Winston" / "tests"))

import test_ask_first
import whatsapp_dialogue as dialogue
import winston_talk as talk
import winston_whatsapp as whatsapp


class ScreenCallability(unittest.TestCase):
    setUp = test_ask_first.AskFirst.setUp
    poll = test_ask_first.AskFirst.poll
    turn = test_ask_first.AskFirst.turn
    heard = test_ask_first.AskFirst.heard
    finish = test_ask_first.AskFirst.finish

    def test_explicit_point_request_reaches_approved_job_and_reports_result(self):
        self.g.dialogue = dialogue.Dialogue("fixture", "fixture")
        self.g.dialogue._ask = Mock(side_effect=AssertionError("explicit request should not need a model"))
        words = "Winston, could you highlight the save button on my screen please?"
        whatsapp.desk_request(self.g, {"op": "say", "text": words, "him": True})
        self.assertIn("yes on your PC", self.heard())
        card, = self.poll()["approvals"]
        self.assertEqual(card["tool"], "screen_point")
        self.assertEqual(card["action"]["inputs"]["question"], words)
        self.assertIsNone(self.poll()["job"])
        self.assertTrue(self.gate.handle({"op": "approval_confirm", "id": card["id"]})["ok"])
        self.heard()
        job = self.poll()["job"]
        self.assertEqual(job["kind"], "screen_point")
        self.finish(job, action="screen_point", said="The Save button is here.", shown=True)
        self.assertEqual(self.heard(), "The Save button is here.")
        self.assertEqual(self.heard(), "")

    def test_model_can_choose_point_for_contextual_wording(self):
        said = test_ask_first.AskFirst.say(
            self, "Where do I go to change that setting?", "point_at_screen",
            {"question": "Where can I change the setting on screen?"},
        )
        self.assertIn("yes on your PC", said)
        card, = self.poll()["approvals"]
        self.assertEqual(card["tool"], "screen_point")

    def test_heard_words_reach_gate_and_result_reaches_voice(self):
        self.g.dialogue = dialogue.Dialogue("fixture", "fixture")
        self.g.dialogue._ask = Mock(side_effect=AssertionError("explicit request should not need a model"))
        gateway = self.g

        class DeskBridge:
            after = -1

            def say(self, text, him):
                return whatsapp.desk_request(gateway, {"op": "say", "text": text, "him": him})["ok"]

            def news(self):
                gateway.process_one()
                gateway.follow_yes()
                gateway.complete_jobs()
                result = whatsapp.desk_request(gateway, {"op": "news", "after": self.after})
                self.after = result["last"]
                return result

        mic, voice = Mock(problem=""), Mock()
        mic.closed, mic.deaf = threading.Event(), threading.Event()
        mic.next.return_value = None
        for folder in ("talk", "events", "preferences"):
            (self.jobs / folder).mkdir(exist_ok=True)
        spoken = []
        voice.say.side_effect = lambda text, *args: spoken.append(text) or True
        desk = talk.Talk(mic, lambda _: {"status": "heard", "text": "Winston, highlight the save button on my screen"},
                         DeskBridge(), voice, verify=lambda *_: True, jobs=self.jobs, say_on_pc=lambda *args, **kwargs: None)
        desk.prefs()
        desk.judge.scene = lambda _: ""
        desk.heard(None, 2)
        self.assertIn("yes on your PC", spoken[-1])
        card, = self.poll()["approvals"]
        self.assertEqual(card["tool"], "screen_point")
        self.gate.handle({"op": "approval_confirm", "id": card["id"]})
        gateway.follow_yes()
        self.finish(self.poll()["job"], action="screen_point", said="The Save button is here.", shown=True)
        desk.step(0)
        self.assertEqual(spoken[-1], "The Save button is here.")

    def test_explicit_point_request_works_when_model_is_unconfigured(self):
        self.g.dialogue = None
        whatsapp.desk_request(self.g, {"op": "say", "text": "Highlight the save button on my screen", "him": True})
        self.assertIn("yes on your PC", self.heard())
        card, = self.poll()["approvals"]
        self.assertEqual(card["tool"], "screen_point")

    def test_normal_observation_and_unrelated_questions_are_not_point_requests(self):
        for words in ("Look at my screen and read the error", "Where is my file?",
                      "What does this button do?", "Highlight the important text in my document",
                      "Don't highlight the button on my screen", "Never show me where to click",
                      "I don't want you to highlight the button on my screen"):
            with self.subTest(words=words):
                plan = dialogue.plain_ask(words)
                self.assertTrue(plan is None or plan[0] != "point_at_screen")

    def test_watch_request_is_limited_and_requires_approval(self):
        self.g.dialogue = dialogue.Dialogue("fixture", "fixture")
        self.g.dialogue._ask = Mock(side_effect=AssertionError("explicit request should not need a model"))
        whatsapp.desk_request(self.g, {"op": "say", "text": "Watch my screen while I try this", "him": True})
        self.assertIn("10 seconds", self.heard())
        card, = self.poll()["approvals"]
        self.assertEqual(card["tool"], "screen_watch")
        self.assertIsNone(self.poll()["job"])
        self.gate.handle({"op": "approval_confirm", "id": card["id"]})
        self.heard()
        job = self.poll()["job"]
        self.assertEqual(job["kind"], "screen_watch")
        self.finish(job, action="watch_screen", vision={"answer": "The save button did not respond."})
        self.assertEqual(self.heard(), "The save button did not respond.")

    def test_negative_watch_request_does_not_start_watching(self):
        self.assertIsNone(dialogue.plain_ask("Please don't watch my screen"))
        said = test_ask_first.AskFirst.say(self, "Please don't watch my screen", "watch_screen", {"question": "What happened?"})
        self.assertIn("won't", said)
        self.assertEqual(self.poll()["approvals"], [])

    def test_no_result_never_claims_an_unsent_draft_or_a_shown_highlight(self):
        test_ask_first.AskFirst.say(self, "Show me where to click", "point_at_screen",
                                    {"question": "Where should I click?"})
        card, = self.poll()["approvals"]
        self.gate.handle({"op": "approval_confirm", "id": card["id"]})
        self.heard()
        self.finish(self.poll()["job"], action="screen_point", shown=False)
        answer = self.heard().lower()
        self.assertNotIn("draft", answer)
        self.assertNotIn("shown", answer)
        self.assertIn("couldn't", answer)


if __name__ == "__main__":
    unittest.main()
