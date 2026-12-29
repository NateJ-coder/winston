"""A named navigation root must not return results from other approved roots."""
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from winston import fileindex, navindex
from winston.jobs import files


class SearchScope(unittest.TestCase):
    def test_navigation_only_root_does_not_search_local_roots(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            home = base / "home"
            local = base / "local"
            nav = base / "navigation"
            (home / "indexes").mkdir(parents=True)
            local.mkdir()
            nav.mkdir()
            (local / "Matching report.txt").write_text("local", encoding="utf-8")
            (nav / "Matching report.txt").write_text("navigation", encoding="utf-8")
            index = home / "indexes" / "nav-index.sqlite"
            fileindex.register_roots({"local-root": str(local)}, path=home / "indexes" / "file-catalog.sqlite")
            navindex.approve_root("nav-root", str(nav), db_path=index)
            with patch.dict(os.environ, {"WINSTON_HOME": str(home), "WINSTON_NAV_INDEX": str(index)}):
                navindex.refresh(db_path=index, attr_reader=lambda path: 0)
                fileindex.refresh("pc", db_path=home / "indexes" / "file-catalog.sqlite")
                result = files.run_search("job", {"query": "Matching report", "folder": "nav-root"}, type("Context", (), {"step": lambda *_: None})())
            candidates = result["summary"]["candidates"]
            self.assertTrue(candidates)
            self.assertEqual({candidate["root"] for candidate in candidates}, {"nav-root"})
            self.assertFalse(result["summary"]["coverage"]["complete"])


if __name__ == "__main__":
    unittest.main()
