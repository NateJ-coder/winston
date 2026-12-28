"""Real gate, gateway and SQLite outbox with invented contacts and an offline transport."""
import json
import os
os.environ["WINSTON_NATE_TEMPLATES"] = "0"      # these tests are about notes with no approved wording; the built-in ones are tested in test_talk.py
from datetime import datetime
from pathlib import Path
import sys
import tempfile
import time
import unittest
from unittest.mock import Mock, patch
import uuid

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "pi"))
import winston_maintenance as m
from winston_job_gate import Gate
from winston_whatsapp import WhatsappGateway


class Maintenance(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        root = Path(folder.name)
        contacts = root / "contacts.json"
        contacts.write_text(json.dumps({"contacts": [
            {"role": "operator", "name": "Operator", "e164": "+12025550101", "events": []},
            {"role": "maintainer", "name": "Maintainer", "e164": "+12025550102", "events": list(m.EVENTS)}]}))
        self.transport = Mock()
        self.transport.send.return_value = "synthetic-sid"
        self.g = WhatsappGateway(state_dir=root/"state", private_dir=root/"private",
                                 contact_file=contacts, public_base_url="https://example.test",
                                 auth_token="fixture", sender="+12025550103", device="test", transport=self.transport)
        self.gate = Gate(self.g.state_dir, "test")

    def rows(self):
        with self.g.store.connect() as db:
            return db.execute("SELECT * FROM outbox WHERE kind='maintenance' ORDER BY id").fetchall()

    def test_touching_welcome_sends_nothing_and_feedback_replay_enqueues_once(self):
        self.assertEqual(self.rows(), [])
        msg = {"op": "maintenance_feedback", "id": str(uuid.uuid4()), "message": "Please add bigger captions."}
        for _ in range(2):
            self.assertTrue(self.gate.handle(msg)["ok"])
            m.accept_desk_notes(self.g, time.time())
        self.assertEqual(len(self.rows()), 1)
        self.assertEqual(self.rows()[0]["role"], "maintainer")
        with patch.dict(os.environ, {"WINSTON_TEMPLATE_OPERATOR_FEEDBACK": ""}):
            self.g.send_pending()
        self.transport.send.assert_not_called()
        self.assertEqual(self.rows()[0]["state"], "blocked_service_window")
        with self.g.store.connect() as db:
            db.execute("UPDATE contacts SET last_inbound=? WHERE role='maintainer'", (time.time(),))
            db.execute("UPDATE outbox SET updated=0")
        self.g.send_pending()
        self.g.send_pending()
        self.transport.send.assert_called_once()

    def job(self, name, status, when):
        obj = {"id": name, "kind": "doc_search", "device": "test", "state": "done", "status": status,
               "params": {"description": "PRIVATE CLIENT"}}
        self.gate._write(self.g.state_dir / "queue" / (name+".json"), obj)
        p = self.g.state_dir / "results" / (name+".json")
        p.write_text('{"message":"PRIVATE RESULT"}')
        os.utime(p, (when, when))

    def test_daily_only_exceptions_weekly_replaces_daily_and_excludes_private_content(self):
        def at(day, hour):
            return datetime(2026, 12, day, hour, tzinfo=m.LOCAL).timestamp()
        self.job("a", "completed", at(8, 12))
        m.report_tick(self.g, at(9, 8))
        self.assertFalse(self.rows())
        self.job("b", "failed", at(9, 15))
        m.report_tick(self.g, at(10, 7))
        self.assertFalse(self.rows())
        m.report_tick(self.g, at(10, 8))
        m.report_tick(self.g, at(10, 16))
        self.job("c", "partial", at(13, 12))
        m.report_tick(self.g, at(14, 8))
        m.report_tick(self.g, at(14, 9))
        rows = self.rows()
        self.assertEqual([r["event"] for r in rows], ["maintenance_daily", "maintenance_weekly"])
        self.assertIn("1 completed, 1 partial, 1 failed", rows[1]["body"])
        self.assertNotIn("PRIVATE", rows[1]["body"])

    def test_operator_only_inbound_feedback_is_distinct_from_commands(self):
        with self.g.store.connect() as db:
            for role, sid in (("operator", "one"), ("maintainer", "two")):
                db.execute("INSERT INTO inbound VALUES(?,?,?,?,?,?)",
                           (sid, db.execute("SELECT e164 FROM contacts WHERE role=?", (role,)).fetchone()[0],
                            "Just let Nate know the Azores report button froze", role, "queued", time.time()))
        self.g.process_one()
        self.g.process_one()
        self.assertEqual(len(self.rows()), 1)
        self.assertIn("button froze", self.rows()[0]["body"])

    def test_opt_out_template_and_ambiguous_send(self):
        with self.g.store.connect() as db:
            db.execute("UPDATE contacts SET opted_out=1 WHERE role='maintainer'")
            self.assertIn("paused", m.record_feedback(db, "one", "Example", time.time()))
            db.execute("UPDATE contacts SET opted_out=0 WHERE role='maintainer'")
            m.record_feedback(db, "two", "Another example", time.time())
        sid = "HX" + "a"*32
        self.transport.send.side_effect = TimeoutError
        with patch.dict(os.environ, {"WINSTON_TEMPLATE_OPERATOR_FEEDBACK": sid}):
            self.g.send_pending()
            self.g.send_pending()
        self.transport.send.assert_called_once()
        self.assertEqual(self.transport.send.call_args.args[0]["content_sid"], sid)
        self.assertEqual(self.rows()[1]["state"], "outcome_unknown")

    def test_failed_job_alert_is_redacted_deduplicated_and_delivery_is_honest(self):
        now = time.time()
        self.job("incident-job", "failed", now)
        with self.g.store.connect() as db:
            db.execute("UPDATE contacts SET last_inbound=?", (now,))
            operator = db.execute("SELECT e164 FROM contacts WHERE role='operator'").fetchone()[0]
            db.execute("INSERT INTO conversations VALUES(?, 'operator', 'queued', ?, ?)",
                       (operator, "incident-job", now))
        self.assertEqual(self.g.complete_jobs(), 1)
        self.assertEqual(self.g.complete_jobs(), 0)
        alert = self.rows()[0]
        self.assertEqual(alert["event"], "maintenance_incident")
        self.assertNotIn("PRIVATE", alert["body"])
        with self.g.store.connect() as db:
            reply = db.execute("SELECT body FROM outbox WHERE role='operator'").fetchone()[0]
        self.assertIn("delivery isn't confirmed", reply)
        self.g.incident_followups()
        with self.g.store.connect() as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM outbox WHERE role='operator'").fetchone()[0], 1)
            db.execute("UPDATE outbox SET state='delivered' WHERE id=?", (alert["id"],))
        self.g.incident_followups()
        self.g.incident_followups()
        with self.g.store.connect() as db:
            replies = [r[0] for r in db.execute("SELECT body FROM outbox WHERE role='operator' ORDER BY id")]
        self.assertEqual(len(replies), 2)
        self.assertIn("received", replies[1])

    def test_incident_route_recovery_and_ambiguous_delivery(self):
        now = time.time()
        with self.g.store.connect() as db:
            db.execute("UPDATE contacts SET events='[]' WHERE role='maintainer'")
            operator = db.execute("SELECT e164 FROM contacts WHERE role='operator'").fetchone()[0]
            reply = self.g._incident(db, "technical-job/example", operator, "a PC job failed")
        self.assertIn("couldn't queue", reply)
        self.g.incident_followups()
        self.assertEqual(self.rows(), [])
        with self.g.store.connect() as db:
            db.execute("UPDATE contacts SET events=?,last_inbound=? WHERE role='maintainer'",
                       (json.dumps(list(m.EVENTS)), now))
        self.g.incident_followups()
        self.assertEqual(len(self.rows()), 1)
        self.transport.send.side_effect = TimeoutError
        self.g.send_pending()
        self.g.incident_followups()
        self.g.incident_followups()
        with self.g.store.connect() as db:
            replies = [r[0] for r in db.execute("SELECT body FROM outbox WHERE role='operator'")]
        self.assertEqual(len(replies), 1)
        self.assertIn("can't confirm", replies[0])
        self.g.send_pending()
        self.transport.send.assert_called_once()


if __name__ == "__main__":
    unittest.main()
