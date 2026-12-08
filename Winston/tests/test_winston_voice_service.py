"""Cached preview service tests; never opens a physical audio device."""
from __future__ import annotations

import json
import os
import socket
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch


ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "pi"))
import winston_voice_service as service
import winston_job_gate as gate
import winston_touch as touch


class Process:
    def __init__(self):
        self.stdout = SimpleNamespace(close=lambda: None)
        self.code = None
        self.terminated = False

    def poll(self):
        return self.code

    def wait(self, timeout=None):
        self.code = 0 if self.code is None else self.code
        return self.code

    def terminate(self):
        self.terminated = True
        self.code = -15


class VoiceServiceTests(unittest.TestCase):
    def setUp(self):
        self.runtime = service.VoiceRuntime("unused", "bluez_output.expected")

    def test_sink_resolves_serial_only_when_expected_device_is_default(self):
        text = '  * node.name = "bluez_output.expected"\n  * object.serial = "187"\n'
        with patch.object(service.subprocess, "run", return_value=SimpleNamespace(stdout=text)):
            self.assertEqual(service.selected_sink("bluez_output.expected"), "187")
            with self.assertRaisesRegex(service.VoiceError, "not the current default"):
                service.selected_sink("bluez_output.other")

    def test_preview_uses_verified_path_and_pinned_sink_serial(self):
        decoder, player = Process(), Process()
        with patch.object(service.casting, "cached_preview", return_value=Path("cached.mp3")), \
                patch.object(service, "selected_sink", return_value="187"), \
                patch.object(service.subprocess, "Popen", side_effect=[decoder, player]) as spawn:
            self.assertEqual(self.runtime.preview("voice-id"), {"ok": True})
        self.assertIn("cached.mp3", spawn.call_args_list[0].args[0])
        self.assertEqual(spawn.call_args_list[1].args[0][:3], ["pw-play", "--target", "187"])
        self.assertIsNone(self.runtime._processes)

    def test_stop_cancels_preview_still_checking_sink(self):
        checking, release = threading.Event(), threading.Event()
        errors = []

        def delayed_sink(_node):
            checking.set()
            release.wait(5)
            return "187"

        def preview():
            try:
                self.runtime.preview("voice-id")
            except service.VoiceError as exc:
                errors.append(str(exc))

        with patch.object(service.casting, "cached_preview", return_value=Path("cached.mp3")), \
                patch.object(service, "selected_sink", side_effect=delayed_sink), \
                patch.object(service.subprocess, "Popen") as spawn:
            thread = threading.Thread(target=preview)
            thread.start()
            self.assertTrue(checking.wait(5))
            self.runtime.stop()
            release.set()
            thread.join(5)
            self.assertFalse(thread.is_alive())
            spawn.assert_not_called()
        self.assertIn("stopped before playback", errors[0])

    def test_old_timeout_cannot_stop_a_newer_preview(self):
        old, new = Process(), Process()
        self.runtime._processes = (new,)
        self.runtime.stop(expected=(old,))
        self.assertFalse(new.terminated)
        self.assertEqual(self.runtime._processes, (new,))
        self.runtime.stop()
        self.assertTrue(new.terminated)

    def test_still_stopping_retains_output_ownership(self):
        class Stuck(Process):
            def terminate(self):
                self.terminated = True

            def wait(self, timeout=None):
                raise subprocess.TimeoutExpired("synthetic", timeout)

        stuck = Stuck()
        self.runtime._processes = (stuck,)
        with self.assertRaisesRegex(service.VoiceError, "remains busy"):
            self.runtime.stop()
        self.assertEqual(self.runtime._processes, (stuck,))

    def test_unavailable_sink_never_claims_voice_preview_or_speech(self):
        catalog = {"voices": [{"id": "v", "name": "Fireside", "playable": True}], "pending": [],
                   "playable": 1}
        with patch.object(service.casting, "local_catalog", return_value=catalog), \
                patch.object(service, "selected_sink", side_effect=service.VoiceError("sink offline")):
            status = self.runtime.status()
        self.assertFalse(status["preview"])
        self.assertFalse(status["say"])
        self.assertEqual(status["reason"], "sink offline")

    @unittest.skipUnless(hasattr(socket, "AF_UNIX"), "Unix sockets are unavailable")
    def test_socket_accepts_only_registered_operations(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "voice.sock"
            with service.VoiceServer(path, self.runtime) as server:
                thread = threading.Thread(target=server.serve_forever)
                thread.start()
                try:
                    def send(message):
                        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as client:
                            client.connect(str(path))
                            client.sendall(json.dumps(message).encode() + b"\n")
                            return json.loads(client.makefile("rb").readline())

                    self.assertTrue(send({"op": "stop"})["ok"])
                    with patch.object(self.runtime, "stop", return_value={"ok": True}) as stop:
                        touch.interrupt_voice(path)
                        stop.assert_called_once_with()
                    self.assertFalse(send({"op": "preview", "voice": "v", "path": "arbitrary"})["ok"])
                    self.assertFalse(send({"op": "shell", "command": "ignored"})["ok"])
                    other = gate.Gate(Path(directory) / "other", "other", path, "craig")
                    self.assertFalse(other.handle({"op": "voice_stop"})["ok"])
                    authorised = gate.Gate(Path(directory) / "craig", "craig", path, "craig")
                    self.assertTrue(authorised.handle({"op": "voice_stop", "rid": "abc"})["ok"])
                    with patch.object(self.runtime, "preview", return_value={"ok": True}) as preview:
                        self.assertTrue(authorised.handle({"op": "voice_preview", "voice": "v"})["ok"])
                        preview.assert_called_once_with("v")
                    self.assertFalse(authorised.handle(
                        {"op": "voice_preview", "voice": "v", "path": "arbitrary"})["ok"])
                    self.assertFalse(authorised.handle({"op": "voice_say", "text": "ignored"})["ok"])
                finally:
                    server.shutdown()
                    thread.join(5)

    @unittest.skipUnless(os.name == "posix" and hasattr(socket, "AF_UNIX"), "POSIX signals and Unix sockets are required")
    def test_service_entrypoint_restarts_cleanly_without_audio(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "voice.sock"
            for _ in range(2):
                process = subprocess.Popen([
                    sys.executable, str(ROOT / "pi" / "winston_voice_service.py"),
                    "--socket", str(path), "--catalog-root", str(Path(directory) / "empty"),
                    "--sink-node", "synthetic.sink",
                ], stdout=subprocess.PIPE, stderr=subprocess.PIPE)
                try:
                    deadline = time.monotonic() + 8
                    while not path.exists() and process.poll() is None and time.monotonic() < deadline:
                        time.sleep(0.05)
                    self.assertTrue(path.exists(), "service did not create its socket")
                    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as client:
                        client.connect(str(path))
                        client.sendall(b'{"op":"status"}\n')
                        response = json.loads(client.makefile("rb").readline())
                    self.assertTrue(response["ok"])
                    self.assertFalse(response["preview"])
                finally:
                    process.terminate()
                    process.communicate(timeout=8)
                self.assertEqual(process.returncode, 0)
                self.assertFalse(path.exists(), "service left a stale socket after SIGTERM")


if __name__ == "__main__":
    unittest.main()
