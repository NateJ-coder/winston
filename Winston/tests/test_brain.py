"""The local model, Claude and the rules, with stand-ins for both models. No network, no model, no key."""
from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / "pi")]
import winston_brain as b  # noqa: E402
import winston_ears as ears  # noqa: E402

TOOLS = [{"name": "search_files", "description": "Find a document", "fields": {"query": "what"}, "ask": "Which building or document do you mean?"},
         {"name": "get_status", "description": "What Winston is busy with"}]
PHRASES = [(r"(?:what's your )?status", "get_status"), (r"find (?P<query>.+)", "search_files")]
EMAIL = """Hi Craig,

The plumber quoted R12,450.00 for the geyser at Unit 7 in Genesis. He can come on 14 January 2027 at 09:00.
Please approve it by Friday, otherwise the tenant has no hot water over the weekend. The old geyser is 11 years old and the insurance
excess is R2 500. I have attached the quote and two photos of the leak.

Kind regards
Zerilda

Disclaimer: this e-mail is confidential.
From: Someone
Sent: Monday
Old text about R99,999"""


class Model:
    def __init__(self, *answers):
        self.answers, self.asked = list(answers), []

    def ask(self, system, text, *args, **more):
        self.asked.append((system, text))
        answer = self.answers.pop(0)
        if isinstance(answer, Exception):
            raise answer
        return answer if isinstance(answer, str) else json.dumps(answer)


class Choosing(unittest.TestCase):
    def plan(self, said, *answers, before=""):
        self.model = Model(*answers)
        return b.Brain(TOOLS, self.model, None, PHRASES).plan(said, before)

    def test_a_known_phrase_uses_no_model(self):
        self.assertEqual(self.plan("Winston, please find the Azores levy statement 2022."),
                         {"do": "tool", "tool": "search_files", "inputs": {"query": "the Azores levy statement 2022"}, "by": "rules"})
        self.assertEqual(self.plan("Status?")["tool"], "get_status")
        self.assertEqual(self.model.asked, [])

    def test_a_vague_request_gets_a_question(self):
        self.assertEqual(self.plan("find that thing"), {"do": "ask", "question": "Which building or document do you mean?"})
        self.assertEqual(self.plan("I need the file from last time", {"tool": "search_files", "query": "the file"})["do"], "ask")

    def test_the_local_model_picks_a_tool(self):
        self.assertEqual(self.plan("I'm looking for the Genesis water account", {"tool": "search_files", "query": "Genesis water account"})["by"], "local")

    def test_what_he_did_not_say_is_refused(self):
        for query in ("Genesis water account 2022", "Azores water account"):
            self.assertEqual(self.plan("I'm looking for the Genesis water account", {"tool": "search_files", "query": query})["do"], "claude")

    def test_a_correction_may_use_what_he_said_before(self):
        self.assertEqual(self.plan("no, unit 3", {"tool": "search_files", "query": "Azores unit 3"}, before="get me the Azores unit 2 report")["do"], "tool")

    def test_bad_answers_go_to_claude(self):
        for answer in ({"tool": "delete_files", "query": "x"}, {"tool": "search_files"}, {"tool": "hand_to_claude"}, "not json", "[]", '{"a": 1}',
                       {"tool": "search_files", "query": 3}, b.Unavailable("off")):
            self.assertEqual(self.plan("what about the pool", answer)["do"], "claude", answer)

    def test_anything_serious_skips_the_small_model(self):
        for said in ("send the report to Antonio", "Winston, please delete the old invoices", "can you pay the plumber", "Cancel the meeting"):
            self.assertEqual(self.plan(said)["do"], "claude", said)
            self.assertEqual(self.model.asked, [])

    def test_the_examples_reach_the_model(self):
        self.model = Model({"tool": "get_status"})
        b.Brain([{**TOOLS[1], "examples": [("found it yet", {})]}], self.model).plan("how far are you")
        self.assertIn('"found it yet" -> {"tool": "get_status"}', self.model.asked[0][0])

    def test_without_a_local_model(self):
        self.assertEqual(b.Brain(TOOLS).plan("what about the pool")["do"], "claude")


