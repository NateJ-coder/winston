"""His signature on a PDF: where it goes, what is refused, and that the original is never touched. All PDFs are made up here."""
from __future__ import annotations

import hashlib
import io
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "Winston"))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from pdfmake import pdf, signature_png  # noqa: E402
from winston import pdfsign  # noqa: E402

LEASE = [(72, 700, "Lease renewal for unit 4"), (72, 200, "Signature: ______________________"), (72, 170, "Date: __________")]


def dark(data: bytes, page: int, box, scale=2.0) -> int:
    """How many dark dots are inside the box on that page: ink, or none."""
    import pypdfium2
    document = pypdfium2.PdfDocument(data)
    try:
        image = document[page].render(scale=scale).to_pil().convert("L")
    finally:
        document.close()
    high = image.height
    part = image.crop((int(box[0] * scale), int(high - box[3] * scale), int(box[2] * scale), int(high - box[1] * scale)))
    return sum(part.histogram()[:110])


class Where(unittest.TestCase):
    def test_its_own_signature_field_is_used_first(self):
        found = pdfsign.check(pdf([LEASE], field=(0, [300, 100, 480, 150])))
        self.assertEqual((found["how"], found["page"], found["box"]), ("field", 0, [300.0, 100.0, 480.0, 150.0]))

    def test_the_word_signature_gives_the_place_just_past_it_on_its_line(self):
        found = pdfsign.check(pdf([LEASE]))
        self.assertEqual((found["how"], found["page"], found["pages"]), ("words", 0, 1))
        left, bottom, right, top = found["box"]
        self.assertTrue(110 < left < 160 and bottom < 200 < top and right - left == pdfsign.WIDE, found["box"])

    def test_the_last_page_that_asks_is_the_one(self):
        found = pdfsign.check(pdf([[(72, 700, "Signature of landlord on page 3")], [(72, 600, "Terms")], [(72, 300, "Signed by: ")]]))
        self.assertEqual((found["page"], found["pages"], found["how"]), (2, 3, "words"))
        self.assertTrue(found["box"][1] < 300 < found["box"][3])

    def test_a_document_that_shows_no_place_leaves_it_to_him(self):
        found = pdfsign.check(pdf([[(72, 700, "Minutes of the meeting")], [(72, 700, "Nothing to put a name to")]]))
        self.assertEqual((found["how"], found["box"], found["page"]), ("none", None, 1))
        box = pdfsign.around(pdf([[(72, 700, "Minutes")]]), 0, 0.5, 0.5)
        self.assertAlmostEqual((box[0] + box[2]) / 2, 297.5, delta=1)
        self.assertAlmostEqual((box[1] + box[3]) / 2, 421, delta=1)
        corner = pdfsign.around(pdf([[(72, 700, "Minutes")]]), 0, 1.0, 1.0)
        self.assertTrue(corner[2] <= 595 and corner[1] >= 0, "a box near the edge stays on the page")
        with self.assertRaises(pdfsign.Refused):
            pdfsign.around(pdf([[(72, 700, "Minutes")]]), 4, 0.5, 0.5)


class RefusedOnes(unittest.TestCase):
    def refused(self, data):
        with self.assertRaises(pdfsign.Refused) as why:
            pdfsign.check(data)
        return str(why.exception)

    def test_a_password_a_digital_signature_and_a_damaged_file(self):
        self.assertIn("password", self.refused(pdf([LEASE], password="secret")))
        self.assertIn("already carries a digital signature", self.refused(pdf([LEASE], field=(0, [300, 100, 480, 150]), signed=True)))
        self.assertIn("can’t open", self.refused(b"%PDF-1.4 not really"))
        self.assertIn("can’t open", self.refused(b""))

    def test_a_document_that_wants_ink_or_a_certificate_is_told_what_this_is(self):
        for words in ("This form must be signed in ink.", "Sworn before a Commissioner of Oaths", "Original signatures only", "An advanced electronic signature is required",
                      "To be notarised"):
            said = self.refused(pdf([[(72, 700, words), (72, 200, "Signature:")]]))
            self.assertIn("a picture of your signature, not a certificate", said, words)

    def test_signing_itself_refuses_the_same_documents(self):
        for data in (pdf([LEASE], password="secret"), pdf([[(72, 700, "must be signed in ink"), (72, 200, "Signature:")]])):
            with self.assertRaises(pdfsign.Refused):
                pdfsign.sign(data, signature_png(), 0, [100, 100, 270, 146])
        with self.assertRaises(pdfsign.Refused):
            pdfsign.sign(pdf([LEASE], rotate=90), signature_png(), 0, [100, 100, 270, 146])


