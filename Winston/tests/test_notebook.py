"""The notebook (what he asked, what he corrected, his usual day) and the helper that steps in when Winston is stuck."""
from __future__ import annotations

import json
import os
import sys
import tempfile
import time
import unittest
from datetime import datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

os.environ["WINSTON_HOME"] = tempfile.mkdtemp(prefix="winston-notebook-")
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import unseen  # noqa: E402,F401 - nothing here is drawn on the real screen
from winston import browserai, day, helper, notebook as nb, screenoverlay  # noqa: E402
from winston.config import Config  # noqa: E402
from winston.jobs import web  # noqa: E402
from winston.server import App  # noqa: E402
from winston.worker import Worker  # noqa: E402


def job(job_id="j1", kind="filepath_search", status="completed", source="pi", message="", **params):
    return {"id": job_id, "kind": kind, "params": params, "status": status, "source": source, "message": message}


class Fresh(unittest.TestCase):
    def setUp(self):
        with nb._open() as db:
            for table in ("requests", "lessons", "picks", "usage"):
                db.execute(f"DELETE FROM {table}")
        self.cfg = Config()
        self.app = SimpleNamespace(cfg=self.cfg, worker=SimpleNamespace(event=lambda *a: None))


class NotebookTests(Fresh):
    def test_numbers_must_match(self):
        self.assertTrue(nb.alike("Azores levy statement 2022", "the levy statement for Azores, 2022", 0.6))
        self.assertFalse(nb.alike("Azores levy statement 2022", "Azores levy statement 2021", 0.1))
        self.assertFalse(nb.alike("unit 3 complaints", "complaints", 0.1))
        self.assertFalse(nb.alike("", "", 0.1))

    def test_the_file_he_chose_comes_first_next_time(self):
        found = [{"root": "r", "path": p} for p in ("a.pdf", "b.pdf", "c.pdf")]
        self.assertEqual(nb.chosen_first("azores levy 2022", found), found)
        nb.picked("azores levy 2022", "r", "c.pdf")
        again = nb.chosen_first("levy for Azores 2022", found)
        self.assertEqual([c["path"] for c in again], ["c.pdf", "a.pdf", "b.pdf"])
        self.assertTrue(again[0]["chosen_before"])
        self.assertEqual(nb.chosen_first("azores levy 2021", found), found)
        self.assertEqual(nb.chosen_first("azores levy 2022", found[:2]), found[:2], "a file that wasn't found is never added")

    def test_opening_a_file_after_a_spoken_search_counts(self):
        nb.record(job(query="genesis council bill"))
        nb.picked_after_search("r", "x.pdf")
        self.assertEqual(nb.chosen_first("council bill genesis", [{"root": "r", "path": "a"}, {"root": "r", "path": "x.pdf"}])[0]["path"], "x.pdf")

    def test_a_correction_is_kept_and_comes_back(self):
        nb.record(job("w1", "browser_task", task="Open the complaints for Azores"))
        self.assertEqual(nb.verdict("w1", False, "I meant Azores Two")["kind"], "browser_task")
        self.assertEqual(nb.told("browser_task", "open complaints Azores"), ["I meant Azores Two"])
        self.assertEqual(nb.told("browser_task", "download the levy roll"), [])
        self.assertEqual(nb.told("filepath_search", "open complaints Azores"), [])
        self.assertEqual(nb.notes()["w1"]["verdict"], "wrong")
        with self.assertRaises(ValueError):
            nb.verdict("nothing", True)

    def test_no_i_meant(self):
        self.assertFalse(nb.action(self.app, "notebook-correct", {"text": "No, the other one"})["handled"])
        nb.record(job("w2", "browser_task", task="Find the plumber's invoice"))
        self.assertEqual(nb.action(self.app, "notebook-correct", {"text": "No, the other one"})["asked"], "Find the plumber's invoice")

    def test_practice_jobs_stay_out(self):
        nb.record(job(source="demo", query="x"))
        nb.record(job("s", "file_index_status"))
        self.assertEqual(nb.view(self.app)["week"]["asked"], 0)

    def test_the_week_and_what_he_often_asks(self):
        for n in range(3):
            nb.record(job(f"a{n}", query="azores levy statement"))
        nb.record(job("bad", "browser_task", "failed", message="It didn't open.", task="Open WeConnectU"))
        nb.note_help("bad", "Check the internet cable.")
        nb.verdict("a0", False)
        nb.record_find("unicorn", 0)
        seen = nb.view(self.app)
        self.assertEqual(seen["week"], {"asked": 5, "worked": 2, "missed": 3})
        self.assertEqual([(o["asked"], o["times"]) for o in seen["often"]], [("azores levy statement", 3)])
        self.assertIn("Check the internet cable.", [m["help"] for m in seen["misses"]])

    def test_forgetting(self):
        nb.record(job("w", "browser_task", task="Do it"))
        nb.verdict("w", False, "Differently")
        nb.picked("a b", "r", "p")
        nb.action(self.app, "notebook-forget", {"id": nb.view(self.app)["lessons"][0]["id"]})
        self.assertEqual(nb.view(self.app)["lessons"], [])
        self.assertEqual(nb.view(self.app)["week"]["asked"], 1)
        nb.action(self.app, "notebook-forget", {"all": True})
        self.assertEqual((nb.view(self.app)["week"]["asked"], nb.view(self.app)["files"]), (0, 0))
        self.assertIn("error", nb.action(self.app, "notebook-forget", {}))

    def test_suggested_routes_wait_for_a_yes(self):
        route = {"name": "Open complaints", "site": "wcu", "say": ["open complaints"], "steps": [
            {"do": "open", "url": "/"}, {"do": "fill", "role": "textbox", "name": "Building", "value": "TAR"}, {"do": "read"}]}
        web.save_route(route, suggested=True)
        self.assertEqual(nb.view(self.app)["suggestions"][0]["steps"], ["Open /", "Fill in “Building” with “TAR”", "Read the page"])
        self.assertIsNone(web.choose_route("wcu", "open complaints"))
        self.assertEqual(nb.action(self.app, "notebook-route-keep", {"name": "Open complaints"}), {"ok": True})
        self.assertIsNotNone(web.choose_route("wcu", "open complaints"))
        self.assertEqual(nb.view(self.app)["suggestions"], [])
        self.assertIn("error", nb.action(self.app, "notebook-route-drop", {"name": "Open complaints"}))


