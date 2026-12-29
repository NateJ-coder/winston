"""His day: the list, what Winston asks, his appointments and finding files. Then the real pages in Chrome."""
from __future__ import annotations

import json
import os
import re
import sys
import tempfile
import time
import unittest
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch

os.environ["WINSTON_HOME"] = tempfile.mkdtemp(prefix="winston-day-")
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import unseen  # noqa: E402,F401 - nothing here is drawn on the real screen
from winston import browser as br, day, fileindex, winutil  # noqa: E402
from winston.config import Config  # noqa: E402
from winston.server import App  # noqa: E402
from winston.worker import Worker  # noqa: E402

TUESDAY = date(2026, 12, 22)


def make_app():
    os.environ["WINSTON_HOME"] = tempfile.mkdtemp(prefix="winston-day-")
    cfg = Config()
    cfg.set("mode", "pi")
    cfg.set("welcome_complete", True)
    cfg.set("welcome_settings", {"name": "Craige", "wake": {"briefingEvening": "23:59"}})
    app = App(cfg, Worker(cfg))
    app.worker.state.update(code="connected", label="Connected")
    return app


def ask(app, tool, inputs, name="approval-1"):
    app.worker.store.receive_approval_request({"id": name, "device": "win", "request_id": "req-" + name, "tool": tool,
                                               "scope_sha256": "a" * 64, "action": {"kind": tool, "inputs": inputs}})


class Understanding(unittest.TestCase):
    def test_dates_at_the_end(self):
        for text, want in {
            "phone the plumber tomorrow": ("Phone the plumber", "2026-12-23"),
            "Pay the invoice today": ("Pay the invoice", "2026-12-22"),
            "phone Sam on Friday": ("Phone Sam", "2026-12-25"),
            "phone Sam on Tuesday": ("Phone Sam", "2026-12-29"),
            "Send the budget by 5 January": ("Send the budget", "2027-01-05"),
            "Renew the lease, due 31st of December.": ("Renew the lease", "2026-12-31"),
            "Read page 5 may be wrong": ("Read page 5 may be wrong", None),
            "Fix unit 12": ("Fix unit 12", None),
            "Tomorrow": ("Tomorrow", None),
            "Meet on 31 February": ("Meet on 31 February", None),
        }.items():
            self.assertEqual(day.understand(text, TUESDAY), want, text)

    def test_only_a_request_to_remember_becomes_a_task(self):
        app = make_app()
        for text in ("Remind me to sign the lease tomorrow", "add call Priya", "Please add a task: check the geyser", "I need to pay the plumber"):
            self.assertTrue(app.action("day-say", {"text": text})["handled"], text)
        for text in ("What can you do?", "address the letter", "how is the weather"):
            self.assertEqual(app.action("day-say", {"text": text}), {"handled": False}, text)
        self.assertEqual({t["text"] for t in app.action("day", {})["brief"]["first"]},
                         {"Sign the lease", "Call Priya", "Check the geyser", "Pay the plumber"})


