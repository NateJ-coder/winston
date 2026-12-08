"""First-stage voice broker tests using the real dispatcher and a synthetic worker."""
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
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "pi"))
import winston_job_gate as gate
import winston_jobs as jobs
import winston_voice_broker as broker
import winston_voice_tools as voice_tools


class VoiceBrokerTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.state = self.root / "state"
        self.db = self.root / "broker" / "state.db"
        jobs.add_device(self.state, "win-fixture", ["approved"], "Fixture")
        self.broker = self.create()
        self.gate = gate.Gate(self.state, "win-fixture")

    def create(self):
        return broker.VoiceBroker(self.db, self.state, "win-fixture", "approved")

    def poll(self):
        job = self.gate.handle({"op": "poll", "wait": 0})["job"]
        self.assertIsNotNone(job)
        return job

    def finish(self, job, outcome="match", status="completed"):
        response = self.gate.handle({
            "op": "result", "id": job["id"], "status": status,
            "result": {"outcome": outcome, "candidates": [
                {"path": "private/secret.pdf", "ref": "private-hash"}
            ]},
        })
        self.assertTrue(response["ok"])

    def test_correction_suppresses_late_result_and_retains_fields_after_restart(self):
        first = self.broker.find_report("session", "call-1", "Azores financials", unit="2", year=2021)
        first_job = self.poll()
        second = self.broker.find_report("session", "call-2", unit="3", year=2022, replaces=first["task"])
        self.assertEqual(second["task"], first["task"])
        self.assertEqual(second["revision"], 2)
        second_job = self.poll()
        self.assertIn("unit 3", second_job["params"]["description"])
        self.assertIn("year 2022", second_job["params"]["description"])
        self.assertIn("Azores financials", second_job["params"]["description"])
        self.finish(first_job)
        self.assertEqual(self.broker.get_result("session", first["task"], 1)["status"], "superseded")
        self.assertEqual(self.broker.get_result("session", first["task"], 1)["spoken"], "")
        self.finish(second_job)
        result = self.create().get_result("session", first["task"])
        self.assertEqual(result["status"], "done")
        self.assertNotIn("private", json.dumps(result))
        self.assertEqual(len(list((self.state / "queue").glob("*.json"))), 2)

    def test_duplicate_calls_and_concurrent_replay_queue_once(self):
        def call(_):
            return self.broker.find_report("session", "same-call", "Report", year=2022)
        with ThreadPoolExecutor(max_workers=4) as executor:
            results = list(executor.map(call, range(4)))
        self.assertEqual({result["status"] for result in results}, {"working"})
        self.assertEqual(len({result["task"] for result in results}), 1)
        self.assertEqual(len(list((self.state / "queue").glob("*.json"))), 1)
        self.assertEqual(self.broker.find_report("session", "same-call", "Different")["status"], "failed")
        duplicate = self.broker.find_report("session", "different-call", "Report", year=2022)
        self.assertEqual(duplicate["task"], results[0]["task"])
        self.assertEqual(duplicate["revision"], 1)

    def test_interrupted_submission_replays_existing_job(self):
        submit = jobs.submit_call

        def disconnected(*args, **kwargs):
            submit(*args, **kwargs)
            raise OSError("synthetic disconnect")

        with patch.object(jobs, "submit_call", side_effect=disconnected):
            first = self.broker.find_report("session", "one", "Report")
        self.assertEqual(first["status"], "failed")
        resumed = self.create().find_report("session", "one", "Report")
        self.assertEqual(resumed["status"], "working")
        self.assertEqual(len(list((self.state / "queue").glob("*.json"))), 1)

    def test_implicit_correction_separate_search_and_cancel_suppression(self):
        first = self.broker.find_report("session", "one", "Report", year=2021)
        implicit = self.broker.find_report("session", "two", year=2022)
        self.assertEqual((implicit["task"], implicit["revision"]), (first["task"], 2))
        separate = self.broker.find_report("session", "three", "Different report", separate=True)
        self.assertNotEqual(separate["task"], first["task"])
        self.assertEqual(self.broker.cancel_task("other-session", first["task"])["status"], "failed")
        self.assertEqual(self.broker.cancel_task("session", first["task"])["status"], "superseded")
        self.assertEqual(self.broker.get_result("session", first["task"])["spoken"], "")
        self.assertEqual(self.broker.get_result("session", separate["task"])["status"], "working")
        self.assertEqual(self.broker.find_report("session", "four", year=2023,
                                                 replaces=first["task"])["status"], "needs_choice")

    def test_partial_and_ambiguous_results_do_not_claim_success(self):
        first = self.broker.find_report("session", "one", "Report")
        job = self.poll()
        self.finish(job, "match", "partial")
        self.assertIn("incomplete", self.broker.get_result("session", first["task"])["spoken"])
        second = self.broker.find_report("session", "two", "Other")
        job = self.poll()
        self.finish(job, "ambiguous")
        self.assertEqual(self.broker.get_result("session", second["task"])["status"], "needs_choice")

    def test_invalid_inputs_and_binding_fail_closed(self):
        self.assertEqual(self.broker.find_report("session", "one", year=2022)["status"], "needs_choice")
        self.assertEqual(self.broker.find_report("session", "two", "Report", year=True)["status"], "failed")
        self.assertEqual(self.broker.find_report("session", "three", "x" * 200,
                                                 building="b" * 200, unit="u" * 200)["status"], "failed")
        self.assertEqual(len(list((self.state / "queue").glob("*.json"))), 0)
        jobs.add_device(self.state, "win-other", ["approved"], "Other")
        with self.assertRaisesRegex(ValueError, "belongs to another"):
            broker.VoiceBroker(self.db, self.state, "win-other", "approved")
        with self.assertRaisesRegex(ValueError, "approved"):
            broker.VoiceBroker(self.root / "other.db", self.state, "win-fixture", "not-approved")

    @unittest.skipUnless(sys.platform != "win32", "POSIX directory modes are required")
    def test_database_directory_must_be_private(self):
        public = self.root / "public"
        public.mkdir(mode=0o755)
        public.chmod(0o755)
        with self.assertRaisesRegex(ValueError, "private"):
            broker.VoiceBroker(public / "broker.db", self.state, "win-fixture", "approved")

    @unittest.skipUnless(hasattr(socket, "SO_PEERCRED"), "Linux peer credentials are required")
    def test_socket_authenticates_peer_and_exposes_only_search_operations(self):
        path = self.root / "broker.sock"
        with broker.BrokerServer(path, self.broker, os.getuid()) as server:
            thread = threading.Thread(target=server.serve_forever)
            thread.start()
            try:
                client = broker.BrokerClient(path, os.getuid())
                class Registry:
                    def __init__(self):
                        self.handlers = {}

                    def register(self, name, handler):
                        self.handlers[name] = handler

                registry = Registry()
                voice_tools.register_client_tools(registry, client)
                result = json.loads(registry.handlers["find_report"]({
                    "tool_call_id": "call", "description": "Report", "year": 2022,
                }))
                self.assertEqual(result["status"], "working")
                self.assertEqual(json.loads(registry.handlers["find_report"]({
                    "tool_call_id": "call", "description": "Report", "year": 2022,
                }))["task"], result["task"])
                self.assertEqual(client.get_result(result["task"])["status"], "working")
                other = broker.BrokerClient(path, os.getuid())
                self.assertEqual(other.get_result(result["task"])["status"], "failed")
                wrong_server = broker.BrokerClient(path, os.getuid() + 1)
                self.assertEqual(wrong_server.get_result(result["task"])["status"], "failed")
                self.assertEqual(client._request("approval_confirm", task=result["task"])["status"], "failed")
                self.assertEqual(client._request("find_report", call_id="two", description="Report",
                                                 approved=True)["status"], "failed")
                self.assertEqual(client.cancel_task(result["task"])["status"], "superseded")
                self.assertEqual(client.get_result(result["task"])["spoken"], "")
                server.voice_uid = os.getuid() + 1
                self.assertEqual(client.find_report("unauthorized", "Report")["status"], "failed")
                self.assertEqual(len(list((self.state / "queue").glob("*.json"))), 1)
            finally:
                server.shutdown()
                thread.join(5)

    @unittest.skipUnless(hasattr(socket, "SO_PEERCRED"), "Linux peer credentials are required")
    def test_broker_entrypoint_restarts_and_recovers_session(self):
        path = self.root / "broker.sock"
        session = None
        task = None
        for iteration in range(2):
            process = subprocess.Popen([
                sys.executable, str(ROOT / "pi" / "winston_voice_broker.py"),
                "--socket", str(path), "--database", str(self.db), "--state-dir", str(self.state),
                "--device", "win-fixture", "--folder", "approved", "--voice-uid", str(os.getuid()),
            ], stdout=subprocess.PIPE, stderr=subprocess.PIPE)
            try:
                deadline = time.monotonic() + 8
                while not path.exists() and process.poll() is None and time.monotonic() < deadline:
                    time.sleep(0.05)
                self.assertTrue(path.exists(), "broker did not create its socket")
                client = broker.BrokerClient(path, os.getuid(), session)
                if iteration == 0:
                    session = client.conversation
                    result = client.find_report("call", "Report")
                    task = result["task"]
                else:
                    result = client.get_result(task)
                self.assertEqual(result["status"], "working")
            finally:
                process.terminate()
                process.communicate(timeout=8)
            self.assertEqual(process.returncode, 0)
            self.assertFalse(path.exists(), "broker left a stale socket after SIGTERM")
        self.assertEqual(len(list((self.state / "queue").glob("*.json"))), 1)


if __name__ == "__main__":
    unittest.main()
