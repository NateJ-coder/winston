"""A tick that Microsoft was never asked about counts for nothing, and the self-check says which kind it is."""
from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from winston import outlook, selfcheck  # noqa: E402
from test_selfcheck import Cfg, status  # noqa: E402

ROOT = Path(__file__).resolve().parents[2]


class Ticks(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.box = outlook.Outlook(Path(folder.name))
        self.key = outlook._account_key(outlook.MAILBOX)

    def signed(self, **capabilities):
        self.box.registry[self.key] = {"id": self.key, "mailbox": outlook.MAILBOX, "state": "signed_in", "capabilities": {
            name: {"requested": True, "state": state} for name, state in capabilities.items()}}

    def said(self, cfg=None):
        return "\n".join(selfcheck.lines(status(), cfg or Cfg(), self.box, ping=lambda: None, now=2000.0, version="test"))

    def test_not_ticked(self):
        self.signed(outlook_index="verified")
        self.assertEqual(self.box.standing("outlook_read"), "none")
        self.assertIn("Read an email: NOT READY: “Read your emails” is not ticked", self.said())
        self.assertIn("Send an email: NOT READY: sending is not ticked", self.said())

    def test_ticked_but_connect_never_pressed(self):
        self.signed(outlook_index="verified")
        self.box.want(outlook.MAILBOX, ["outlook_index", "outlook_read", "outlook_send", "not-a-choice"])
        self.assertEqual(self.box.standing("outlook_read"), "ticked")
        self.assertIsNone(self.box.account_for("outlook_read"), "a remembered tick grants nothing")
        self.assertNotIn("outlook_read", self.box.registry[self.key]["capabilities"])
        again = outlook.Outlook(self.box.directory)          # the app was closed and opened: the tick is still known
        self.assertEqual(again._wanted()[outlook.MAILBOX], ["outlook_index", "outlook_read", "outlook_send"])
        said = self.said()
        self.assertIn("Read an email: NOT READY: ticked, but Connect was never pressed", said)
        self.assertIn("Send an email: NOT READY: ticked, but Connect was never pressed", said)
        self.assertIn("Drafts still work", said)

    def test_asked_but_microsoft_did_not_agree(self):
        self.signed(outlook_index="verified", outlook_send="needs_consent")
        self.assertEqual(self.box.standing("outlook_send"), "refused")
        self.assertIsNone(self.box.account_for("outlook_send"), "asked for is not given")
        self.assertIn("Send an email: NOT READY: ticked and asked for, but Microsoft did not agree", self.said())
        self.box.work[self.key] = "waiting"
        self.assertEqual(self.box.standing("outlook_send"), "asking")
        self.assertIn("the Microsoft page is open now", self.said())

    def test_given_and_then_switched_off_in_preferences(self):
        self.signed(outlook_index="verified", outlook_read="needs_verification", outlook_send="verified")
        self.assertEqual(self.box.standing("outlook_send"), "ready")
        self.assertEqual(self.box.account_for("outlook_send"), outlook.MAILBOX)
        self.assertIn("Send an email: ready", self.said())
        self.assertIn("Read an email (mailbox at sectionalts.co): ready", self.said())
        self.assertIn("Send an email: NOT READY: “Sending email” is switched off in Settings.", self.said(Cfg(preferences={"help_send": "off"})))

    def test_asking_for_more_keeps_what_was_given(self):
        self.signed(outlook_index="verified", outlook_read="verified")
        seen = {}
        self.box._sign_in = lambda account_id, scopes, account: seen.update(scopes=scopes)
        self.box.start(outlook.MAILBOX, ["outlook_send"])
        import time
        for _ in range(100):
            if seen:
                break
            time.sleep(0.02)
        held = self.box.registry[self.key]["capabilities"]
        self.assertEqual(held["outlook_read"]["state"], "verified")
        self.assertEqual(held["outlook_index"]["state"], "verified")
        self.assertEqual(held["outlook_send"]["state"], "needs_consent")
        self.assertEqual(self.box.account_for("outlook_read"), outlook.MAILBOX)

    def test_only_his_two_work_addresses_can_be_remembered(self):
        with self.assertRaises(outlook.ConnectionProblem):
            self.box.want("someone@example.test", ["outlook_read"])

    def test_an_older_connector_still_gets_the_plain_line(self):
        old = SimpleNamespace(signed_in=lambda: outlook.MAILBOX, account_for=lambda *wanted: None)
        said = "\n".join(selfcheck.lines(status(), Cfg(), old, ping=lambda: None, now=2000.0, version="test"))
        self.assertIn("Read an email: NOT READY: “Read your emails” is not ticked", said)

    def test_the_page_says_so_beside_the_tick_and_names_the_button(self):
        page = (ROOT / "desk" / "Welcome UI" / "m365.js").read_text(encoding="utf-8")
        for words in ("Ticked, but not switched on yet.", "Update what I may use for this mailbox", "microsoft365-wanted",
                      'state !== "needs_consent"', "winston-m365-ticks:"):
            self.assertIn(words, page)
        self.assertIn('"microsoft365-wanted"', (ROOT / "Winston" / "winston" / "server.py").read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