class DayTests(Fresh):
    def test_only_names_are_kept(self):
        sites = ["WeConnectU"]
        self.assertEqual(nb.program_name("OUTLOOK.EXE", "Divorce papers - Outlook", sites), "Outlook")
        self.assertEqual(nb.program_name("chrome.exe", "WeConnectU | Complaints - Google Chrome", sites), "WeConnectU")
        self.assertEqual(nb.program_name("chrome.exe", "My bank balance - Google Chrome", sites), "Chrome")
        self.assertEqual(nb.program_name("msedge.exe", "Winston", sites), "")
        self.assertEqual(nb.program_name("LockApp.exe", "", sites), "")

    def test_nothing_is_noted_until_he_says_so_or_while_he_is_away(self):
        now = {"front": ("excel.exe", "Secret budget.xlsx", 0)}
        watch = nb.DayWatcher(self.cfg, front=lambda: now["front"])
        self.cfg.set("learn_day_enabled", False)
        watch.look()
        self.assertEqual(watch._held, {})
        self.cfg.set("learn_day_enabled", True)
        watch.look()
        now["front"] = ("excel.exe", "Secret budget.xlsx", 999)
        watch.look()
        self.assertEqual(watch._held, {"Excel": 5.0})
        watch.save()
        self.assertNotIn(b"Secret", (Path(os.environ["WINSTON_HOME"]) / "notebook.db").read_bytes())
        self.cfg.set("learn_day_enabled", False)

    def test_the_real_front_window_can_be_read(self):
        exe, title, idle = nb._front()
        self.assertIsInstance(exe, str)
        self.assertGreaterEqual(idle, 0)

    def test_a_usual_day_needs_three_days(self):
        base = datetime(2026, 12, 21, 8, 30)
        for n in range(3):
            nb.add_usage("Outlook", 3600, base - timedelta(days=n))
            nb.add_usage("Outlook", 1800, base - timedelta(days=n) + timedelta(hours=1))
            nb.add_usage("Notepad", 60, base - timedelta(days=n))
        nb.add_usage("Excel", 9000, base)
        self.assertEqual([(p["name"], p["text"]) for p in nb.usual_day(base.date())],
                         [("Outlook", "About 1.5 hours on the days you use it, mostly between 08:00 and 10:00.")])


