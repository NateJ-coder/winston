"""His signature goes on a copy of a PDF, only after his fingerprint, and every use is written down.

The signature here is a made-up squiggle. Nothing in this test is anybody's real signature.
"""
from __future__ import annotations

import io
import os
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
os.environ.setdefault("WINSTON_HOME", tempfile.mkdtemp(prefix="winston-signdoc-"))
sys.path.insert(0, str(ROOT))
from winston import signature, signdoc  # noqa: E402


def squiggle() -> bytes:
    from PIL import Image, ImageDraw
    picture = Image.new("RGBA", (600, 240), (0, 0, 0, 0))
    ImageDraw.Draw(picture).line([(60, 180), (200, 60), (360, 190), (540, 80)], fill=(18, 32, 58, 255), width=7)
    out = io.BytesIO()
    picture.save(out, "PNG")
    return out.getvalue()


def pdf(path, text="Trustees minutes of 27 August. Signed by the chairperson.", pages=2):
    from pypdf import PdfWriter
    from pypdf.generic import DecodedStreamObject, DictionaryObject, NameObject
    writer = PdfWriter()
    for _ in range(pages):
        page = writer.add_blank_page(595, 842)
        stream = DecodedStreamObject()
        stream.set_data(f"BT /F1 12 Tf 60 780 Td ({text}) Tj ET".encode("latin-1"))
        page[NameObject("/Contents")] = writer._add_object(stream)
        font = DictionaryObject({NameObject("/Type"): NameObject("/Font"), NameObject("/Subtype"): NameObject("/Type1"), NameObject("/BaseFont"): NameObject("/Helvetica")})
        page[NameObject("/Resources")] = DictionaryObject({NameObject("/Font"): DictionaryObject({NameObject("/F1"): writer._add_object(font)})})
    writer.write(str(path))
    return path


class Hello:
    def __init__(self, says=""):
        self.says, self.asked = says, []

    def ready(self):
        return True

    def confirm(self, message, always=False):
        self.asked.append((message, always))
        return self.says


class Signing(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name)
        self.kept = signature.Signature(self.folder / "private", lock=lambda data: b"L" + data[::-1], unlock=lambda data: data[1:][::-1])
        import base64
        self.kept.save("data:image/png;base64," + base64.b64encode(squiggle()).decode())
        self.hello = Hello()
        self.signer = signdoc.Signer(self.kept, self.hello, self.folder / "private", clock=lambda: 1_800_000_000.0)

    def dark(self, path, page):
        import pypdfium2
        document = pypdfium2.PdfDocument(str(path))
        picture = document[page].render(scale=1).to_pil().convert("L")
        document.close()
        return [(x, y) for x in range(0, picture.width, 3) for y in range(0, picture.height, 3) if picture.getpixel((x, y)) < 120]

    def test_it_goes_on_a_copy_at_his_spot_after_his_fingerprint_and_is_written_down(self):
        original = pdf(self.folder / "Minutes.pdf")
        before = original.read_bytes()
        seen = signdoc.look(original)
        self.assertEqual((seen["pages"], seen["ink"]), (2, ""))
        self.assertTrue(signdoc.page_picture(original, 1).startswith(b"\x89PNG"))
        done = self.signer.sign(original, 1, 0.5, 0.8, 0.3)
        self.assertEqual(done["name"], "Minutes (signed).pdf")
        self.assertEqual(original.read_bytes(), before, "the original is never changed")
        self.assertEqual(self.hello.asked, [("Winston wants to use your signature: sign Minutes.pdf", True)], "his fingerprint, asked fresh every time")
        marks = [(x, y) for x, y in self.dark(done["copy"], 1) if y > 600]
        self.assertTrue(marks and all(290 <= x <= 485 and 660 <= y <= 760 for x, y in marks), (min(marks), max(marks)))
        self.assertFalse([p for p in self.dark(done["copy"], 0) if p[1] > 600], "only the page he chose")
        used = self.signer.uses()
        self.assertEqual(len(used), 1)
        self.assertEqual((used[0]["document"], used[0]["copy"], used[0]["page"], used[0]["approved"]), ("Minutes.pdf", "Minutes (signed).pdf", 2, "Windows Hello, for this document"))
        self.assertNotIn("picture", used[0])
        again = self.signer.sign(original, 0, 0.1, 0.1, 0.2)
        self.assertEqual(again["name"], "Minutes (signed 2).pdf", "a second copy never replaces the first")
        self.assertEqual(len(self.hello.asked), 2)

    def test_without_his_fingerprint_nothing_is_made_or_written(self):
        original = pdf(self.folder / "Quote.pdf")
        self.signer.hello = Hello("I didn't get your fingerprint, so I haven't started.")
        with self.assertRaises(signature.SignatureProblem):
            self.signer.sign(original, 0, 0.5, 0.5, 0.3)
        self.assertEqual(sorted(p.name for p in self.folder.glob("*.pdf")), ["Quote.pdf"])
        self.assertEqual(self.signer.uses(), [])

    def test_documents_that_need_ink_are_refused_before_his_fingerprint_is_asked(self):
        for name, text in (("Offer to purchase - Unit 12.pdf", "The purchaser offers"), ("Scan0042.pdf", "This is the last will and testament of"),
                           ("Lease.pdf", "The lease shall endure for a period of 25 years from"), ("Paper.pdf", "This promissory note is payable")):
            original = pdf(self.folder / name, text)
            self.assertTrue(signdoc.look(original)["ink"], name)
            with self.assertRaises(signdoc.SignProblem) as refused:
                self.signer.sign(original, 0, 0.5, 0.5, 0.3)
            self.assertIn("needs your pen", str(refused.exception))
            self.assertIn("print", str(refused.exception))
        self.assertEqual(self.hello.asked, [])
        self.assertEqual(signdoc.needs_ink("Lease Unit 4", "a lease for 12 months, and the willing parties agree"), "", "an ordinary lease and the word 'willing' are fine")
        self.assertEqual(signdoc.needs_ink("AGM minutes", "the trustees resolved"), "")

    def test_a_wrong_place_a_wrong_page_or_something_that_is_not_a_pdf_is_refused(self):
        original = pdf(self.folder / "Minutes.pdf")
        for page, x, y, wide in ((5, .5, .5, .3), (0, 1.5, .5, .3), (0, .5, .5, 0.0), (0, "a", .5, .3), (True, .5, .5, .3)):
            with self.assertRaises(signdoc.SignProblem):
                signdoc.place(original, page, x, y, wide, squiggle())
        (self.folder / "notes.txt").write_text("x")
        with self.assertRaises(signdoc.SignProblem):
            signdoc.look(self.folder / "notes.txt")
        self.assertEqual(sorted(p.name for p in self.folder.glob("*.pdf")), ["Minutes.pdf"])

    def test_no_saved_signature_means_no_fingerprint_question(self):
        self.kept.delete()
        with self.assertRaises(signdoc.SignProblem):
            self.signer.sign(pdf(self.folder / "Minutes.pdf"), 0, .5, .5, .3)
        self.assertEqual(self.hello.asked, [])


if __name__ == "__main__":
    unittest.main()
