"""Attaching, printing and signing from his words to the end, with the real search over real files in a temporary folder.
Only Outlook, the printer and Windows Hello are made up."""
import base64
import datetime as dt
import email
import email.policy
import os
import sys
import tempfile
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

HOME = tempfile.mkdtemp(prefix="winston-real-files-")
os.environ["WINSTON_HOME"] = HOME
os.environ["WINSTON_IGNORE_CALLS"] = "1"
sys.path[:0] = [str(Path(__file__).resolve().parents[1]), str(Path(__file__).resolve().parent)]
import openpyxl  # noqa: E402
from PIL import Image  # noqa: E402
from pdfmake import pdf, signature_png  # noqa: E402
import unseen  # noqa: E402,F401 - nothing here is drawn on the real screen
from winston import commands, outlook, signature  # noqa: E402
from winston.config import Config  # noqa: E402
from winston.jobs import printing, signing, writemail  # noqa: E402
from winston.server import App  # noqa: E402
from winston.worker import Worker  # noqa: E402

writemail.SECONDS_TO_STOP = 0.05
HP = {"name": "HP LaserJet", "usual": True, "virtual": False, "ready": True, "says": "ready"}


class Mail:
    def __init__(self):
        self.sent = []

    _message_preview = staticmethod(outlook.Microsoft365._message_preview)

    def selected_draft_mailbox(self):
        return outlook.MAILBOX

    def prepare_unsent_draft(self, **_):
        raise outlook.TemporaryConnectionProblem("made up")

    def confirmed_send(self, *, eml_path, **_):
        self.sent.append(Path(eml_path).read_bytes())
        return {"state": "accepted_by_microsoft", "reused": False}


