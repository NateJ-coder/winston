"""Stopping a job from away from the desk ("cancel" on WhatsApp), through the Pi's gate.

A queued job is withdrawn. A job the PC already has gets the request written on it, which the gate answers on
that job's next progress report, as it answers a head tap. Nothing is handed to the PC as an event, and a job
the PC would be handed again (after sleeping, or when a reply arrives) is cancelled on the Pi instead.
"""
import json
import sys
import tempfile
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "pi"))
import winston_job_gate  # noqa: E402
import winston_jobs as wj  # noqa: E402

DEVICE = "win-test-stop"


class StopFromAway(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.state = Path(self.tmp.name)
        for d in ("queue", "results", "checkins", "events", "replies"):
            (self.state / d).mkdir()
        self.gate = winston_job_gate.Gate(self.state, DEVICE)

    def tearDown(self):
        self.tmp.cleanup()

    def queued(self, job_id="job-1"):
        job = {"id": job_id, "kind": "doc_search", "params": {"q": "levy"}, "state": "queued", "device": DEVICE,
               "created": time.time()}
        (self.state / "queue" / f"{job_id}.json").write_text(json.dumps(job))
        return job

    def test_queued_job_is_withdrawn(self):
        self.queued()
        self.assertEqual(wj.request_stop(str(self.state), "job-1"), "withdrawn")
        self.assertEqual(json.loads((self.state / "queue" / "job-1.json").read_text())["status"], "cancelled")
        self.assertEqual(wj.request_stop(str(self.state), "job-1"), "finished")
        self.assertEqual(wj.request_stop(str(self.state), "job-none"), "unknown")

    def test_running_job_stops_on_its_next_progress_report(self):
        self.queued()
        leased = self.gate._next_job()
        self.assertEqual(leased["id"], "job-1")
        self.assertEqual(wj.request_stop(str(self.state), "job-1", "whatsapp"), "asked")
        self.assertEqual(self.gate._next_events(), [], "a stop request is never delivered as an event")
        reply = self.gate.handle({"op": "progress", "id": "job-1", "status": "running", "text": "Reading the files"})
        self.assertEqual((reply["stop"], reply["how"]), (True, "whatsapp"))
        self.assertEqual(list((self.state / "events").glob("*.json")), [], "nothing is written as an event")
        self.assertEqual(json.loads((self.state / "queue" / "job-1.json").read_text())["stop_requested"], "whatsapp")

    def test_request_for_another_job_does_not_stop_this_one(self):
        self.queued("job-1")
        self.queued("job-2")
        self.gate._next_job()
        self.assertEqual(wj.request_stop(str(self.state), "job-2", "whatsapp"), "withdrawn")
        reply = self.gate.handle({"op": "progress", "id": "job-1", "status": "running", "text": "Reading"})
        self.assertFalse(reply["stop"])

    def test_sleeping_pc_never_gets_the_job_back(self):
        self.queued()
        self.gate._next_job()
        wj.request_stop(str(self.state), "job-1", "whatsapp")
        path = self.state / "queue" / "job-1.json"
        job = json.loads(path.read_text())
        job["lease_until"] = time.time() - 1          # the PC slept through its lease
        path.write_text(json.dumps(job))
        self.assertIsNone(self.gate._next_job(), "not handed over again")
        after = json.loads(path.read_text())
        self.assertEqual((after["state"], after["status"]), ("done", "cancelled"))

    def test_head_tap_still_stops(self):
        self.queued()
        self.gate._next_job()
        (self.state / "events" / "tap.json").write_text(json.dumps({
            "id": "tap", "kind": "touch_pressed", "at": time.time(), "device": DEVICE, "state": "pending",
            "payload": {"gesture": "one"}}))
        reply = self.gate.handle({"op": "progress", "id": "job-1", "status": "running", "text": "Reading"})
        self.assertEqual((reply["stop"], reply["how"]), (True, "tap"))


if __name__ == "__main__":
    unittest.main(verbosity=1)
