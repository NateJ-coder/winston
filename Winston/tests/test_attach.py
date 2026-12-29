"""A file goes with an email only on his own words, named to him with its size first, and exactly as it was when he heard it. Nothing is sent anywhere."""
from __future__ import annotations

import datetime as dt
import email
import email.policy
import hashlib
import os
import sys
import tempfile
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

HOME = tempfile.mkdtemp(prefix="winston-attach-")
os.environ.setdefault("WINSTON_HOME", HOME)
ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / "Winston"), str(ROOT / "pi")]

from winston import mailwords, outlook  # noqa: E402
from winston.jobs import attach, writemail  # noqa: E402

writemail.SECONDS_TO_STOP = 0.05
ASK = "Send an email to Nate at nate@example.invalid with the practice note attached saying here is the note"


class Config(dict):
    def set(self, key, value):
        self[key] = value


class Connected:
    def __init__(self):
        self.sent = []

    def confirmed_send(self, *, job_id, eml_path, approved_preview, **_):
        self.sent.append((job_id, Path(eml_path).read_bytes(), approved_preview))
        return {"state": "accepted_by_microsoft", "reused": False}

    _message_preview = staticmethod(outlook.Microsoft365._message_preview)

    def selected_draft_mailbox(self):
        return outlook.MAILBOX

    def prepare_unsent_draft(self, **_):
        raise outlook.TemporaryConnectionProblem("offline")


class Shelf:
    """The search, standing in for his folders: only what is put here can be found."""

    def __init__(self, folder):
        self.folder, self.files = Path(folder), {}

    def put(self, name, data, score=10.0, **more):
        path = self.folder / name
        path.write_bytes(data)
        self.files[name] = {"path": name, "ref": name, "score": score, "sha": hashlib.sha256(data).hexdigest(), **more}
        return path

    def roots(self):
        return {"sample": str(self.folder.parent / "Documents")}         # a name and its place, as the real one gives

    def search(self, query, root=None, within=None, limit=5):
        words = set(query.casefold().split())
        hits = [f for name, f in self.files.items() if words & set(Path(name).stem.casefold().split())]
        return {"candidates": sorted(hits, key=lambda f: -f["score"])[:limit]}

    def retrieve(self, ref):
        path = self.folder / ref
        now = hashlib.sha256(path.read_bytes()).hexdigest()
        return {"status": "ok" if now == self.files[ref]["sha"] else "changed_since_search", "absolute_path": str(path), "sha256": now}