class RealFiles(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(folder.cleanup)
        self.enterContext(patch.dict(os.environ, {"WINSTON_HOME": folder.name + "/data"}))
        self.work = Path(folder.name) / "Work"
        self.work.mkdir()
        cfg = Config()
        cfg.set("welcome_complete", True)
        cfg.set_root("sample", "Work", str(self.work))
        self.app = App(cfg, Worker(cfg))
        self.app.signature = self.app.worker.signature = signature.Signature(folder=folder.name + "/sig", lock=lambda d: b"L" + d, unlock=lambda d: d[1:])
        self.app.signature.save("data:image/png;base64," + base64.b64encode(signature_png(400, 200)).decode())
        self.app.hello = SimpleNamespace(ready=lambda: True, confirm=lambda message, always=False: "")
        self.mail, self.done, self.opened, self.printed, self.n = Mail(), {}, [], [], 0
        store = SimpleNamespace(get=self.done.get, enqueue_desktop_request=lambda key, kind, payload: self.opened.append(payload))
        self.ctx = SimpleNamespace(w=SimpleNamespace(cfg=cfg, m365=self.mail, store=store, signature=self.app.signature), _checkpoint=lambda: None, drafts_dir=folder.name + "/drafts",
                                   simulated=False, sender={"name": "Craige", "address": outlook.MAILBOX}, step=lambda *a, **k: None, log=lambda *a: None,
                                   now_iso=lambda: dt.datetime.now().isoformat())
        writemail.remember("Nate", "nate@example.invalid")
        (self.work / "Practice note.pdf").write_bytes(pdf([[(72, 700, "A practice note about the garden."), (72, 200, "Signature:")]]))
        for name in ("Parking rules north.xlsx", "Parking rules south.xlsx"):
            book = openpyxl.Workbook()
            book.active["A1"] = "Parking rules for visitors"
            book.save(self.work / name)
        Image.new("RGB", (600, 800), "white").save(self.work / "Geyser invoice.pdf", "PDF")
        Image.new("RGB", (60, 80), "white").save(self.work / "Roof photo.jpg")
        (self.work / "Gate codes.txt").write_text("nothing here", encoding="utf-8")

    def run_mail(self, words, channel="whatsapp", **params):
        self.n += 1
        out = writemail.run(f"mail-{self.n}", {**params, "_consent": {"channel": channel, "at": time.time(), "words": [words]}}, self.ctx)
        self.done[f"mail-{self.n}"] = {"id": f"mail-{self.n}", "status": "completed", "result": out}
        return out

    def typed(self, words):
        """The line as he types it at his PC, through the same reading of his words."""
        asked = []
        app = SimpleNamespace(cfg={"mode": "pi"}, worker=SimpleNamespace(email_request=lambda **f: asked.append(f), store=SimpleNamespace(list=lambda *a, **k: [])))
        commands.email(app, words)
        self.assertEqual(len(asked), 1, words)
        return self.run_mail(asked[0].pop("text"), "desk", **asked[0])

    def test_email_nate_the_practice_note(self):
        for words in ("Email Nate the practice note", "Please email Nate the practice note.", "Send an email to Nate with the practice note attached saying here it is",
                      "Draft an email to Nate and attach the practice note", "Send Nate an email with the practice note attached"):
            with self.subTest(words):
                out = self.typed(words)
                self.assertRegex(out["headline"], r"^Drafted, not sent: .* to Nate, with Practice note\.pdf \(\d+ (?:bytes|KB)\) attached\.")
                self.assertEqual(out["recipient"], "nate@example.invalid")
        self.assertEqual(self.mail.sent, [])
        sent = self.run_mail("send it", from_job=f"mail-{self.n}")
        self.assertIn("Sent:", sent["headline"])
        part, = email.message_from_bytes(self.mail.sent[0], policy=email.policy.default).iter_attachments()
        self.assertEqual(part.get_payload(decode=True), (self.work / "Practice note.pdf").read_bytes())
        self.assertEqual(writemail.book(), {"Nate": "nate@example.invalid"}, "the file's name never became part of a person's")

    def test_words_that_are_a_message_are_not_a_file(self):
        for words, message in (("Email Nate the lift is fixed", ""), ("Email Nate that the practice note is ready", "practice note is ready")):
            with self.subTest(words):
                out = self.run_mail(words, to="Nate", message=message or "the lift is fixed")
                self.assertEqual(out["approval_preview"]["attachments"], [])

    def attach(self, what, channel="whatsapp"):
        out = self.run_mail(f"Email Nate the {what}", channel, to="Nate", message="here it is")
        self.assertNotIn("draft_file", out)
        self.assertEqual(self.mail.sent, [])
        return out["headline"]

    def test_attach_two_alike_none_a_scan_and_kinds_it_cannot(self):
        self.assertRegex(self.attach("parking rules"), r"Which one should I attach: Parking rules \w+\.xlsx, or Parking rules \w+\.xlsx\?")
        self.assertIn("I didn’t find a file like “submarine warranty”", self.attach("submarine warranty"))
        self.assertIn("I found Geyser invoice.pdf, but it’s a scan or a picture", self.attach("geyser invoice"))
        self.assertIn("I found Roof photo.jpg, but it’s a kind of file I can’t use", self.attach("roof photo"))
        self.assertIn("I found Gate codes.txt, but it’s a kind of file I can’t use", self.attach("gate codes"))

    def test_a_voice_that_is_not_known_as_his_is_told_why(self):
        self.assertIn("not certain that was your voice, so I haven’t attached", self.attach("practice note", "unknown voice"))

    def go_print(self, what):
        with patch.object(printing, "printers", return_value=[HP]), patch.object(printing, "send", lambda pages, printer, name, *a, **k: self.printed.append((name, pages.count))):
            return printing.run("print", {"query": what}, self.ctx)["headline"]

    def test_print(self):
        self.assertIn("Practice note.pdf is at the HP LaserJet, 1 page.", self.go_print("the practice note"))
        self.assertEqual(self.printed, [("Practice note.pdf", 1)])
        self.assertRegex(self.go_print("the parking rules"), r"Do you mean Parking rules \w+\.xlsx, or Parking rules")
        self.assertIn("couldn't find that file", self.go_print("the submarine warranty"))
        self.assertIn("Geyser invoice.pdf, but it’s a scan", self.go_print("the geyser invoice"))
        self.assertIn("Gate codes.txt, but it’s a kind of file", self.go_print("the gate codes"))
        self.assertEqual(len(self.printed), 1)

    def test_sign(self):
        said = signing.run("sign", {"document": "the practice note"}, self.ctx)["headline"]
        self.assertIn("I’ve found Practice note.pdf and opened it on your PC.", said)
        before = (self.work / "Practice note.pdf").read_bytes()
        done = self.app._signing("sign-confirm", {"mark": self.opened[-1]["mark"]})
        self.assertIn("Practice note (signed).pdf", done.get("message", str(done)))
        self.assertGreater((self.work / "Practice note (signed).pdf").stat().st_size, len(before))
        self.assertEqual((self.work / "Practice note.pdf").read_bytes(), before)
        for what, words in (("the submarine warranty", "couldn’t find that document"), ("the geyser invoice", "Geyser invoice.pdf, but it’s a scan"),
                            ("the parking rules", "Do you mean Parking rules"), ("the roof photo", "Roof photo.jpg, but it’s a kind of file")):
            with self.subTest(what):
                self.assertIn(words, signing.run("sign-" + what, {"document": what}, self.ctx)["headline"])


if __name__ == "__main__":
    unittest.main()