class List(unittest.TestCase):
    def test_done_later_undo_waiting_and_remove_are_kept(self):
        app = make_app()
        one, two = (app.action("day-add", {"text": t})["task"]["id"] for t in ("Sign the lease today", "Pay the plumber today"))
        app.action("day-done", {"id": one})
        self.assertEqual(app.action("day", {})["done"], ["Sign the lease"])
        app.action("day-undo", {"id": one})             # in the same second
        view = App(Config(), Worker(Config())).action("day", {})      # after a restart
        self.assertEqual((view["done"], len(view["brief"]["first"])), ([], 2))
        app.action("day-later", {"id": two})
        view = app.action("day", {})
        self.assertEqual((view["later"], [t["due_at"] for t in view["brief"]["first"]][0]), ([two], day._now().date().isoformat()))
        with patch.object(day, "_now", lambda: datetime.now(day.LOCAL_TZ) + timedelta(days=1)):
            self.assertEqual(app.action("day", {})["later"], [], "it comes back the next day")
        app.action("day-now", {"id": two})
        self.assertEqual(app.action("day", {})["later"], [])
        app.action("day-wait", {"id": two, "who": "the plumber"})
        task = next(t for t in app.action("day", {})["brief"]["first"] if t["id"] == two)
        self.assertEqual((task["status"], task["waiting_on"]), ("waiting", "the plumber"))
        self.assertIn("error", app.action("day-wait", {"id": two, "who": " "}))
        self.assertIsNone(app.action("day-due", {"id": two, "due": ""})["task"]["due_at"])
        app.action("day-remove", {"id": two})
        self.assertEqual([t["id"] for t in app.action("day", {})["brief"]["first"]], [one])

    def test_bad_input_is_a_sentence_not_a_crash(self):
        app = make_app()
        for name, body in (("day-add", {}), ("day-add", {"text": "x" * 201}), ("day-add", {"text": "remind me to"}), ("day-done", {"id": "nope"}),
                           ("day-find", {}), ("day-open", {"root": "x", "path": "y"}), ("day-nonsense", {"id": "x"})):
            self.assertIn("error", app.action(name, body), name)

    def test_fire_paperwork_is_not_a_fire(self):
        app = make_app()
        for text in ("Renew the fire extinguisher contract", "Fire in the clubhouse", "Fire extinguisher used in a fire"):
            app.action("day-add", {"text": text})
        levels = {t["text"]: t["level"] for t in app.action("day", {})["brief"]["first"]}
        self.assertEqual(levels, {"Renew the fire extinguisher contract": "low", "Fire in the clubhouse": "urgent", "Fire extinguisher used in a fire": "urgent"})


class Asking(unittest.TestCase):
    def test_every_detail_he_agrees_to_is_shown(self):
        app = make_app()
        ask(app, "outlook_confirmed_send", {"from_job": "job-9", "mailbox": "me@example.test", "to": ["a@example.test", "b@example.test"], "cc": [],
                                            "subject": "Levy", "body": "Line one\nLine two", "attachments": ["Levy.pdf"], "surprise": "yes"})
        view = app.action("day", {})["approvals"][0]
        rows = dict(map(tuple, view["rows"]))
        self.assertEqual((view["title"], rows["To"], rows["Message"], rows["Attached"]), ("Send this email?", "a@example.test\nb@example.test", "Line one\nLine two", "Levy.pdf"))
        self.assertEqual(rows["Surprise"], "yes", "a detail with no words of its own is still shown")
        self.assertNotIn("Copy to", rows)
        self.assertIn("job-9", view["exact"])

    def test_plain_words_and_unknown_tools(self):
        app = make_app()
        ask(app, "browser_task", {"site": "WeConnectU", "task": "Open the complaints", "details": [{"name": "building", "value": "Practice Court"}]}, "a1")
        ask(app, "screen_open_file", {"ref": "docs:Azores/2022/Levy.pdf#sha256=abc", "screen": 2}, "a2")
        ask(app, "brand_new_tool", {"thing": {"a": 1}}, "a3")
        views = {a["id"]: a for a in app.action("day", {})["approvals"]}
        self.assertEqual((views["a1"]["title"], views["a1"]["rows"]), ("Open the complaints", [["Building", "Practice Court"]]))
        self.assertEqual((views["a2"]["title"], views["a2"]["rows"][0]), ("Open Levy.pdf?", ["File", "docs:Azores/2022/Levy.pdf"]))
        self.assertEqual((views["a3"]["title"], views["a3"]["rows"]), ("Brand new tool?", [["Thing", "a: 1"]]))

    def test_a_request_that_ran_out_is_not_offered(self):
        app = make_app()
        ask(app, "browser_task", {"site": "x", "task": "Old"}, "old")
        ask(app, "screen_observe", {"question": "What is this?"}, "quick")
        later = time.time() + 120
        with patch.object(day.time, "time", lambda: later):
            view = app.action("day", {})
        self.assertEqual([a["id"] for a in view["approvals"]], ["old"])
        with patch.object(day.time, "time", lambda: later + 600):
            self.assertEqual(app.action("day", {})["approvals"], [])

    def test_work_is_told_in_plain_words(self):
        app = make_app()
        store = app.worker.store
        for job, kind, params, status, result in (
            ("j1", "filepath_search", {"query": "levy"}, "completed", {"headline": "3 candidate(s)", "summary": {"candidates": [1, 2, 3]}}),
            ("j2", "browser_task", {"site": "wcu", "task": "Open complaints"}, "failed", None), ("j3", "made_up", {}, "completed", {}),
            ("j4", "file_index_status", {}, "completed", {})):
            store.receive(job, kind, params, "pi")
            store.update(job, status=status, result=result, message="It broke")
        jobs = {j["id"]: j for j in app.action("day", {})["jobs"]}
        self.assertEqual((jobs["j1"]["title"], jobs["j1"]["about"]), ("Looked for “levy”", "Found 3 possible files."))
        self.assertEqual((jobs["j2"]["word"], jobs["j2"]["about"]), ("Didn't work", "It broke"))
        self.assertEqual(set(jobs), {"j1", "j2", "j3"})


