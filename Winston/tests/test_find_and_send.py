"""Find a file, then "send that file to Nate": from his spoken words to the draft and the send, through the Pi's gateway and gate and this
PC's own search and email jobs, over real files. Only Claude's choice of tool, Outlook and the network line are made up."""
import email
import email.policy
import json
import os
import sys
import tempfile
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / "pi"), str(ROOT / "Winston"), str(ROOT / "Winston" / "tests")]
import test_real_files as real  # noqa: E402
import winston_whatsapp as ww  # noqa: E402
from winston import docsearch, fileindex, finder, mailwords  # noqa: E402
from winston.jobs import attach, files, writemail  # noqa: E402
from winston.worker import _summary  # noqa: E402
from winston_job_gate import Gate  # noqa: E402
from winston_jobs import add_device  # noqa: E402

HANDLERS = {"filepath_search": files.run_search, "email_write": writemail.run}


class FindAndSend(real.RealFiles):
    def setUp(self):
        super().setUp()
        for name, words in (("Azores levy statement 2023.pdf", "Azores 2023"), ("Azores levy statement 2024.pdf", "Azores 2024")):
            (self.work / name).write_bytes(real.pdf([[(72, 700, words)]]))
        (self.work / "Lifts").mkdir()
        (self.work / "Lifts" / "Lift contract.pdf").write_bytes(real.pdf([[(72, 700, "The lift")]]))
        (self.work / "AppData").mkdir()
        (self.work / "AppData" / "Practice note.txt").write_text("a program's own", encoding="utf-8")
        fileindex.register_roots({"sample": str(self.work)})
        fileindex.refresh("test")
        # As on his PC: Winston may look at the whole disk, so opening every document on it is not an option.
        self.enterContext(patch.object(finder, "whole_disk", return_value=True))
        self.enterContext(patch.object(docsearch, "search", side_effect=AssertionError("the whole disk was read")))
        self.enterContext(patch.object(files.winsearch, "fulltext_hits", return_value=[]))
        root = Path(self.work).parent
        self.jobs = root / "jobs"
        add_device(self.jobs, "fixture", ["sample"])
        contacts = root / "contacts.json"
        contacts.write_text(json.dumps({"contacts": [{"name": r, "role": r, "e164": p, "events": ["job_completed"]} for r, p in (("operator", "+12025550101"), ("maintainer", "+12025550102"))]}))
        self.enterContext(patch.dict(os.environ, {"WINSTON_WHATSAPP_SEARCH_ROOT": "sample", "WINSTON_WHATSAPP_SEARCH_TOOL": "filepath_search"}))
        self.g = ww.WhatsappGateway(state_dir=self.jobs, private_dir=root / "private", contact_file=contacts, public_base_url="https://example.test",
                                    auth_token="x", sender="+12025550103", transport=Mock(), device="fixture")
        self.gate = Gate(self.jobs, "fixture")
        self.gate.handle({"op": "poll", "wait": 0})
        self.g.dialogue = Mock(manner="", mishears=[])
        self.after = ww.desk_request(self.g, {"op": "news", "after": -1})["last"]

    def heard(self):
        found = ww.desk_request(self.g, {"op": "news", "after": self.after})
        self.after = found["last"]
        return " ".join(found["items"])

    def say(self, words, tool, him=True, **args):
        """What he says, the tool Claude picks, and everything he hears until it is done."""
        self.g.dialogue.plan.return_value = (tool, args)
        ww.desk_request(self.g, {"op": "say", "text": words, "him": him})
        self.g.process_one()
        heard = self.heard()
        job = self.gate.handle({"op": "poll", "wait": 0})["job"]
        if job:
            out = HANDLERS[job["kind"]](job["id"], job["params"], self.ctx)
            self.done[job["id"]] = {"id": job["id"], "kind": job["kind"], "status": out.get("job_status", "completed"), "result": out}
            self.assertTrue(self.gate.handle({"op": "result", "id": job["id"], "status": out.get("job_status", "completed"), "message": out.get("headline", ""),
                                              "result": json.loads(json.dumps(_summary(out), default=str))})["ok"])
            self.g.complete_jobs()
            heard += " " + self.heard()
        return heard

    def find(self, words, query):
        return self.say(words, "search_files", query=query)

    def mail_it(self, words, him=True):
        return self.say(words, "write_email", him, to="Nate", subject="File", message="Here is the file.")

    def test_find_it_send_that_file_and_send_it(self):
        self.assertIn("I found Practice note.pdf.", self.find("Find the practice note", "practice note"))
        said = self.mail_it("Send that file to Nate")
        self.assertRegex(said, r"Drafted, not sent: .* to Nate, with Practice note\.pdf \(\d+ (?:bytes|KB)\) attached")
        self.assertEqual(self.mail.sent, [], "he hears which file and who it is for first")
        self.assertIn("Sent:", self.say("Send it", "send_last_draft"))
        part, = email.message_from_bytes(self.mail.sent[0], policy=email.policy.default).iter_attachments()
        self.assertEqual(part.get_payload(decode=True), (self.work / "Practice note.pdf").read_bytes())

    def test_every_way_of_saying_that_one(self):
        for words in ("Email it to Nate", "Send this to Nate please", "Can you send that document to Nate?", "Forward that one to Nate", "Email Nate that file", "Attach it to an email to Nate"):
            with self.subTest(words):
                self.assertIn("I found Lift contract.pdf, in Lifts.", self.find("Find the lift contract", "lift contract"))
                self.assertIn("with Lift contract.pdf", self.mail_it(words))
        self.assertEqual(self.mail.sent, [])

    def test_two_alike_are_named_and_the_second_goes(self):
        said = self.find("Find the Azores levy statement", "azores levy statement")
        self.assertRegex(said, r"first, Azores levy statement 20\d\d\.pdf; second, Azores levy statement 20\d\d\.pdf\. Which one do you mean\?")
        second = said.split("second, ")[1].split(". Which")[0]
        self.assertIn("Which one should I attach", self.mail_it("Send that file to Nate"))
        self.assertIn("with " + second, self.mail_it("Send the second one to Nate"))

    def test_named_outright(self):
        self.assertIn("with Azores levy statement 2024.pdf", self.mail_it("Email Nate the Azores levy statement 2024"))

    def test_nothing_found_says_so_and_that_file_is_not_an_older_guess(self):
        self.assertIn("didn't find a file like", self.find("Find the submarine warranty", "submarine warranty").replace("\u2019", "'"))
        self.assertNotIn("Drafted, not sent: \u201cFile\u201d to Nate, with", self.mail_it("Send that file to Nate"))

    def test_not_in_a_strangers_voice(self):
        self.find("Find the practice note", "practice note")
        self.assertIn("not certain that was your voice", self.mail_it("Send that file to Nate", him=False).replace("\u2019", "'"))

    def test_a_message_about_a_file_is_not_a_request_for_one(self):
        for words in ("Email Nate that this one is late", "Send an email to Nate saying send that file to Bob", "Tell Nate the file is wrong", "Email Nate the lift is fixed"):
            self.assertFalse(mailwords.that_file(words), words)

    def test_a_file_saved_a_minute_ago_is_found_and_goes_while_the_list_is_being_written(self):
        """29 December: Candy test.txt was in his Documents and Winston would have needed three hours to see it."""
        import sqlite3
        (self.work / "Candy test.txt").write_text("made just now", encoding="utf-8")
        self.assertEqual(fileindex.named("candy test"), [], "it is not on the list yet")
        busy = sqlite3.connect(str(fileindex.catalog_path()), isolation_level=None)
        self.addCleanup(busy.close)
        busy.execute("BEGIN IMMEDIATE")
        self.assertIn("I found Candy test.txt", self.find("Find the candy test file", "candy test"))
        self.assertIn("with Candy test.txt", self.mail_it("Send that file to Nate"))
        self.assertIn("with Candy test.txt", self.mail_it("Email Nate the candy test"))
        busy.execute("ROLLBACK")
        self.say("Send it", "send_last_draft")
        part, = email.message_from_bytes(self.mail.sent[0], policy=email.policy.default).iter_attachments()
        self.assertEqual((part.get_filename(), part.get_payload(decode=True)), ("Candy test.txt", b"made just now"))

    def test_on_a_whole_disk_only_his_own_folders_are_looked_through_and_listed_first(self):
        disk = Path(self.work) / "disk"
        for place in ("Windows", "home/Documents/Azores", "home/AppData", "home/OneDrive - Fuzio"):
            (disk / place).mkdir(parents=True)
            (disk / place / "Gate_MotorQuote 2026.txt").write_text(place, encoding="utf-8")
        with patch.object(finder, "own_folders", return_value=finder.own_folders(disk / "home")):
            self.assertEqual(len(finder.own_folders()), 2)
            order = [rel for _, rel in fileindex._his_first(disk, fileindex.DEFAULT_EXCLUDED, True, None)]
        self.assertTrue(order[0].startswith("home/Documents/"), order)
        self.assertTrue(order[1].startswith("home/OneDrive"), order)
        with patch.object(fileindex, "roots", return_value={"d": str(disk)}), patch.object(finder.winsearch, "name_hits", return_value=None):
            found = finder.live("gate motor quote")
        self.assertEqual({c["path"].split("/")[0] for c in found}, {"Windows", "home"})
        self.assertFalse([c for c in found if "AppData" in c["path"]])

    def test_windows_own_list_is_asked_first_and_can_be_wrong_or_missing(self):
        real_one, gone = self.work / "Practice note.pdf", self.work / "Practice note old.pdf"
        for hits in ([str(real_one), str(gone)], [], None):
            with self.subTest(hits), patch.object(finder.winsearch, "name_hits", return_value=hits):
                found = [c["path"] for c in finder.live("practice note")]
                self.assertIn("Practice note.pdf", found)
                self.assertFalse([p for p in found if "old" in p or "AppData" in p], found)

    def test_the_natural_way_to_ask_never_drops_the_file(self):
        (self.work / "Candy test.txt").write_text("made just now", encoding="utf-8")
        for words in ("Send the Candy test file to Nate", "Please send the candy test to Nate.", "Email the candy test to Nate", "Send Nate the candy test file",
                      "Send candy test file to Nate", "Can you email my candy test document to Nate please"):
            with self.subTest(words):
                self.assertIn("with Candy test.txt", self.mail_it(words))
        self.assertEqual(self.mail.sent, [], "he hears which file it is before anything goes")
        for words in ("Send thanks to Nate", "Send an email to Nate", "Send the email to Nate", "Send the draft to Nate", "Send that file to Nate", "Send it to Nate",
                      "Send the second one to Nate", "Email Nate the lift is fixed", "Send my regards", "Send an email to Nate saying send the lease to Bob"):
            self.assertIsNone(mailwords.file_only(words), words)

    def test_nate_is_nathan(self):
        os.remove(writemail._book_file())
        writemail.remember("Nathan", "nathan@example.invalid")
        self.assertEqual(writemail.people("Nate"), [("Nathan", "nathan@example.invalid")])
        with self.assertRaises(writemail.Unknown):
            writemail.people("Nadia")


for name in [n for n in dir(real.RealFiles) if n.startswith("test_")]:
    setattr(FindAndSend, name, None)
del name

if __name__ == "__main__":
    unittest.main()