class Signing(unittest.TestCase):
    def test_the_signature_lands_in_the_box_and_nowhere_else_and_the_words_stay(self):
        from pypdf import PdfReader
        original = pdf([[(72, 700, "Terms")], LEASE])
        found = pdfsign.check(original)
        self.assertEqual(found["page"], 1)
        box = found["box"]
        line = dark(original, 1, box)                # only the dotted line he signs on
        signed = pdfsign.sign(original, signature_png(), 1, box)
        self.assertGreater(dark(signed, 1, box), line + 150, "his signature is in the box")
        self.assertEqual(dark(signed, 1, [300, 500, 500, 600]), 0)
        self.assertEqual(dark(signed, 0, box), 0, "the other page is as it was")
        text = PdfReader(io.BytesIO(signed)).pages[1].extract_text()
        self.assertIn("Lease renewal for unit 4", text)
        self.assertEqual(len(PdfReader(io.BytesIO(signed)).pages), 2)
        self.assertNotIn(b"Sig /Filter", signed)

    def test_a_date_is_written_only_when_asked_for(self):
        from pypdf import PdfReader
        original = pdf([LEASE])
        box = pdfsign.check(original)["box"]
        without = pdfsign.sign(original, signature_png(), 0, box)
        dated = pdfsign.sign(original, signature_png(), 0, box, date="28 December 2026")
        self.assertNotIn("28 December 2026", PdfReader(io.BytesIO(without)).pages[0].extract_text())
        self.assertIn("28 December 2026", PdfReader(io.BytesIO(dated)).pages[0].extract_text())

    def test_the_original_is_only_read_and_the_copy_gets_its_own_name(self):
        with tempfile.TemporaryDirectory() as folder:
            original = Path(folder) / "Lease unit 4.pdf"
            original.write_bytes(pdf([LEASE]))
            before = hashlib.sha256(original.read_bytes()).hexdigest()
            data = original.read_bytes()
            signed = pdfsign.sign(data, signature_png(), 0, pdfsign.check(data)["box"])
            first = pdfsign.beside(original)
            self.assertEqual(first.name, "Lease unit 4 (signed).pdf")
            first.write_bytes(signed)
            self.assertEqual(pdfsign.beside(original).name, "Lease unit 4 (signed 2).pdf", "an earlier signed copy is never written over")
            self.assertEqual(hashlib.sha256(original.read_bytes()).hexdigest(), before)

    def test_the_picture_he_is_shown_has_the_box_on_it(self):
        from PIL import Image
        data = pdf([LEASE])
        box = pdfsign.check(data)["box"]
        plain, wide, high = pdfsign.picture(data, 0, None)
        boxed, _, _ = pdfsign.picture(data, 0, box)
        self.assertTrue(abs(wide - 892) <= 1 and abs(high - 1263) <= 1)
        self.assertNotEqual(plain, boxed)
        raw = Image.open(io.BytesIO(boxed)).convert("RGB").tobytes()
        amber = sum(1 for at in range(0, len(raw), 3) if raw[at:at + 3] == bytes((196, 122, 20)))
        self.assertGreater(amber, 500)



class Cropped(unittest.TestCase):
    def test_on_a_cropped_page_it_goes_where_the_picture_showed_it(self):
        import io
        import pypdfium2
        from PIL import Image
        from pypdf import PdfReader, PdfWriter
        from pypdf.generic import RectangleObject
        writer = PdfWriter()
        page = writer.add_blank_page(600, 800)
        page.cropbox = RectangleObject((100, 200, 500, 700))
        out = io.BytesIO()
        writer.write(out)
        data = out.getvalue()
        box = pdfsign.around(data, 0, .5, .5)
        ink = io.BytesIO()
        Image.new("RGBA", (340, 92), (0, 0, 0, 255)).save(ink, "PNG")
        shown, wide, high = pdfsign.picture(data, 0, box, scale=1)
        self.assertEqual((wide, high), (400, 500))
        self.assertAlmostEqual((box[0] + box[2]) / 2, 300, delta=1)
        self.assertAlmostEqual((box[1] + box[3]) / 2, 450, delta=1)
        signed = pypdfium2.PdfDocument(pdfsign.sign(data, ink.getvalue(), 0, box))
        drawn = signed[0].render(scale=1).to_pil().convert("L").point(lambda v: 255 if v < 100 else 0).getbbox()
        signed.close()
        marked = Image.open(io.BytesIO(shown)).convert("L").point(lambda v: 255 if v < 200 else 0).getbbox()
        for ours, his in zip(drawn, marked):
            self.assertAlmostEqual(ours, his, delta=4)


if __name__ == "__main__":
    unittest.main()
