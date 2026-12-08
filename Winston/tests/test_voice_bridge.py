"""Windows-to-Pi voice bridge tests without connecting to a real device."""
from __future__ import annotations

import sys
import threading
import unittest
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from winston.server import App
from winston.transport import TransportError
from winston.worker import Worker


class Transport:
    simulated = False

    def __init__(self):
        self.requests = []
        self.response = {"ok": True}

    def request(self, request, timeout=40):
        self.requests.append((request, timeout))
        if isinstance(self.response, Exception):
            raise self.response
        return self.response


class BridgeTests(unittest.TestCase):
    def setUp(self):
        self.worker = Worker.__new__(Worker)
        self.worker._lock = threading.RLock()
        self.worker.state = {"code": "connected"}
        self.worker.transport = Transport()
        self.worker._voice_retry_after = 0
        self.worker._voice_status = {}
        self.app = App.__new__(App)
        self.app.worker = self.worker
        self.app.cfg = SimpleNamespace()

    def test_preview_passes_only_voice_id_to_restricted_channel(self):
        self.app.action("voice-preview", {"voice": "voice-1", "text": "not transmitted",
                                          "personality": "brief"})
        self.assertEqual(self.worker.transport.requests, [({"op": "voice_preview", "voice": "voice-1"}, 70)])
        self.app.action("voice-stop", {})
        self.assertEqual(self.worker.transport.requests[-1][0], {"op": "voice_stop"})

    def test_unavailable_and_simulated_never_claim_real_voice(self):
        self.worker.transport.response = TransportError("unsupported operation")
        self.worker._sync_voice(self.worker.transport)
        self.assertFalse(self.worker.voice_status()["preview"])
        self.assertEqual(self.worker.voice_status()["catalog"], [])
        self.worker.transport.simulated = True
        with self.assertRaisesRegex(RuntimeError, "not connected"):
            self.app.action("voice-preview", {"voice": "voice-1"})
        with self.assertRaisesRegex(RuntimeError, "narration is not available"):
            self.app.action("voice-say", {"voice": "voice-1", "text": "example"})

    def test_reported_voice_is_cached_without_claiming_speech(self):
        self.worker.transport.response = {"ok": True, "preview": True, "say": True,
                                          "catalog": [{"id": "v", "name": "Fireside", "playable": True}]}
        self.worker._sync_voice(self.worker.transport)
        status = self.worker.voice_status()
        self.assertTrue(status["preview"])
        self.assertFalse(status["say"])
        self.worker.state["code"] = "reconnecting"
        self.assertEqual(self.worker.voice_status()["catalog"], [])


if __name__ == "__main__":
    unittest.main()
