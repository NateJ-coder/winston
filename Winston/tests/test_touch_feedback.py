"""Verify microphone feedback reflects the local recognizer's actual state."""
import io
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from winston.desktop import DesktopHelper
from winston.store import Store


class Config:
    def __init__(self):
        self.values = {"welcome_complete": True, "listening_available": False}
        self.ready = threading.Event()

    def get(self, key, default=None):
        return self.values.get(key, default)

    def set(self, key, value):
        self.values[key] = value
        if key == "listening_available" and value:
            self.ready.set()


class Process:
    def __init__(self):
        self.finished = threading.Event()
        self.stdin = io.StringIO()
        self.stdout = self

    def __iter__(self):
        yield "ready\n"
        self.finished.wait(5)

    def close(self):
        pass

    def poll(self):
        return 0 if self.finished.is_set() else None

    def terminate(self):
        self.finished.set()

    def wait(self, timeout=None):
        if not self.finished.wait(timeout):
            raise TimeoutError("test process did not finish")
        return 0


class TouchFeedbackTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.store = Store(Path(self.temp.name) / "state.db")
        self.notices = []
        self.events = []
        cfg = Config()
        worker = SimpleNamespace(store=self.store, event=lambda *args: self.events.append(args), desk_talk=lambda do: "closed")
        tray = SimpleNamespace(
            icon=SimpleNamespace(visible=True),
            notify=lambda message, title: self.notices.append((title, message)),
        )
        self.app = SimpleNamespace(
            cfg=cfg, worker=worker, tray=tray, microphone_lock=threading.RLock(),
            audio=SimpleNamespace(busy=lambda: False),
        )
        self.helper = DesktopHelper(self.app)
        self.app.desktop = self.helper

    def tearDown(self):
        self.store._db.close()
        self.temp.cleanup()

    def test_ready_then_toggle_off_reports_both_actual_states(self):
        process = Process()
        self.helper.voice.process = process
        reader = threading.Thread(target=self.helper.voice._read, args=(process,))
        reader.start()
        self.assertTrue(self.app.cfg.ready.wait(2))
        deadline = time.monotonic() + 2
        while not self.store.desktop_requests() and time.monotonic() < deadline:
            time.sleep(0.01)
        active = self.store.desktop_requests()[0]
        self.assertEqual(active["payload"], {"active": True})
        self.helper._execute(active)
        self.helper._execute({"kind": "touch_listen_toggle", "payload": {}})
        reader.join(2)
        self.assertFalse(reader.is_alive())
        # A tap now belongs to the microphones on the desk: it closes this PC's own, if an older version left it open.
        self.assertEqual(self.notices, [("Winston", "Active")])
        self.assertFalse(self.helper.voice.active())
        self.assertFalse(self.app.cfg.get("listening_available"))

    def test_stale_notification_and_pre_welcome_feedback_are_suppressed(self):
        self.app.cfg.set("welcome_complete", False)
        self.helper.notify_listening(True)
        self.assertEqual(self.store.desktop_requests(), [])
        self.app.cfg.set("welcome_complete", True)
        self.helper.notify_listening(True)
        self.helper._execute(self.store.desktop_requests()[0])
        self.assertEqual(self.notices, [])

    def test_failed_start_reports_unavailable_not_active(self):
        process = SimpleNamespace(
            stdout=io.StringIO("unavailable\n"), stdin=io.StringIO(), wait=lambda: 1,
        )
        self.helper.voice.process = process
        self.helper.voice._read(process)
        self.assertFalse(self.app.cfg.get("listening_available"))
        self.helper._execute(self.store.desktop_requests()[0])
        self.assertEqual(
            self.notices,
            [("Winston", "Microphone unavailable. Check your input and meeting settings.")],
        )


if __name__ == "__main__":
    unittest.main()
