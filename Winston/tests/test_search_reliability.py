import tempfile
import sys
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from winston import docsearch, fileindex, paths
from winston.docsearch import catalog
from winston.docsearch import winsearch
from winston.jobs import files


class SearchReliability(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)

    def test_subfolder_cannot_escape_approved_root(self):
        approved = self.root / "approved"
        approved.mkdir()
        with self.assertRaises(ValueError):
            catalog.walk(approved, "..")
        with self.assertRaises(ValueError):
            catalog.walk(approved, str(self.root))

    def test_access_denial_is_partial_and_preserves_prior_index(self):
        drive = self.root / "drive"
        drive.mkdir()
        (drive / "synthetic.txt").write_text("fixture")
        db = self.root / "index.sqlite"
        fileindex.register_roots({"local-disk-c": str(drive)}, db, scope="whole_pc")
        self.assertTrue(fileindex.refresh("fixture", db_path=db)["complete"])
        self.assertIsNotNone(fileindex.file_record("local-disk-c", "synthetic.txt", db))

        def denied(root, onerror=None):
            onerror(PermissionError("synthetic access denied"))
            return iter(())

        with patch("winston.fileindex.os.walk", side_effect=denied):
            result = fileindex.refresh("fixture", db_path=db)
        self.assertFalse(result["complete"])
        self.assertEqual(len(result["errors"]), 1)
        self.assertIsNotNone(fileindex.file_record("local-disk-c", "synthetic.txt", db))
        self.assertFalse(fileindex.search("synthetic", db_path=db)["coverage"]["scan_complete"])

    def test_document_search_reports_directory_access_failure(self):
        root = self.root / "documents"
        root.mkdir()
        def denied(path, onerror=None):
            onerror(PermissionError("synthetic"))
            return iter(())

        with patch.object(catalog, "roots", return_value={"fixture": str(root)}), \
             patch.object(docsearch, "roots", return_value={"fixture": str(root)}), \
             patch.object(paths, "data_dir", return_value=self.root), \
             patch.object(catalog.os, "walk", side_effect=denied), \
             patch.object(docsearch.winsearch, "coverage", return_value={"indexed": 0, "state": "unavailable"}):
            result = docsearch.search("synthetic report", "fixture")
        self.assertEqual(result["outcome"], "partial_no_match")
        self.assertFalse(result["coverage"]["complete"])
        self.assertIn("access error", result["coverage"]["summary"])

    def test_whole_pc_uses_windows_search_as_bounded_unverified_leads(self):
        root = self.root / "drive"
        root.mkdir()
        inside = root / "synthetic.pdf"
        outside = self.root / "outside.pdf"
        report = {"outcome": "no_match", "coverage": {"complete": False}, "candidates": []}
        with patch.object(files.fileindex, "roots", return_value={"local-disk-c": str(root)}), \
             patch.object(files.fileindex, "search", return_value=report), \
             patch.object(files.navindex, "index_path", return_value=self.root / "missing.sqlite"), \
             patch.object(winsearch, "fulltext_hits", return_value={str(inside), str(outside)}) as service:
            result = files.run_search("fixture", {"folder": "local-disk-c", "query": "synthetic report", "limit": 5}, Mock())
        self.assertEqual(service.call_args.kwargs["limit"], 5)
        candidates = result["summary"]["candidates"]
        self.assertEqual([c["path"] for c in candidates], ["synthetic.pdf"])
        self.assertEqual(candidates[0]["source"], "windows_search")
        self.assertIn("verify", candidates[0]["evidence"])
        self.assertEqual(result["job_status"], "partial")

    def test_windows_search_limit_is_part_of_query(self):
        with patch.object(winsearch, "_query", return_value=[]) as query:
            self.assertEqual(winsearch.fulltext_hits(self.root, ["synthetic"], limit=5), set())
        self.assertIn("SELECT TOP 5 ", query.call_args.args[1])


if __name__ == "__main__":
    unittest.main()
