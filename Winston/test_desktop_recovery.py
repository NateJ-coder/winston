"""Regression checks for interrupted, one-time desktop actions."""
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

from winston.desktop import DesktopHelper
from winston.store import Store


class DesktopRecoveryTests(unittest.TestCase):
    def setUp(self):
        self.home = tempfile.TemporaryDirectory()
        self.addCleanup(self.home.cleanup)
        self.store = Store(Path(self.home.name) / "state.db")
        self.addCleanup(self.store._db.close)

    def add_request(self, request_id, kind, status):
        self.store.enqueue_desktop_request(request_id, kind, {})
        if status != "pending":
            self.store.mark_desktop_request(request_id, status)

    def test_interrupted_one_time_actions_are_not_replayed(self):
        for kind in ("open_file", "select_screen", "watch_screen", "lookup_open"):
            for status in ("running", "retry"):
                self.add_request(f"{kind}-{status}", kind, status)
        self.add_request("not-started", "open_file", "pending")
        self.add_request("notification", "desktop_notification", "running")

        self.assertEqual(self.store.recover_desktop_requests(), 1)

        for kind in ("open_file", "select_screen", "watch_screen", "lookup_open"):
            for status in ("running", "retry"):
                with self.subTest(kind=kind, status=status):
                    request = self.store.desktop_request(f"{kind}-{status}")
                    self.assertEqual(request["status"], "failed")
                    self.assertIn("not retried", request["last_error"])
        self.assertEqual(self.store.desktop_request("not-started")["status"], "pending")
        self.assertEqual(self.store.desktop_request("notification")["status"], "retry")
        reopened = Store(Path(self.home.name) / "state.db")
        try:
            self.assertEqual(reopened.desktop_request("watch_screen-running")["status"], "failed")
            self.assertEqual(reopened.desktop_request("notification")["status"], "retry")
        finally:
            reopened._db.close()

    def test_watch_error_does_not_retry_the_capture(self):
        self.add_request("watch", "watch_screen", "pending")
        worker = SimpleNamespace(store=self.store)
        helper = DesktopHelper(SimpleNamespace(worker=worker))
        attempts = []

        def fail(request):
            attempts.append(request["id"])
            raise RuntimeError("capture interrupted")

        helper._execute = fail
        worker.event = lambda *args: helper._stop.set()
        helper._run()

        self.assertEqual(attempts, ["watch"])
        request = self.store.desktop_request("watch")
        self.assertEqual(request["status"], "failed")
        self.assertIn("capture interrupted", request["last_error"])


if __name__ == "__main__":
    unittest.main()
