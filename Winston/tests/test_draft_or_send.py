"""Draft or send? What he says, and what Winston takes from it. Nothing here is sent anywhere."""
from __future__ import annotations

import datetime as dt
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

HOME = tempfile.mkdtemp(prefix="winston-draft-or-send-")
os.environ["WINSTON_HOME"] = HOME
ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / "Winston"), str(ROOT / "pi")]

from winston import commands, mailwords, outlook  # noqa: E402
from winston.jobs import writemail  # noqa: E402
import whatsapp_dialogue  # noqa: E402

WISH = {
    "draft": ["Draft an email to Antonio saying the plumber comes on Friday", "please draft a mail to Bev", "Can you draft an email to the trustees?",
              "Draft an email to Bob saying please send me the invoice", "Draft an email asking Bob to send the keys", "Draft an email to Bob, but don't send it",
              "Send an email to Bob saying hello, but don’t send it yet", "Send it to me as a draft", "Send me a draft", "Draft it. Do not send",
              "Write to Bob without sending it", "Draft the Azores report for 2022", "Draft an email: send the money today"],
    "send": ["Send an email to Antonio saying the plumber comes on Friday", "please send Bob an email", "Send the draft", "Send it", "Draft an email to Bob and send it",
             "Send an email to Bob saying don't send the invoice", "Send an email to Bob saying the draft minutes are ready", "Send the Azores report for 2022",
             "Send an email to Bob: draft minutes attached"],
    "": ["Email Bob that the lift is fixed", "Write an email to Bob", "Send me the Azores report", "Find the Azores report", "What did Bob say?",
         "Email Bob saying please send the invoice"],
}
REQUEST = {
    "Draft an email to Antonio saying the plumber comes on Friday": ("draft", "Antonio", "", "the plumber comes on Friday"),
    "Send an email to Antonio about the lift saying it's fixed": ("send", "Antonio", "the lift", "it's fixed"),
    "Please send Antonio an email saying that the lift is fixed": ("send", "Antonio", "", "the lift is fixed"),
    "Could you draft a quick email to Bob and Sarah about Friday: we start at nine.": ("draft", "Bob and Sarah", "Friday", "we start at nine."),
    "Email Bob that the lift is fixed": ("draft", "Bob", "", "the lift is fixed"),
    "Send an email to bob@example.com telling him the lift is fixed": ("send", "bob@example.com", "", "the lift is fixed"),
    "Send an email to Bob asking if he can come on Monday": ("send", "Bob", "", "I'd like to ask if he can come on Monday"),
    "Send an email to Bob saying hello, but don't send it yet": ("draft", "Bob", "", "hello"),
    "Draft an email to Bob": ("draft", "Bob", "", ""),
    "Write an email": ("draft", "", "", ""),
}


class Words(unittest.TestCase):
    def test_only_the_word_he_uses_decides(self):
        for wanted, lines in WISH.items():
            for line in lines:
                with self.subTest(line):
                    self.assertEqual(mailwords.wish(line), wanted)

    def test_an_email_in_one_line(self):
        for line, wanted in REQUEST.items():
            with self.subTest(line):
                self.assertEqual(tuple(mailwords.request(line)[k] for k in ("then", "to", "subject", "message")), wanted)

    def test_other_lines_are_left_alone(self):
        for line in ("Remind me to send an email to Bob", "Send the plumber on Friday", "Draft the budget", "Show me where to send this", "stop", "Find Bob's email",
                     "I can't send my email", "My email is slow"):
            with self.subTest(line):
                self.assertIsNone(mailwords.request(line))

    def test_send_it(self):
        for line in ("Send it", "send it.", "Yes, send it", "Great, send that off please", "OK send the draft", "Send the email now"):
            self.assertTrue(mailwords.send_last(line), line)
        for line in ("Send it to Bob saying hello", "don't send it", "Send an email to Bob", "Send it tomorrow", "yes"):
            self.assertFalse(mailwords.send_last(line), line)


class Desk(unittest.TestCase):
    """The line he types in Ask Winston, or in the bar over any program."""

    def setUp(self):
        self.asked, self.jobs = [], []
        self.app = SimpleNamespace(cfg={"mode": "pi"}, worker=SimpleNamespace(
            email_request=lambda **f: self.asked.append(f), store=SimpleNamespace(list=lambda n, source: self.jobs)))

    def test_draft_and_send_say_what_will_happen(self):
        self.assertIn("won't be sent", commands.email(self.app, "Draft an email to Antonio saying hello")["said"].replace("’", "'"))
        self.assertIn("press Send it", commands.email(self.app, "Send an email to Antonio saying hello")["said"])
        self.assertEqual([a["then"] for a in self.asked], ["draft", "send"])

    def test_a_missing_part_is_asked_for_and_his_words_stay(self):
        out = commands.email(self.app, "Send an email to Antonio")
        self.assertTrue(out["keep"] and "Draft an email to" in out["said"])
        self.assertEqual(self.asked, [])

    def test_send_it_is_about_the_last_draft_and_only_once(self):
        self.assertIn("haven't drafted", commands.email(self.app, "send it")["said"].replace("’", "'"))
        self.jobs[:] = [{"id": "job-1", "kind": "email_write", "status": "completed", "params": {}, "result": {"draft_file": "x"}}]
        commands.email(self.app, "send it")
        self.assertEqual(self.asked, [{"job_id": "job-1"}])
        self.jobs.insert(0, {"id": "job-2", "kind": "outlook_confirmed_send", "status": "completed", "params": {"from_job": "job-1"}, "result": {}})
        self.assertIn("already gone", commands.email(self.app, "send it")["said"])
        self.assertEqual(len(self.asked), 1)


