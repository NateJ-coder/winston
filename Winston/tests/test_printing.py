"""Printing and the PC check. Nothing reaches a real printer: pages go to "Microsoft Print to PDF", into a file."""
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

sys.path[:0] = [str(Path(__file__).resolve().parents[1]), str(Path(__file__).resolve().parents[2] / "core")]
from winston.jobs import pccheck, printing  # noqa: E402

CTX = SimpleNamespace(step=lambda text: None)
HP = {"name": "HP LaserJet", "usual": True, "virtual": False, "ready": True, "says": "ready"}


def pdf(path, pages=2):
    from PIL import Image
    first, *rest = [Image.new("RGB", (595, 842), "white") for _ in range(pages)]
    first.save(path, save_all=True, append_images=rest)
    return path


class Printing(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name)

    def go(self, candidates, printer=HP, sent=None, **params):
        found = {c["ref"]: {"status": "ok", "absolute_path": c["path"], "path": Path(c["path"]).name} for c in candidates}
        with patch.object(printing, "printers", return_value=[printer]), patch.object(printing.docsearch, "roots", return_value=["x"]), \
             patch.object(printing.docsearch, "search", return_value={"candidates": candidates}), patch.object(printing.docsearch, "retrieve", found.get), \
             patch.object(printing.paths, "data_dir", return_value=self.folder), patch.object(printing, "send", lambda pages, name, *a, **k: sent.append((name, pages.count))):
            return printing.run("j", {"query": "levy statement", **params}, CTX)

    def one(self, name, score=10, pages=2):
        return {"ref": name, "path": str(pdf(self.folder / name, pages)), "score": score}

    def test_prints_the_clear_match(self):
        sent = []
        got = self.go([self.one("a.pdf"), self.one("b.pdf", 5)], sent=sent)
        self.assertEqual((sent, got["job_status"]), ([("HP LaserJet", 2)], "completed"))
        self.assertIn("2 pages", got["headline"])

    def test_two_that_could_both_be_it(self):
        sent = []
        got = self.go([self.one("a.pdf"), self.one("b.pdf", 9)], sent=sent)
        self.assertEqual((sent, got["job_status"]), ([], "partial"))
        self.assertIn("a.pdf, or b.pdf", got["headline"])

    def test_a_long_one_asks_first(self):
        sent, long = [], self.one("long.pdf", pages=25)
        self.assertIn("25 pages", self.go([long], sent=sent)["headline"])
        self.assertEqual(sent, [])
        self.go([long], sent=sent, everything=True)
        self.assertEqual(sent, [("HP LaserJet", 25)])

    def test_a_printer_that_cannot(self):
        sent = []
        self.assertIn("out of paper", self.go([self.one("a.pdf")], {**HP, "ready": False, "says": "it's out of paper"}, sent)["headline"])
        self.assertEqual(sent, [])
        with self.assertRaises(printing.JobError):
            printing.choose([{**HP, "virtual": True}])

    def test_the_real_way_through_windows(self):
        names = [p["name"] for p in printing.printers()]
        if "Microsoft Print to PDF" not in names:
            self.skipTest("no PDF printer here")
        out = self.folder / "out.pdf"
        pages = printing.Pages(pdf(self.folder / "in.pdf", 3))
        self.addCleanup(pages.close)
        printing.send(pages, "Microsoft Print to PDF", "Winston test", to_file=str(out))
        import time
        import pypdf
        for _ in range(40):
            try:
                self.assertEqual(len(pypdf.PdfReader(str(out)).pages), 3)
                return
            except (OSError, pypdf.errors.PyPdfError):
                time.sleep(.5)
        self.fail("nothing came out")


class Checks(unittest.TestCase):
    def test_a_sentence_says_what_to_check(self):
        self.assertEqual(pccheck.wanted("how fast is the wifi?"), ["network", "speed"])
        self.assertEqual(pccheck.wanted("is the printer on"), ["printers"])
        self.assertEqual(pccheck.wanted("is everything all right"), list(pccheck.CHECKS))

    def test_it_reads_this_pc_and_one_fault_hides_nothing(self):
        with patch.object(pccheck, "memory", side_effect=OSError):
            got = pccheck.run("j", {"what": "disk, memory, battery"}, CTX)
        self.assertIn("GB free", got["headline"])
        self.assertIn("couldn't check the memory", got["headline"])
        self.assertEqual(set(got["summary"]["checks"]), {"disk", "memory", "battery"})


if __name__ == "__main__":
    unittest.main()
