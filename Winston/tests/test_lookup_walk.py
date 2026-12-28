"""Winston explaining a Lookup answer: what he may say, and how the page follows him. Nothing is spoken or sent here."""
import json
import sys
import threading
import unittest
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / "Winston"), str(ROOT / "core")]
from winston import lookup_walk as w, lookup_web  # noqa: E402

RESULT = {"id": "web:1", "question": "What is the repo rate now?", "sources": {},
          "facts": [{"value": "6.75%", "label": "repo rate since 20 November 2026"}],
          "chapters": [{"title": "Answer", "sentences": [{"text": "The repo rate is 6.75%."}, {"text": "It was cut by 0.25 points from 7%."}], "open": "The next decision is in January."},
                       {"title": "Bonds", "sentences": [{"text": "On a bond of R1 500 000 that saves about R250 a month."}]}]}


def says(*lines):
    seen = []

    def call(key, payload, timeout):
        seen.append(payload)
        return {"content": [{"type": "tool_use", "name": "explain", "input": {"lines": [{"part": p, "say": s} for p, s in lines]}}]}
    call.seen = seen
    return call


class Script(unittest.TestCase):
    def test_he_explains_in_his_own_words_about_parts_of_the_page(self):
        call = says(("fact-0", "It stands at 6.75% now, which is what your bank borrows at."), ("line-1-0", "So a bond of R1 500 000 costs about R250 less a month."))
        lines = w.lines(RESULT, "key", call)
        self.assertEqual([line["part"] for line in lines], ["fact-0", "line-1-0"])
        self.assertIn("borrows", lines[0]["say"])
        self.assertIn("open-0: Still open: The next decision", call.seen[0]["messages"][0]["content"])

    def test_a_figure_that_is_not_on_the_page_is_never_said(self):
        lines = w.lines(RESULT, "key", says(("line-0-0", "It is 6.5% now."), ("line-0-1", "That is down from 7%.")))
        self.assertEqual(lines[0]["say"], "The repo rate is 6.75%.")
        self.assertEqual(lines[1]["say"], "That is down from 7%.")

    def test_figures_are_the_same_however_long_ones_are_spaced(self):
        self.assertEqual(w.figures("R1 500 000 and R1,500,000 and 6.75%."), {"1500000", "6.75"})

    def test_unknown_repeated_or_marked_up_lines(self):
        lines = w.lines(RESULT, "key", says(("nothing", "Hello."), ("line-0-0", "**It** is 6.75%. https://x.y"), ("line-0-0", "Again."), ("open-0", "January will tell.")))
        self.assertEqual(lines, [{"part": "line-0-0", "say": "It is 6.75%."}, {"part": "open-0", "say": "January will tell."}])

    def test_without_claude_he_reads_the_answer_as_it_stands(self):
        def down(*_):
            raise lookup_web.SearchFailed("no")
        for lines in (w.lines(RESULT, ""), w.lines(RESULT, "key", down), w.lines(RESULT, "key", lambda *_: {"content": []})):
            self.assertEqual([line["part"] for line in lines], ["line-0-0", "line-0-1", "open-0"])

    def test_it_stays_within_about_a_minute(self):
        long = {**RESULT, "facts": [], "chapters": [{"title": "A", "sentences": [{"text": "word " * 40} for _ in range(9)]}]}
        for lines in (w.plain(long), w.lines(long, "key", says(*((f"line-0-{n}", "word " * 45) for n in range(9))))):
            self.assertLessEqual(sum(len(line["say"]) for line in lines), w.LONGEST + 5)
            self.assertLessEqual(len(lines), w.MOST_LINES)


class Walking(unittest.TestCase):
    def setUp(self):
        self.told, self.reply = [], {}
        self.call = says(("line-0-0", "It is 6.75%."), ("open-0", "January will tell."))
        self.walks = w.Walks(SimpleNamespace(lock=threading.Lock(), answers={"web:1": RESULT}), lambda: "key", self.tell, self.call)

    def tell(self, do, **more):
        self.told.append((do, more))
        return self.reply

    def test_the_desk_unit_gets_the_words_and_the_page_gets_the_parts(self):
        self.reply = {"ok": True, "available": True}
        plan = self.walks.start("web:1")
        self.assertTrue(plan["aloud"])
        self.assertEqual(self.told[0], ("tell", {"walk": plan["walk"], "lines": ["It is 6.75%.", "January will tell."]}))
        self.walks.start("web:1")
        self.assertEqual(len(self.call.seen), 1, "written once for each answer")

    def test_without_a_voice_the_page_goes_on_by_itself(self):
        plan = self.walks.start("web:1")
        self.assertFalse(plan["aloud"])
        self.assertEqual(len(plan["lines"]), 2)

    def test_an_answer_that_is_gone_is_said(self):
        self.assertIn("ask it again", self.walks.start("web:9")["message"])
        self.assertIn("message", self.walks.start({"id": 1}))

    def test_only_this_explanation_moves_the_page(self):
        self.reply = {"telling": {"walk": "a" * 32, "line": 2, "state": "speaking"}}
        self.assertEqual(self.walks.where("a" * 32), {"line": 2, "state": "speaking"})
        self.assertEqual(self.walks.where("b" * 32), {"line": -1, "state": "waiting"})