class Calendar(unittest.TestCase):
    class Outlook:
        def __init__(self):
            self.mailbox, self.calls, self.fail = "me@example.test", [], False

        def calendar_account(self):
            return self.mailbox

        def appointments(self, mailbox, start, end):
            self.calls.append((mailbox, start.isoformat(), end - start))
            if self.fail:
                raise RuntimeError("offline")
            at = lambda d, h: {"dateTime": (start + timedelta(days=d, hours=h)).astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.0000000"), "timeZone": "UTC"}
            return [{"subject": "Trustees", "start": at(0, 9.5), "location": {"displayName": "Office"}}, {"subject": "Gone", "start": at(0, 10), "isCancelled": True},
                    {"subject": "Leave", "isAllDay": True, "start": {"dateTime": (start + timedelta(days=1)).strftime("%Y-%m-%dT00:00:00.0000000")}}, {"subject": "", "start": at(1, 0.5)}]

    def settle(self, appointments, state):
        for _ in range(100):
            if (view := appointments.view())["state"] == state:
                return view
            time.sleep(.02)
        self.fail(f"never {state}")

    def test_local_times_all_day_and_cancelled(self):
        outlook = self.Outlook()
        view = self.settle(day.Appointments(outlook), "ready")
        self.assertEqual([(e["day"], e["at"], e["text"], e["where"]) for e in view["events"]],
                         [(0, "09:30", "Trustees", "Office"), (1, "", "Leave", ""), (1, "00:30", "Appointment", "")])
        self.assertTrue(outlook.calls[0][1].endswith("T00:00:00+02:00"))

    def test_signed_out_shows_nothing_and_a_failure_keeps_the_last_list(self):
        outlook = self.Outlook()
        appointments = day.Appointments(outlook)
        self.settle(appointments, "ready")
        outlook.fail, appointments.next = True, 0
        self.assertEqual(len(self.settle(appointments, "problem")["events"]), 3)
        outlook.mailbox = None
        self.assertEqual(appointments.view(), {"state": "off", "events": []})


class Files(unittest.TestCase):
    def test_find_and_open_only_inside_his_folders(self):
        app = make_app()
        folder = Path(tempfile.mkdtemp())
        (folder / "Azores").mkdir()
        (folder / "Azores" / "Levy statement 2022.txt").write_text("Levy statement for the Azores", encoding="utf-8")
        (folder / "Azores" / "Levy tool.bat").write_text("echo", encoding="utf-8")
        (folder.parent / "outside.txt").write_text("no", encoding="utf-8")
        fileindex.register_roots({"docs": str(folder)})
        fileindex.refresh("win-test")
        found = app.action("day-find", {"query": "levy statement"})["files"]
        first = next(f for f in found if f["name"] == "Levy statement 2022.txt")
        self.assertEqual((first["where"], first["opens"]), ("Azores", True))
        opened, shown = [], []
        with patch.object(day.os, "startfile", opened.append, create=True), patch.object(winutil, "reveal_in_explorer", shown.append):
            self.assertEqual(app.action("day-open", first), {"ok": True})
            app.action("day-open", {**first, "folder": True})
            app.action("day-open", {"root": "docs", "path": "Azores/Levy tool.bat"})
            for bad in ("../outside.txt", str(folder.parent / "outside.txt"), "Azores", "missing.txt"):
                self.assertIn("error", app.action("day-open", {"root": "docs", "path": bad}), bad)
        self.assertEqual([Path(p).name for p in opened], ["Levy statement 2022.txt"])
        self.assertEqual([p.name for p in shown], ["Levy statement 2022.txt", "Levy tool.bat"], "programs are shown, never run")


@unittest.skipUnless(br.chrome_path() if hasattr(br, "chrome_path") else True, "Chrome isn't installed")
class Pages(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from playwright.sync_api import sync_playwright
        cls.app = make_app()
        cls.port = cls.app.serve()
        cls.play = sync_playwright().start()
        cls.chrome = cls.play.chromium.launch(channel="chrome")

    @classmethod
    def tearDownClass(cls):
        cls.chrome.close()
        cls.play.stop()
        cls.app.server.shutdown()

    def open(self, path="/Desk/index.html"):
        page = self.chrome.new_page(viewport={"width": 1366, "height": 768})
        self.errors = []
        page.on("pageerror", lambda e: self.errors.append(str(e)))
        page.goto(f"http://127.0.0.1:{self.port}{path}#t={self.app.token}")
        return page

    def test_a_day(self):
        page = self.open()
        page.wait_for_selector("text=Your list is clear")
        self.assertFalse(page.is_visible("text=Sample data"))
        self.assertFalse(page.is_visible("nav >> text=Email"))
        page.fill("#question", "Remind me to pay the plumber today")
        page.press("#question", "Enter")
        page.wait_for_selector("h1:has-text('Pay the plumber')")
        page.click("#view >> text=Done")
        page.wait_for_selector("text=Your list is clear")
        page.click("#note >> text=Undo")
        page.wait_for_selector("h1:has-text('Pay the plumber')")
        end = time.time() + 5             # the page shows it at once and saves it just after
        while self.app.action("day", {})["done"] and time.time() < end:
            page.wait_for_timeout(50)
        self.assertEqual(self.app.action("day", {})["done"], [])
        # Winston's question comes first, on its own, and answering it brings the day back.
        said = []
        with patch.object(self.app.worker, "decline_pending", lambda key: said.append(key) or {"ok": True}):
            ask(self.app, "browser_task", {"site": "WeConnectU", "task": "<b>Open</b> the complaints"}, "page-1")
            page.wait_for_selector("text=I need your OK", timeout=8000)
            self.assertEqual(page.inner_text("h1"), "<b>Open</b> the complaints")
            page.click("nav >> text=Tasks")
            page.wait_for_selector("text=I need you: ")
            page.click("text=I need you: ")
            page.click("#view >> text='No'")
            page.wait_for_selector("h1:has-text('Pay the plumber')")
        self.assertEqual(said, ["page-1"])
        # Half-typed words survive Winston's own updates.
        page.click("nav >> text=Tasks")
        page.fill("#add", "Half a thou")
        self.app.action("day-add", {"text": "Something from elsewhere"})
        page.wait_for_timeout(3500)
        self.assertEqual(page.input_value("#add"), "Half a thou")
        self.assertEqual(self.errors, [])
        page.close()

    def test_settings_and_the_way_back(self):
        page = self.open("/")
        page.wait_for_selector("#m365Now:has-text('Not connected')")
        self.assertFalse(page.is_visible("#enrollForm"), "the technical part is closed")
        page.click("nav >> text=Winston’s work")
        page.wait_for_selector("h1:has-text(\"Winston's work\")")
        page.click("nav >> text=Settings")
        page.wait_for_selector("h1:has-text('Settings')")
        self.assertEqual(self.errors, [])
        page.close()

    def test_nothing_is_wider_than_the_window(self):
        for path in ("/Desk/index.html", "/Desk/index.html?page=tasks", "/Desk/index.html?page=find", "/Desk/index.html?page=work", "/"):
            page = self.open(path)
            for width in (460, 820, 1120, 1920):
                page.set_viewport_size({"width": width, "height": 760})
                page.wait_for_timeout(150)
                self.assertLessEqual(page.evaluate("document.documentElement.scrollWidth"), width, f"{path} at {width}")
            page.close()


if __name__ == "__main__":
    unittest.main()