class Config(dict):
    def set(self, key, value):
        self[key] = value


def context(connector=None, **cfg):
    data = Config(welcome_settings={"name": "Craige"}, **cfg)
    return SimpleNamespace(w=SimpleNamespace(cfg=data, m365=connector), drafts_dir=str(Path(HOME) / "drafts"), simulated=False,
                           sender={"name": "Winston demo sender", "address": "demo.sender@example.invalid"}, step=lambda t: None, log=lambda t: None,
                           now_iso=lambda: dt.datetime.now().isoformat())


class Connected:
    """An Outlook that is signed in but can't be reached, so the draft stays on this PC."""
    _message_preview = staticmethod(outlook.Microsoft365._message_preview)

    def selected_draft_mailbox(self):
        return outlook.MAILBOX

    def prepare_unsent_draft(self, **_):
        raise outlook.TemporaryConnectionProblem("offline")


class Writing(unittest.TestCase):
    def write(self, job, ctx=None, **params):
        return writemail.run(job, {"to": "Antonio at antonio@example.invalid", "message": "the plumber comes on Friday", **params}, ctx or context())

    def test_it_reads_like_a_letter(self):
        out = self.write("job-a")
        self.assertEqual(out["body"].replace("\r\n", "\n"), "Dear Antonio,\n\nThe plumber comes on Friday.\n\nKind regards,\nCraige\n")
        self.assertEqual((out["subject"], out["recipient"]), ("The plumber comes on Friday", "antonio@example.invalid"))
        self.assertTrue(Path(out["draft_file"]).is_file())
        kept = self.write("job-b", message="Hi Tony,\n\nSee you Friday.\n\nThanks,\nCraige")
        self.assertEqual(kept["body"].count("Craige"), 1)
        self.assertNotIn("Dear", kept["body"])

    def test_an_address_is_asked_for_once(self):
        first = self.write("job-c", to="Sipho")
        self.assertEqual((first["job_status"], "draft_file" in first), ("partial", False))
        self.assertIn("Sipho at", first["headline"])
        self.write("job-d", to="Sipho Dlamini <sipho@example.invalid>")
        self.assertEqual(self.write("job-e", to="sipho")["recipient"], "sipho@example.invalid")
        self.write("job-f", to="Sipho Ndlovu sipho.n@example.invalid")
        self.assertIn("more than one", self.write("job-g", to="Sipho")["headline"])
        self.write("job-h0")
        both = self.write("job-h", to="Antonio and Sipho Dlamini")
        self.assertEqual(both["recipient"], "antonio@example.invalid, sipho@example.invalid")

    def test_draft_is_never_ready_and_send_is_only_ready_when_it_can_go(self):
        ready = context(Connected())
        self.assertEqual([self.write("job-i", ready)["send_ready"], self.write("job-j", ready, then="send")["send_ready"]], [False, True])
        self.assertIn("not sent", self.write("job-i", ready)["headline"])
        for ctx, why in ((context(), "isn’t connected"), (context(Connected(), preferences={"help_send": "off"}), "switched off")):
            out = self.write("job-k", ctx, then="send")
            self.assertEqual((out["send_ready"], why.replace("’", "'") in out["headline"].replace("’", "'")), (False, True), out["headline"])
        self.assertEqual(json.loads((Path(HOME) / "drafts/job-j/verification.json").read_text())["sent"], False)


class Private(unittest.TestCase):
    def test_addresses_and_numbers_stay_on_the_pi_and_come_back_right(self):
        said = "Send an email to a@example.com, copy b@example.com, my number is 082 555 0101 not 011 555 0199. Again a@example.com"
        hidden = whatsapp_dialogue.minimize(said)
        self.assertEqual(hidden, "Send an email to [email], copy [email 2], my number is [number] not [number 2]. Again [email]")
        self.assertEqual(whatsapp_dialogue.restore(hidden, said), said)
        self.assertIsNone(whatsapp_dialogue.restore("Call [number 3]", said))


if __name__ == "__main__":
    unittest.main()
