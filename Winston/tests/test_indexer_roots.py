import sys
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import unseen  # noqa: E402,F401 - nothing here is drawn on the real screen
from winston.indexer import IndexWorker


class IndexRoots(unittest.TestCase):
    def test_whole_pc_index_refresh_does_not_remove_explicit_search_roots(self):
        cfg = Mock()
        cfg.get.side_effect = lambda key: {
            "roots": {"craig-documents": {"path": "approved"}},
            "index_scope": "whole_pc", "paused": False, "device_id": "test",
        }[key]
        worker = IndexWorker(cfg, Mock())
        worker._wakeup.wait = lambda _: worker._stop.set()
        with patch("winston.indexer.fileindex.fixed_drive_roots", return_value={"local-disk-c": "drive"}), \
             patch("winston.indexer.fileindex.roots", return_value={"craig-documents": {}, "local-disk-c": {}}), \
             patch("winston.indexer.fileindex.register_roots"), \
             patch("winston.indexer.fileindex.remove_root") as remove_index, \
             patch("winston.indexer.docsearch.remove_root") as remove_approved, \
             patch("winston.indexer.docsearch.register_root"), \
             patch("winston.indexer.fileindex.refresh", return_value={
                 "complete": True, "files_indexed": 1, "unreadable": 0}):
            worker._run()
        remove_index.assert_called_once_with("craig-documents")
        remove_approved.assert_not_called()


if __name__ == "__main__":
    unittest.main()