class Quiet(unittest.TestCase):
    def test_only_the_evening_gives_way_to_what_he_asked_for(self):
        from unittest.mock import Mock, patch

        from winston import worker
        w = worker.Worker.__new__(worker.Worker)
        w.cfg, w.transport, w.state = {}, Mock(simulated=False), {"code": "connected"}
        w.transport.request.return_value = {"ok": True, "available": True}
        for why, sent in (("", 1), ("evening", 1), ("call", 0), ("asked", 0), ("muted", 0)):
            w.transport.request.reset_mock()
            with patch("winston.worker.quiet.reason", return_value=why):
                self.assertEqual(bool(w.desk_tell("tell", walk="a" * 32, lines=["x"])), bool(sent), why)
            self.assertEqual(w.transport.request.call_count, sent, why)
        w.transport.request.reset_mock()
        with patch("winston.worker.quiet.reason", return_value="call"):
            w.desk_tell("hush")
        self.assertEqual(w.transport.request.call_count, 1, "stopping him always works")


class Gate(unittest.TestCase):
    """The one thing the PC may ask the desk unit to say, and only in this shape."""

    def setUp(self):
        import tempfile
        import time
        sys.path.insert(0, str(ROOT / "pi"))
        import winston_job_gate as gate
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.talk = Path(tmp.name) / "talk"
        for name in ("talk", "checkins"):
            (Path(tmp.name) / name).mkdir()
        (self.talk / "state.json").write_text(json.dumps({"state": "waiting", "at": time.time(), "telling": {"walk": "a" * 32, "line": 0, "state": "speaking"}}))
        self.gate = next(c for c in vars(gate).values() if isinstance(c, type) and hasattr(c, "_tap_to_stop")).__new__(
            next(c for c in vars(gate).values() if isinstance(c, type) and hasattr(c, "_tap_to_stop")))
        self.gate.dir, self.gate.device, self.gate.voice_socket, self.gate.voice_device = Path(tmp.name), "win", None, None

    def test_the_listening_test_is_passed_on_and_only_whether_it_was_clear_comes_back(self):
        import time
        began = self.gate.handle({"op": "talk", "do": "hear"})
        self.assertTrue(began["ok"] and began["available"] and began["state"] == "waiting" and began["now"] > 0)
        self.assertEqual(json.loads((self.talk / "ask.json").read_text())["do"], "hear")
        self.assertFalse(self.gate.handle({"op": "talk", "do": "type", "text": " "})["ok"])
        self.assertTrue(self.gate.handle({"op": "talk", "do": "type", "text": "what's on today?"})["available"])
        self.assertEqual(json.loads((self.talk / "typed.json").read_text())["text"], "what's on today?")
        self.assertEqual(json.loads((self.talk / "ask.json").read_text())["do"], "hear", "typing leaves the microphones as they are")
        (self.talk / "state.json").write_text(json.dumps({"state": "closed", "at": time.time(), "heard": {"at": 5.0, "clear": True, "name": True, "text": "secret"}}))
        self.assertEqual(self.gate.handle({"op": "talk", "do": "status"})["heard"], {"at": 5.0, "clear": True})

    def test_lines_are_passed_on_and_hush_takes_them_away(self):
        reply = self.gate.handle({"op": "talk", "do": "tell", "walk": "a" * 32, "lines": ["One.", "Two."]})
        self.assertTrue(reply["ok"] and reply["available"])
        self.assertEqual(json.loads((self.talk / "tell.json").read_text())["lines"], ["One.", "Two."])
        self.assertEqual(self.gate.handle({"op": "talk", "do": "status"})["telling"]["line"], 0)
        self.gate.handle({"op": "talk", "do": "hush"})
        self.assertIsNone(json.loads((self.talk / "tell.json").read_text())["walk"])
        self.assertFalse((self.talk / "ask.json").exists(), "the microphones are left alone")

    def test_anything_else_is_refused(self):
        good = {"op": "talk", "do": "tell", "walk": "a" * 32, "lines": ["One."]}
        for wrong in ({"walk": "../x"}, {"walk": None}, {"lines": []}, {"lines": ["x"] * 9}, {"lines": ["x" * 701]}, {"lines": ["x" * 600] * 4}, {"lines": [1]}, {"lines": "One."}, {"lines": ["  "]}):
            self.assertFalse(self.gate.handle({**good, **wrong})["ok"], wrong)
        self.assertFalse((self.talk / "tell.json").exists())


if __name__ == "__main__":
    unittest.main()