class HelperTests(Fresh):
    def setUp(self):
        super().setUp()
        self.sent = []

    def answer(self, text):
        def call(key, payload):
            self.sent.append(payload)
            return {"content": [{"type": "thinking", "thinking": ""}, {"type": "text", "text": text}]}
        return call

    def test_nothing_is_sent_without_a_key_or_when_switched_off(self):
        with patch.object(browserai, "load_key", return_value=""):
            self.assertEqual(helper.next_step(self.cfg, "x", "y", call=self.answer("z")), "")
        self.cfg.set("helper_enabled", False)
        with patch.object(browserai, "load_key", return_value="k"):
            self.assertEqual(helper.next_step(self.cfg, "x", "y", call=self.answer("z")), "")
            self.assertEqual(helper.sign_in_step(self.cfg, "s", {}, call=self.answer("{}")), {})
        self.cfg.set("helper_enabled", True)
        self.assertEqual(self.sent, [])

    def test_addresses_and_numbers_stay_here(self):
        with patch.object(browserai, "load_key", return_value="k"):
            said = helper.next_step(self.cfg, "Mail craige@example.co.za", "Account 62 1234 5678 90 not found for unit 12", ["Looking"], call=self.answer("Try again."))
        self.assertEqual(said, "Try again.")
        text = self.sent[0]["messages"][0]["content"]
        self.assertEqual(self.sent[0]["model"], "claude-opus-5-6")
        self.assertNotIn("craige@", text)
        self.assertNotIn("1234", text)
        self.assertIn("unit 12", text)

    def test_sign_in_advice(self):
        with patch.object(browserai, "load_key", return_value="k"):
            good = helper.sign_in_step(self.cfg, "WCU", {"buttons": ["Next"]}, call=self.answer('{"say": "Press Next.", "outline": "Next"}'))
            for odd in ("no idea", '{"say": 5}', "[]", '{"outline": "Next"}'):
                self.assertEqual(helper.sign_in_step(self.cfg, "WCU", {}, call=self.answer(odd)), {}, odd)
        self.assertEqual(good, {"say": "Press Next.", "outline": "Next"})

    def test_a_failed_job_gets_advice_without_holding_anything_up(self):
        worker = Worker(self.cfg)
        worker.store.receive("bad", "browser_task", {"task": "Open WeConnectU"}, "pi")
        worker.store.update("bad", status="failed", message="It didn't open.")
        with patch.object(helper, "next_step", return_value="Check the internet, then ask me again.") as asked:
            worker._write_down(worker.store.get("bad"), ["Opening the page", None])
            end = time.time() + 5
            while not nb.notes() and time.time() < end:
                time.sleep(0.05)
        self.assertEqual(asked.call_args[0][3], ["Opening the page"])
        self.assertEqual(nb.notes()["bad"]["help"], "Check the internet, then ask me again.")

    def test_today_shows_the_advice_and_asks_whether_it_was_right(self):
        self.cfg.set("mode", "pi")
        worker = Worker(self.cfg)
        app = App(self.cfg, worker)
        worker.store.receive("ok1", "browser_task", {"task": "Open the complaints"}, "pi")
        worker.store.update("ok1", status="completed", result={"headline": "3 open"})
        nb.record(worker.store.get("ok1"))
        row = next(j for j in day.view(app)["jobs"] if j["id"] == "ok1")
        self.assertEqual((row["ask"], row["verdict"], row["help"]), (True, "", ""))
        self.assertEqual(app.action("notebook-verdict", {"job_id": "ok1", "right": True})["ok"], True)
        self.assertEqual(next(j for j in day.view(app)["jobs"] if j["id"] == "ok1")["verdict"], "right")


if __name__ == "__main__":
    unittest.main()
