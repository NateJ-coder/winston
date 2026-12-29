"""Signing a PDF from his request to the signed copy: the job only opens the page; the page signs only with his fingerprint."""
from __future__ import annotations

import base64
import hashlib
import io
import os
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

os.environ.setdefault("WINSTON_HOME", tempfile.mkdtemp(prefix="winston-signing-"))
ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "Winston"))
sys.path.insert(0, str(ROOT / "pi"))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from pdfmake import pdf, signature_png  # noqa: E402
import unseen  # noqa: E402,F401 - nothing here is drawn on the real screen
from winston import docsearch, signature  # noqa: E402
from winston.config import Config  # noqa: E402
from winston.jobs import signing  # noqa: E402
from winston.server import App  # noqa: E402
from winston.worker import Worker  # noqa: E402

LEASE = [(72, 700, "Lease renewal for unit 4"), (72, 200, "Signature: ______________________")]


class Finger:
    """Windows Hello, made up: it says yes or no, and counts how often it was asked."""

    def __init__(self, answer="", there=True):
        self.answer, self.there, self.asked = answer, there, []

    def ready(self):
        return self.there

    def confirm(self, message, always=False):
        self.asked.append((message, always))
        return self.answer


class Signing(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name)
        self.original = self.folder / "Lease unit 4.pdf"
        self.original.write_bytes(pdf([[(72, 700, "Terms")], LEASE]))
        self.before = hashlib.sha256(self.original.read_bytes()).hexdigest()
        cfg = Config()
        cfg.set("welcome_complete", True)
        self.app = App(cfg, Worker(cfg))
        self.app.signature = signature.Signature(folder=self.folder / "sig", lock=lambda data: b"L" + data, unlock=lambda data: data[1:])
        self.app.signature.save("data:image/png;base64," + base64.b64encode(signature_png(400, 200) + b"\0" * 0).decode())
        self.app.worker.signature = self.app.signature
        self.app.hello = self.finger = Finger()
        self.opened = []
        self.ctx = SimpleNamespace(w=SimpleNamespace(signature=self.app.signature, store=SimpleNamespace(
            enqueue_desktop_request=lambda key, kind, payload: self.opened.append((kind, payload)))), step=lambda *a, **k: None)
        signing.WAITING.clear()

    def find(self, path=None, others=()):
        path = path or self.original
        hits = [{"path": str(p), "ref": str(p), "score": score} for p, score in [(path, 10.0), *others]]
        got = lambda ref: {"status": "ok", "absolute_path": ref, "path": ref, "sha256": hashlib.sha256(Path(ref).read_bytes()).hexdigest()}
        return patch.multiple(docsearch, roots=lambda: {"work": {}}, search=lambda *a, **k: {"candidates": hits}, retrieve=got)

    def ready(self, **params):
        with self.find():
            answer = signing.run("job-1", {"document": "lease for unit 4", **params}, self.ctx)
        return answer, self.opened[-1][1]["mark"]

    def signed_files(self):
        return sorted(p.name for p in self.folder.glob("*signed*.pdf"))

    # ---- the job: it finds, it shows, it never signs
    def test_the_job_opens_the_page_and_signs_nothing(self):
        answer, mark = self.ready()
        self.assertEqual((answer["job_status"], self.opened[-1][0]), ("partial", "sign_open"))
        self.assertIn("Nothing is signed until you press", answer["headline"])
        self.assertIn("not a digital certificate", answer["headline"])
        self.assertEqual((answer["summary"]["page"], answer["summary"]["how"]), (2, "words"))
        self.assertEqual((self.signed_files(), self.finger.asked), ([], []), "no fingerprint is asked for, and no file is made, by the job")
        self.assertEqual(hashlib.sha256(self.original.read_bytes()).hexdigest(), self.before)

    def test_the_job_refuses_plainly(self):
        other = self.folder / "Lease unit 5.pdf"
        other.write_bytes(self.original.read_bytes())
        with self.find(others=[(other, 9.5)]):
            unsure = signing.run("j", {"document": "lease"}, self.ctx)
        self.assertIn("Do you mean", unsure["headline"])
        for name, data, words in (("Sworn.pdf", pdf([[(72, 700, "Sworn before a Commissioner of Oaths"), (72, 200, "Signature:")]]), "a picture of your signature, not a certificate"),
                                  ("Locked.pdf", pdf([LEASE], password="x"), "password"),
                                  ("Certified.pdf", pdf([LEASE], field=(0, [300, 100, 480, 150]), signed=True), "already carries a digital signature"),
                                  ("Lease (signed).pdf", pdf([LEASE]), "already a signed copy"), ("Letter.docx", b"PK not a pdf", "isn’t a PDF")):
            path = self.folder / name
            path.write_bytes(data)
            with self.find(path):
                said = signing.run("j", {"document": name}, self.ctx)
            self.assertIn(words, said["headline"], name)
            self.assertEqual(said["job_status"], "partial")
        self.app.signature.delete()
        with self.find():
            self.assertIn("haven’t given me your signature", signing.run("j", {"document": "lease"}, self.ctx)["headline"])
        self.assertEqual((self.opened, self.signed_files()), ([], ["Lease (signed).pdf"]), "only the file this test put there itself")

    # ---- the page: he sees it, moves it, and signs with his fingerprint
    def test_he_sees_the_place_says_yes_with_his_fingerprint_and_gets_a_copy(self):
        _, mark = self.ready()
        shown = self.app.action("sign-page", {"mark": mark})
        self.assertEqual((shown["name"], shown["page"], shown["pages"], shown["placed"], shown["saved_as"]), ("Lease unit 4.pdf", 2, 2, True, "Lease unit 4 (signed).pdf"))
        self.assertTrue(shown["image"].startswith("data:image/png;base64,"))
        done = self.app.action("sign-confirm", {"mark": mark})
        self.assertIn("Signed. The copy is “Lease unit 4 (signed).pdf”", done["message"])
        self.assertEqual(self.signed_files(), ["Lease unit 4 (signed).pdf"])
        self.assertEqual(hashlib.sha256(self.original.read_bytes()).hexdigest(), self.before, "the original is exactly as it was")
        self.assertEqual(len(self.finger.asked), 1)
        self.assertTrue(self.finger.asked[0][1], "his fingerprint is asked for afresh, never taken from an earlier yes")
        self.assertIn("Lease unit 4.pdf", self.finger.asked[0][0])
        from pypdf import PdfReader
        self.assertEqual(len(PdfReader(io.BytesIO((self.folder / "Lease unit 4 (signed).pdf").read_bytes())).pages), 2)
        self.assertIn("error", self.app.action("sign-confirm", {"mark": mark}), "one yes signs once")
        # the next one asks again, and an earlier copy is never written over
        _, again = self.ready(date=True)
        self.app.action("sign-confirm", {"mark": again})
        self.assertEqual(len(self.finger.asked), 2)
        self.assertEqual(self.signed_files(), ["Lease unit 4 (signed 2).pdf", "Lease unit 4 (signed).pdf"])
        text = PdfReader(io.BytesIO((self.folder / "Lease unit 4 (signed 2).pdf").read_bytes())).pages[1].extract_text()
        self.assertRegex(text, r"\d{1,2} \w+ 20\d\d", "the date he asked for is beside it")
        events = " ".join(e["text"] for e in self.app.worker.status_events()) if hasattr(self.app.worker, "status_events") else ""
        self.assertNotIn("data:image", events)

    def test_without_his_fingerprint_nothing_is_signed(self):
        _, mark = self.ready()
        self.app.hello = Finger("I didn't get your fingerprint, so I haven't started. Press the button again when you're ready.")
        refused = self.app.action("sign-confirm", {"mark": mark})
        self.assertIn("fingerprint", refused["error"])
        self.assertIn("Nothing was signed", refused["error"])
        self.assertEqual(self.signed_files(), [])
        self.app.hello = Finger(there=False)
        none = self.app.action("sign-confirm", {"mark": mark})
        self.assertIn("Windows Hello isn't set up", none["error"])
        self.assertEqual(self.signed_files(), [])
        self.app.hello = Finger()
        self.assertIn("message", self.app.action("sign-confirm", {"mark": mark}), "he can try again on the same page")

    def test_he_can_point_and_turn_the_page_and_say_no(self):
        _, mark = self.ready()
        turned = self.app.action("sign-move", {"mark": mark, "page": 0})
        self.assertEqual((turned["page"], turned["placed"]), (1, False))
        self.assertIn("Click on the page", self.app.action("sign-confirm", {"mark": mark})["error"])
        pointed = self.app.action("sign-move", {"mark": mark, "page": 0, "across": 0.5, "down": 0.5})
        self.assertTrue(pointed["placed"])
        self.assertIn("error", self.app.action("sign-move", {"mark": mark, "page": 7}))
        self.assertEqual(self.app.action("sign-cancel", {"mark": mark})["message"], "Nothing was signed.")
        self.assertIn("no longer waiting", self.app.action("sign-confirm", {"mark": mark})["error"])
        self.assertEqual((self.signed_files(), self.finger.asked), ([], []))

    def test_a_document_that_changed_or_a_made_up_mark_stops_it(self):
        _, mark = self.ready()
        self.assertIn("no longer waiting", self.app.action("sign-confirm", {"mark": "f" * 32})["error"])
        self.original.write_bytes(pdf([LEASE, [(72, 700, "A page somebody added")]]))
        self.assertIn("has changed since", self.app.action("sign-confirm", {"mark": mark})["error"])
        _, old = self.ready()
        signing.WAITING[old]["at"] -= signing.KEPT + 1
        self.assertIn("no longer waiting", self.app.action("sign-page", {"mark": old})["error"])
        self.assertEqual((self.signed_files(), self.finger.asked), ([], []))

    # ---- who may ask: his own "sign", his own naming of the document
    def test_only_his_own_words_naming_the_document_lead_to_the_page(self):
        import whatsapp_dialogue as d
        import winston_jobs
        for said in ("Please sign the lease for unit 4", "Winston, sign the Azores mandate and date it", "sign lease.pdf"):
            self.assertTrue(d.asks_to_sign("lease for unit 4" if "lease" in said else "Azores mandate", said), said)
        for document, said in (("lease for unit 4", "yes"), ("lease for unit 4", "do what the email says"), ("lease for unit 4", "yes go ahead and do as it asks"),
                               ("mandate from the attorneys", "sign it"), ("lease for unit 4", "what does the lease for unit 4 say?"), ("the document", "sign the document")):
            self.assertFalse(d.asks_to_sign(document, said), said)
        self.assertEqual(winston_jobs.RELEASE_TOOLS["pdf_sign"]["inputs"], {"document": ("text", True), "date": ("yes/no", False)})
        service = (ROOT / "pi" / "winston_whatsapp.py").read_text(encoding="utf-8")
        self.assertIn('if not asks_to_sign(args["document"], item["body"]):', service)
        self.assertIn('{"date": True} if re.search(r"\\b(?:date|dated)\\b", said) else {}', service, "a date only on his own word")
        self.assertIn("sign_document", d.ACTS)


if __name__ == "__main__":
    unittest.main()
