"""Winston's check of himself: plain lines for Nate, ready and not ready, and nothing private in them."""
from __future__ import annotations

import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "Winston"))
sys.path.insert(0, str(ROOT / "Winston" / "tools"))
from winston import selfcheck  # noqa: E402

PRIVATE = ["craig@sectionalts.co", "craig", "+27821234567", "Levy statement", "Thandi", "C:\\Users\\Craige\\Documents", "hunter2", "100.64.0.9"]


class Cfg(dict):
    def set(self, key, value):
        self[key] = value


def connector(signed=True, ticks=("outlook_read", "calendar_read", "outlook_send")):
    return SimpleNamespace(signed_in=lambda: "craig@sectionalts.co" if signed else None,
                           account_for=lambda *wanted: "craig@sectionalts.co" if signed and set(wanted) & set(ticks) else None)


def status(**change):
    base = {
        "resting": False, "mode": "pi", "start_at_sign_in": True, "nate_alert_number": "+27821234567",
        "worker": {"code": "connected", "label": "Connected", "simulated": False, "since": 1000.0, "detail": "craig@100.64.0.9"},
        "pi": {"host": "100.64.0.9", "user": "craig"}, "roots": {"sample": {"path": "C:\\Users\\Craige\\Documents"}},
        "capabilities": {"ai_key_saved": True}, "camera": {"requested": True}, "signature": {"saved": True},
        "welcome_runtime": {"voice": {"catalog": [{"name": "Thandi"}, {"name": "x"}]}, "camera": {"pi_ready": True}},
        "mailboxes": {"added": [{"address": "admin@fuzio.co.za", "may_read": True}, {"address": "craig@stsec.co", "may_read": False}]},
        "jobs": [{"headline": "Levy statement for Thandi"}], "events": [{"text": "password hunter2"}], "sender": {"address": "craig@sectionalts.co"},
    }
    return base | change