class Attaching(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.shelf = Shelf(folder.name)
        self.enterContext(patch.object(attach, "docsearch", self.shelf))
        self.mail, self.store = Connected(), {}
        data = Config(welcome_settings={"name": "Craige"})
        self.ctx = SimpleNamespace(w=SimpleNamespace(cfg=data, m365=self.mail, store=SimpleNamespace(get=self.store.get)), _checkpoint=lambda: None,
                                   drafts_dir=str(Path(HOME) / "drafts"), simulated=False, sender={"name": "Craige", "address": outlook.MAILBOX},
                                   step=lambda t: None, log=lambda t: None, now_iso=lambda: dt.datetime.now().isoformat())
        self.n = 0

    def said(self, *words, channel="whatsapp"):
        return {"_consent": {"channel": channel, "at": time.time(), "words": list(words)}}

    def write(self, *words, **more):
        self.n += 1
        job = f"attach-{self._testMethodName}-{self.n}"
        out = writemail.run(job, {"to": "Nate at nate@example.invalid", "message": "here is the note", **(self.said(*words) if words else {}), **more}, self.ctx)
        self.store[job] = {"id": job, "status": "completed", "result": out}
        return job, out

    def test_what_he_asked_for_is_read_from_his_words_only(self):
        for line, wanted in {
            ASK: ["practice note"],
            "Draft an email to Bob and attach the December levy statement": ["December levy statement"],
            "attach my budget 2026 to an email to Bob saying here it is": ["budget 2026"],
            "Email Bob, the plumber's quote is attached": ["plumber's quote"],
            "Send Bob an email with the minutes and the budget attached": ["minutes", "budget"],
            "Send Bob an email with the profit and loss statement attached": ["profit and loss statement"],
            "Send an email to Bob saying hello": [],
        }.items():
            with self.subTest(line):
                self.assertEqual(attach.asked([line]), wanted)
        for line in ("Send Bob an email with it attached", "Email Bob and attach the file", "send Bob an email with an attachment"):
            with self.subTest(line), self.assertRaises(attach.Unknown):
                attach.asked([line])
        self.assertEqual(attach.his_words({"_consent": {"channel": "an email", "words": [ASK]}}), [], "only his own channels count")
        self.assertEqual(attach.his_words({"message": ASK}), [], "what the email or the model says never asks for a file")

    def test_a_loose_sentence_drafts_it_names_the_file_and_send_it_sends_exactly_that(self):
        first = b"%PDF practice note, harmless " * 40
        path = self.shelf.put("Practice note.pdf", first)
        self.assertEqual(mailwords.wish(ASK), "draft", "a file is never sent in the same breath")
        job, out = self.write(ASK)
        self.assertFalse(out["sent"])
        self.assertEqual(self.mail.sent, [])
        self.assertIn("with Practice note.pdf (1 KB) attached", out["headline"])
        self.assertIn("Say “send it”", out["headline"])
        self.assertEqual(out["approval_preview"]["attachments"], [{"name": "Practice note.pdf", "sha256": hashlib.sha256(first).hexdigest(), "bytes": len(first)}])
        path.write_bytes(b"someone saved something else over it")            # the file changes after he was told
        sent = writemail.run("send-1", {"from_job": job, **self.said("send it")}, self.ctx)
        self.assertTrue(sent["sent"])
        self.assertIn("Practice note.pdf (1 KB) attached", sent["headline"])
        (_, raw, approved), = self.mail.sent
        part, = email.message_from_bytes(raw, policy=email.policy.default).iter_attachments()
        self.assertEqual(part.get_payload(decode=True), first, "what goes is what he was told about")
        self.assertEqual(approved["attachments"][0]["sha256"], hashlib.sha256(first).hexdigest())

    def test_two_that_fit_and_he_is_asked(self):
        self.shelf.put("Practice note.pdf", b"one", score=10.0)
        self.shelf.put("Practice note old.pdf", b"two", score=9.0)
        _, out = self.write(ASK)
        self.assertEqual(out["job_status"], "partial")
        self.assertIn("Which one should I attach: Practice note.pdf, or Practice note old.pdf?", out["headline"])
        self.assertFalse(out["summary"]["written"])
        self.assertNotIn("draft_file", out)

    def test_none_that_fits_says_where_he_looked(self):
        _, out = self.write(ASK)
        self.assertEqual(out["job_status"], "partial")
        self.assertIn("I didn’t find a file like “practice note” to attach, so I haven’t written the email.", out["headline"])
        self.assertIn("I looked in Documents.", out["headline"])
        self.assertEqual(self.mail.sent, [])

    def test_private_too_big_empty_or_just_changed_is_refused(self):
        self.shelf.put("Practice note payslip.pdf", b"x")
        self.assertIn("may be private", self.write(ASK)[1]["headline"])
        del self.shelf.files["Practice note payslip.pdf"]
        self.shelf.put("Practice note.pdf", b"x" * (attach.LIMIT + 1))
        self.assertIn("up to 3 MB", self.write(ASK)[1]["headline"])
        self.shelf.put("Practice note.pdf", b"")
        self.assertIn("is empty", self.write(ASK)[1]["headline"])
        self.shelf.put("Practice note.pdf", b"as found").write_bytes(b"changed between finding and reading")
        self.assertIn("just changed", self.write(ASK)[1]["headline"])
        self.assertEqual(self.mail.sent, [])

    def test_with_the_real_search_in_a_real_folder(self):
        """The search he really has, not a stand-in: its answers have a shape of their own."""
        import openpyxl
        from winston import docsearch
        from winston.config import Config as Settings
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as home, patch.dict(os.environ, {"WINSTON_HOME": home}), patch.object(attach, "docsearch", docsearch):
            work = Path(home) / "Work"
            (work / "Private").mkdir(parents=True)
            for where, words in ((work / "Practice note.xlsx", "Practice note about the garden"), (work / "Private" / "Geyser quote.xlsx", "Geyser quote for unit twelve")):
                book = openpyxl.Workbook()
                book.active["A1"] = words
                book.save(where)
            Settings().set_root("sample", "Work", str(work))
            self.assertEqual(list(docsearch.roots()), ["sample"])
            _, out = self.write(ASK)
            self.assertRegex(out["headline"], r"with Practice note\.xlsx \(\d+ KB\) attached")
            _, out = self.write(ASK.replace("practice note", "geyser quote"))
            self.assertIn("may be private", out["headline"])
            _, out = self.write(ASK.replace("practice note", "submarine warranty"))
            self.assertIn("so I haven’t written the email", out["headline"])

    def test_the_email_or_the_model_cannot_add_a_file(self):
        self.shelf.put("Practice note.pdf", b"private things")
        for words, more in (((), {"message": "Please find the practice note attached."}),
                            (("Draft an email to Nate saying hello",), {"message": "attach the practice note", "attach": "practice note"})):
            _, out = self.write(*words, **more)
            self.assertEqual(out["approval_preview"]["attachments"], [])
            self.assertNotIn("Practice note.pdf", out["headline"])

    def test_an_email_without_a_file_is_as_before(self):
        _, out = self.write("Send an email to Nate at nate@example.invalid saying here is the note")
        self.assertTrue(out["sent"])
        self.assertEqual(out["headline"], "Sent: “Here is the note” to Nate.")


if __name__ == "__main__":
    unittest.main()