class Summaries(unittest.TestCase):
    def test_tidying_an_email(self):
        text = b.clean(EMAIL, email=True)
        self.assertIn("Zerilda", text)
        self.assertNotIn("Disclaimer", text)
        self.assertNotIn("99,999", text)
        self.assertIn("From: me", b.clean("Hi\nFrom: me to you, thanks", email=True))
        self.assertEqual(b.clean("a\u200b  b\r\n\r\n\r\nc"), "a b\n\nc")

    def test_short_stays_on_the_pi(self):
        cloud = Model()
        out = b.Brain(local=Model("Approve R12 450 for the geyser at Unit 7 by Friday; the plumber comes on 14 January 2027."), claude=cloud).summarise(EMAIL, email=True)
        self.assertEqual((out["by"], cloud.asked), ("local", []))

    def test_a_wrong_amount_goes_to_claude(self):
        out = b.Brain(local=Model("Approve R12,540 by Friday."), claude=Model("Approve R12,450 by Friday.")).summarise(EMAIL, email=True)
        self.assertEqual(out["by"], "claude")
        self.assertIn("12,540", out["why"])

    def test_claude_is_checked_too(self):
        self.assertIn("couldn't find", b.Brain(claude=Model("Pay R777.")).summarise(EMAIL)["summary"])

    def test_long_goes_to_claude_whole(self):
        local, cloud = Model(), Model("Fine.")
        out = b.Brain(local=local, claude=cloud).summarise("A long sentence about nothing. " * 400 + "THE END")
        self.assertEqual((out["by"], local.asked), ("claude", []))
        self.assertIn("THE END", cloud.asked[0][1])

    def test_the_smallest_model_never_summarises(self):
        with tempfile.TemporaryDirectory() as folder:
            version = Path(folder) / "version.json"
            for model, can in (("0.8b", False), ("2b", True)):
                version.write_text(json.dumps({"model": model}))
                self.assertEqual(b.can_summarise(version), can)
        local = Model()
        self.assertEqual(b.Brain(local=local, claude=Model("Fine."), summaries=False).summarise(EMAIL)["by"], "claude")
        self.assertEqual(local.asked, [])

    def test_private_never_leaves(self):
        for local in (Model("Pay R1."), Model(b.Unavailable("off")), None):
            cloud = Model("no")
            with self.assertRaises(b.Unavailable):
                b.Brain(local=local, claude=cloud).summarise(EMAIL, private=True)
            self.assertEqual(cloud.asked, [])

    def test_very_short_is_read_as_it_is(self):
        self.assertEqual(b.Brain().summarise("See you at 3.")["summary"], "See you at 3.")

    def test_figures(self):
        text = "R12,450.00 and R2 500 on 14 January, 1344 kWh, 12,5%"
        self.assertEqual(b.unsupported("R12450, R2,500, the 14th, 1 344 kWh and 12.5%", text), [])
        self.assertEqual(b.unsupported("R12,540 and 1224", text), ["12,540", "1224"])

    def test_a_context_pack(self):
        text = b.pack("What was decided?", [("minutes.pdf", "The  roof is fixed."), ("copy.pdf", "The roof is fixed."), ("big.pdf", "word " * 200), ("late.pdf", "more")], limit=500)
        self.assertEqual(text.count("roof"), 1)
        self.assertIn("[cut off here]", text)
        self.assertIn("no room: late.pdf", text)


class Talking(unittest.TestCase):
    def test_only_this_machine(self):
        for url in ("http://192.168.1.5:8791", "https://example.com", "http://127.0.0.1.example.com"):
            with self.assertRaises(ValueError):
                b.Local(url)

    def test_what_is_sent_to_the_local_model(self):
        sent = []

        def post(url, payload, headers, seconds):
            sent.append((url, payload))
            return {"choices": [{"finish_reason": "stop", "message": {"content": " {} "}}]}
        self.assertEqual(b.Local("http://127.0.0.1:1", post).ask("s", "t", {"type": "object"}), "{}")
        self.assertFalse(sent[0][1]["chat_template_kwargs"]["enable_thinking"])
        self.assertEqual(sent[0][1]["response_format"]["type"], "json_schema")

    def test_failures_become_sentences(self):
        def down(*_):
            raise OSError("refused")
        for model in (b.Local("http://127.0.0.1:1", down), b.Local("http://127.0.0.1:1", lambda *_: {"choices": [{"finish_reason": "length", "message": {"content": "x"}}]}),
                      b.Claude("k", post=down), b.Claude("k", post=lambda *_: {"stop_reason": "max_tokens", "content": [{"type": "text", "text": "x"}]}), b.Claude("")):
            with self.assertRaises(b.Unavailable):
                model.ask("s", "t")


class Hearing(unittest.TestCase):
    def ears(self, *pieces):
        self.asked = {}

        def transcribe(samples, **more):
            self.asked = more
            return iter([SimpleNamespace(text=t, avg_logprob=p, no_speech_prob=n) for t, p, n in pieces]), None
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        names = Path(folder.name) / "names.json"
        names.write_text(json.dumps({"people": ["Zerilda"], "buildings": ["Azores"]}), encoding="utf-8")
        return ears.Ears(names=names, model=SimpleNamespace(transcribe=transcribe))

    def test_words_and_names(self):
        self.assertEqual(self.ears((" Find the Azores", -0.2, 0.1), (" statement.", -0.3, 0.1)).words([0]), {"status": "heard", "text": "Find the Azores statement."})
        self.assertTrue(self.asked["initial_prompt"].startswith("Winston, Zerilda, Azores, ") and self.asked["initial_prompt"].endswith("arrears."))

    def test_unsure_and_silent(self):
        self.assertEqual(self.ears((" mumble", -1.4, 0.1)).words([0])["status"], "unsure")
        self.assertEqual(self.ears((" Thank you.", -0.8, 0.9)).words([0])["status"], "nothing")
        self.assertEqual(self.ears().words([0])["status"], "nothing")

    def test_not_installed(self):
        with self.assertRaises(ears.Unavailable):
            ears.Ears(root="/nowhere").words([0])
        self.assertEqual(ears.expected("/nowhere"), "Winston.")


if __name__ == "__main__":
    unittest.main()