class SelfCheck(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.report = Path(tmp.name)
        (self.report / "2026-12-28.txt").write_text(
            "09:01:02 warn: could not read “Levy statement” from Thandi\n09:05:00 error: craig@sectionalts.co refused\nnot a line\n", encoding="utf-8")

    def said(self, st=None, cfg=None, conn=None, ping=None, **more):
        cfg = Cfg(welcome_settings={"voice": {"id": "voice-1"}}, screen_analysis_enabled=True) if cfg is None else cfg
        return selfcheck.lines(st or status(), cfg, connector() if conn is None else conn,
                               ping or (lambda: {"ok": True, "available": True, "state": "waiting", "voice": "", "piper": True}),
                               self.report, now=1000.0 + 600, version="51480a064d49", **more)

    def test_everything_ready_says_so_in_plain_lines(self):
        text = "\n".join(self.said())
        for line in ("Winston on this PC: build 51480a064d49", "Desk unit: connected over Tailscale; this has been so since 10 minutes ago.",
                     "Desk unit answered just now: yes.", "Desk microphones: on, waiting for his name", "Piper, the stand-in voice: present.",
                     "Read an email (mailbox at sectionalts.co): ready", "Send an email: ready", "Read the calendar: ready", "Look at his screen: ready",
                     "Find a file: ready", "Sign a PDF: ready", "Lookup page on his screen: ready", "Other mailbox at fuzio.co.za: ready to be read",
                     "Other mailbox at stsec.co: NOT READY: “Winston may read this” is not ticked",
                     "Face check at a waking touch: on.", "Nate’s alert number typed in Settings: yes.", "Starts when he signs in to Windows: yes.",
                     "Report folder can be written: yes.", "2026-12-28 09:05:00  error", "2026-12-28 09:01:02  warn", "Voices: 2 listed by the desk unit; one is chosen: yes."):
            self.assertIn(line, text)
        self.assertNotIn("NOT CONNECTED", text)

    def test_nothing_private_is_in_the_lines(self):
        for text in ("\n".join(self.said()), "\n".join(self.said(status(mode="demo")))):
            for secret in PRIVATE:
                self.assertNotIn(secret.casefold(), text.casefold(), secret)
            self.assertNotRegex(text, r"\+?\d{9,}")
            self.assertNotRegex(text, r"[\w.]+@[\w.]+")

    def test_each_thing_that_is_not_ready_says_why_and_which_setting(self):
        nothing = "\n".join(self.said(status(roots={}, capabilities={}, signature={"saved": False}, start_at_sign_in=False, nate_alert_number="", camera={}, mailboxes={"added": []},
                                             welcome_runtime={"voice": {"catalog": []}, "camera": {}}),
                                      cfg=Cfg(), conn=connector(signed=False),
                                      ping=lambda: {"ok": True, "state": "off", "voice": "today's speaking limit is used up", "piper": False}))
        for line in ("Read an email: NOT READY: not signed in to Microsoft (Settings, Email and calendar, Connect Microsoft 365).",
                     "Read the calendar: NOT READY: the calendar is not connected",
                     "Look at his screen: NOT READY: Looking at your screen is switched off. You can switch it on in Settings.",
                     "Find a file: NOT READY: no documents folder is chosen (Settings, Your documents).",
                     "Lookup page on his screen: NOT READY: no Claude key is saved on this PC",
                     "Send an email: NOT READY: sending is not ticked", "Draft an email: ready", "Sign a PDF: NOT READY: no signature is saved yet",
                     "Desk microphones: NOT READY: the talking part on the desk unit is not running",
                     "Voice on the desk: NOT READY: today's speaking limit is used up", "Piper, the stand-in voice: NOT PRESENT",
                     "Other mailboxes (fuzio.co.za, Proton): none added", "Face check at a waking touch: off",
                     "Nate’s alert number typed in Settings: no", "Starts when he signs in to Windows: NO", "one is chosen: no"):
            self.assertIn(line, nothing)
        unticked = "\n".join(self.said(conn=connector(ticks=("calendar_read",))))
        self.assertIn("Read an email: NOT READY: “Read your emails” is not ticked", unticked)
        off = "\n".join(self.said(cfg=Cfg(screen_analysis_enabled=True), st=status()))
        self.assertIn("Send an email: ready", off)

    def test_a_desk_unit_that_is_away_or_silent_is_said_first(self):
        away = "\n".join(self.said(status(worker={"code": "reconnecting", "label": "Reconnecting…", "simulated": False, "since": 400.0})))
        self.assertIn("Desk unit: NOT CONNECTED (Reconnecting) over Tailscale", away)
        self.assertIn("Read an email: NOT READY: the desk unit is not connected, and every request comes through it.", away)
        self.assertNotIn("answered just now", away)
        def broken():
            raise OSError("gone")
        silent = "\n".join(self.said(ping=broken))
        self.assertIn("Desk unit answered just now: NO.", silent)
        practice = "\n".join(self.said(status(mode="demo", worker={"code": "connected", "simulated": True})))
        self.assertIn("practice mode", practice)
        office = "\n".join(self.said(status(pi={"host": "192.168.3.50"})))
        self.assertIn("over the office network", office)

    def test_the_running_app_answers_a_request_left_in_the_report_folder_and_only_then(self):
        app = SimpleNamespace(status=status, cfg=Cfg(), worker=SimpleNamespace(transport=None, m365=connector()), outlook=None)
        stop = threading.Event()
        with patch("winston.paths.sub", lambda name: self.report):
            watcher = threading.Thread(target=selfcheck.watch, args=(app, stop, 0.05), daemon=True)
            watcher.start()
            time.sleep(0.3)
            self.assertFalse((self.report / selfcheck.ANSWER).exists(), "nothing is written until it is asked for")
            (self.report / selfcheck.ASK).write_text("", encoding="utf-8")
            end = time.time() + 5
            while (self.report / selfcheck.ASK).exists() and time.time() < end:
                time.sleep(0.05)
            stop.set()
            watcher.join(2)
        text = (self.report / selfcheck.ANSWER).read_text(encoding="utf-8")
        self.assertTrue(text.startswith("Winston's check of himself, 20"))
        self.assertIn("Desk unit answered just now: NO.", text)

    def test_the_laptop_asks_waits_and_prints_and_says_plainly_when_nobody_answers(self):
        import send_to_pc
        asked = []

        def run(command, **kw):
            asked.append(command[-1])
            out = "asked" if "check.ask & echo asked" in command[-1] else "waiting" if len(asked) < 4 else "Winston's check of himself\nDesk unit: connected"
            return SimpleNamespace(returncode=0, stdout=out)
        with patch("builtins.print") as shown:
            self.assertEqual(send_to_pc.check("pc", run=run, pause=lambda s: None), 0)
        self.assertIn("Desk unit: connected", shown.call_args[0][0])
        self.assertTrue(all("Report" in c and c.startswith('cmd /c "') for c in asked))
        self.assertFalse(any(word in " ".join(asked).casefold() for word in ("powershell", "taskkill", "copy ", "move ", "rmdir")), "it only leaves and reads its own two files")
        with patch("builtins.print"):
            silent = send_to_pc.check("pc", run=lambda c, **k: SimpleNamespace(returncode=0, stdout="asked" if "echo asked" in c[-1] else "waiting"), pause=lambda s: None, tries=3)
            none = send_to_pc.check("pc", run=lambda c, **k: SimpleNamespace(returncode=0, stdout="nofolder"), pause=lambda s: None)
        self.assertEqual((silent, none), (1, 3))                                     # 3: the build on his PC is from before this check, so it was not tested


if __name__ == "__main__":
    unittest.main()
