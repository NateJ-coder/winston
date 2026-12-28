"""Draft or send? What he says, and what Winston takes from it. Nothing here is sent anywhere."""
from __future__ import annotations

import datetime as dt
import json
import os
import sys
import tempfile
import time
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

writemail.SECONDS_TO_STOP = 0.05

WISH = {
    "draft": ["Draft an email to Antonio saying the plumber comes on Friday", "please draft a mail to Bev", "Can you draft an email to the trustees?",
              "Draft an email to Bob saying please send me the invoice", "Draft an email asking Bob to send the keys", "Draft an email to Bob, but don't send it",
              "Send an email to Bob saying hello, but don’t send it yet", "Send it to me as a draft", "Send me a draft", "Draft it. Do not send",
              "Write to Bob without sending it", "Draft the Azores report for 2022", "Draft an email: send the money today",
              "Don't send an email to Bob", "Send an email to Bob saying hello, but let me see it first", "Send Bob an email saying hi once I've checked it",
              "Send an email to Bob tomorrow saying hello", "Send an email to Bob on Monday about parking", "Send Bob an email with the invoice attached",
              "Never send emails to Bob", "Send it at 9"],
    "send": ["Send an email to Antonio saying the plumber comes on Friday", "please send Bob an email", "Send the draft", "Send it", "Draft an email to Bob and send it",
             "Send an email to Bob saying don't send the invoice", "Send an email to Bob saying the draft minutes are ready", "Send the Azores report for 2022",
             "Send an email to Bob: the draft minutes are done",
             "Send an email to Bob about the meeting on Friday saying we start at nine", "Can you send an email to Bob saying hello?", "Yes, send it please"],
    "": ["Email Bob that the lift is fixed", "Write an email to Bob", "Send me the Azores report", "Find the Azores report", "What did Bob say?",
         "Email Bob saying please send the invoice", "Did you send the email to Bob?", "Should I send an email to Bob?", "How do I send an email?",
         "Is it safe to send the draft"],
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
    "Send an email to Bob saying hello, but let me see it first": ("draft", "Bob", "", "hello"),
    "Send an email to Bob saying the lift is fixed. Let me check it first": ("draft", "Bob", "", "the lift is fixed."),
    "Send Bob an email saying hi once I have checked it": ("draft", "Bob", "", "hi"),
    "Send an email to Bob saying let me know when you can see it": ("draft", "Bob", "", "let me know when you can see it"),
    "Send an email to Bob saying the plumber came and he fixed it": ("send", "Bob", "", "the plumber came and he fixed it"),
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
        self.assertIn("won’t be sent", commands.email(self.app, "Draft an email to Antonio saying hello")["said"])
        self.assertIn("sending it", commands.email(self.app, "Send an email to Antonio saying hello")["said"])
        self.assertIn("attach", commands.email(self.app, "Send an email to Antonio with the invoice attached saying hello")["said"])
        self.assertEqual([a["text"][:4] for a in self.asked], ["Draf", "Send", "Send"], "his exact line goes along each time")

    def test_a_missing_part_is_asked_for_and_his_words_stay(self):
        out = commands.email(self.app, "Send an email to Antonio")
        self.assertTrue(out["keep"] and "Draft an email to" in out["said"])
        self.assertEqual(self.asked, [])

    def test_send_it_is_about_the_last_draft_and_only_once(self):
        self.assertIn("haven't drafted", commands.email(self.app, "send it")["said"].replace("’", "'"))
        self.jobs[:] = [{"id": "job-1", "kind": "email_write", "status": "completed", "params": {}, "result": {"draft_file": "x"}}]
        commands.email(self.app, "send it")
        self.assertEqual(self.asked, [{"text": "send it", "from_job": "job-1"}])
        self.jobs.insert(0, {"id": "job-2", "kind": "email_write", "status": "completed", "params": {}, "result": {"draft_file": "x", "sent": True}})
        self.assertIn("already gone", commands.email(self.app, "send it")["said"])
        self.assertEqual(len(self.asked), 1)


class Config(dict):
    def set(self, key, value):
        self[key] = value


def context(connector=None, store=None, stop=lambda: None, **cfg):
    data = Config(welcome_settings={"name": "Craige"}, **cfg)
    return SimpleNamespace(w=SimpleNamespace(cfg=data, m365=connector, store=SimpleNamespace(get=(store if store is not None else {}).get)), _checkpoint=stop, drafts_dir=str(Path(HOME) / "drafts"), simulated=False,
                           sender={"name": "Winston demo sender", "address": "demo.sender@example.invalid"}, step=lambda t: None, log=lambda t: None,
                           now_iso=lambda: dt.datetime.now().isoformat())


class Connected:
    """An Outlook that is signed in. Counts what is sent, and never sends the same thing twice, like the real one."""

    def __init__(self):
        self.sent = []

    def confirmed_send(self, *, job_id, eml_path, approved_preview, **_):
        again = job_id in self.sent
        self.sent += [] if again else [job_id]
        return {"state": "accepted_by_microsoft", "reused": again}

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
        self.assertEqual(out["body"].replace("\r\n", "\n"), "Dear Antonio,\n\nThe plumber comes on Friday.\n")
        from winston.jobs import writemail
        for said in ("the plumber comes on Friday. Kind regards, Craige", "The plumber comes on Friday.\n\nKind Regards\nCraige", "The plumber comes on Friday.\nRegards,"):
            self.assertEqual(writemail.compose(said, "Antonio", "Craige").count("egards"), 0, said)
        self.assertEqual(writemail.compose("Many thanks for the quote.\n\nThanks", "Antonio", "Craige"), "Dear Antonio,\n\nMany thanks for the quote.\n\nThanks\n",
                         "his own thanks is his message, not a signature")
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

    def said(self, *words, channel="whatsapp", ago=0):
        return {"_consent": {"channel": channel, "words": list(words), "at": time.time() - ago}}

    def test_his_send_sends_it_and_nothing_else_does(self):
        mail = Connected()
        ctx = context(mail)
        sent = self.write("job-i", ctx, **self.said("Send an email to Antonio at antonio@example.invalid saying the plumber comes on Friday"))
        self.assertEqual((sent["sent"], mail.sent), (True, ["job-i"]))
        self.assertIn("Sent: “The plumber comes on Friday” to Antonio", sent["headline"])
        for name, extra in {
            "nobody said anything": {},
            "he said draft": self.said("Draft an email to Antonio at antonio@example.invalid"),
            "he said neither": self.said("Email Antonio at antonio@example.invalid that the plumber comes"),
            "he wants to see it": self.said("Send an email to Antonio at antonio@example.invalid, but let me see it first"),
            "somebody else was added": self.said("Send an email to Bev saying the plumber comes on Friday"),
            "it was said yesterday": self.said("Send an email to Antonio at antonio@example.invalid", ago=86400),
            "it came another way": self.said("Send an email to Antonio at antonio@example.invalid", channel="email"),
            "a voice nobody checked": self.said("Send an email to Antonio at antonio@example.invalid", channel="voice"),
            "only a claim": {"_consent": True}, "the old way": {"then": "send"},
        }.items():
            with self.subTest(name):
                out = self.write("job-" + name.replace(" ", "-"), ctx, **extra)
                self.assertEqual((out.get("sent"), mail.sent), (False, ["job-i"]))
                self.assertIn("not sent", out["headline"])

    def test_send_it_sends_that_draft_once(self):
        mail, store = Connected(), {}
        ctx = context(mail, store)
        store["job-l"] = {"id": "job-l", "status": "completed", "result": self.write("job-l", ctx)}
        with self.assertRaises(writemail.JobError):
            writemail.run("job-m", {"from_job": "job-l", **self.said("don't send it")}, ctx)
        out = writemail.run("job-n", {"from_job": "job-l", **self.said("Yes, send it")}, ctx)
        self.assertEqual((out["sent"], out["job_id"], mail.sent), (True, "job-n", ["job-l"]))
        with self.assertRaises(writemail.JobError) as twice:
            writemail.run("job-o", {"from_job": "job-l", **self.said("send it")}, ctx)
        self.assertIn("already gone", str(twice.exception))
        self.assertEqual(mail.sent, ["job-l"])

    def test_he_can_stop_it_and_the_draft_stays(self):
        class Stop(writemail.JobError):
            status = "cancelled"

        def stop():
            raise Stop("Stopped at your request.")
        mail = Connected()
        out = self.write("job-p", context(mail, stop=stop), **self.said("Send an email to Antonio at antonio@example.invalid"))
        self.assertEqual((out["sent"], mail.sent), (False, []))
        self.assertIn("still a draft", out["headline"])

    def test_why_it_cannot_go_is_said(self):
        words = self.said("Send an email to Antonio at antonio@example.invalid")
        for name, ctx, why in (("q", context(), "isn’t connected"), ("r", context(Connected(), preferences={"help_send": "off"}), "switched off")):
            out = self.write("job-" + name, ctx, **words)
            self.assertEqual((out["sent"], why in out["headline"]), (False, True), out["headline"])


class Private(unittest.TestCase):
    def test_addresses_and_numbers_stay_on_the_pi_and_come_back_right(self):
        said = "Send an email to a@example.com, copy b@example.com, my number is 082 555 0101 not 011 555 0199. Again a@example.com"
        hidden = whatsapp_dialogue.minimize(said)
        self.assertEqual(hidden, "Send an email to [email], copy [email 2], my number is [number] not [number 2]. Again [email]")
        self.assertEqual(whatsapp_dialogue.restore(hidden, said), said)
        self.assertIsNone(whatsapp_dialogue.restore("Call [number 3]", said))


if __name__ == "__main__":
    unittest.main()
