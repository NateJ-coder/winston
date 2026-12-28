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

    def test_away_he_gets_one_of_three_fixed_lines_only_when_he_wrote_today_and_not_twice(self):
        def ask(what="update"):
            answer = self.gate.handle({"op": "reach_him", "rid": 1, "id": uuid.uuid4().hex, "what": what})
            m.accept_reach(self.g, time.time())
            with self.g.store.connect() as db:
                return answer["ok"], [(r["recipient"], r["body"], r["state"]) for r in db.execute("SELECT * FROM outbox ORDER BY id")]
        self.assertEqual(ask(), (True, []))                      # he hasn't written: nothing may go, and the log says so
        with self.g.store.connect() as db:
            db.execute("UPDATE contacts SET last_inbound=? WHERE role='operator'", (time.time(),))
            db.commit()
        ok, rows = ask()
        self.assertEqual(rows, [("+12025550101", m.REACH_HIM["update"], "queued")])
        self.assertEqual(len(ask()[1]), 1)
        self.assertEqual(ask("Dear Bob, the levy is R4 000")[0], False)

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

    def note(self):
        self.assertTrue(self.gate.handle({"op": "maintenance_feedback", "id": str(uuid.uuid4()), "message": "The printer is out of toner."})["ok"])
        m.accept_desk_notes(self.g, time.time())

    def again(self):
        with self.g.store.connect() as db:
            db.execute("UPDATE outbox SET updated=0")
        return self.g.send_pending()

    def test_wording_whatsapp_has_not_approved_is_tried_once_and_the_note_goes_plainly_when_nate_writes(self):
        class Refused(Exception):
            status, code = 400, 63016
        self.note()
        self.transport.send.side_effect = Refused()
        with patch.dict(os.environ, {"WINSTON_TEMPLATE_OPERATOR_FEEDBACK": "HX" + "a" * 32}):
            self.again()
            self.assertEqual(self.transport.send.call_args[0][0]["content_sid"], "HX" + "a" * 32)
            self.assertEqual(self.rows()[0]["state"], "blocked_service_window")
            self.again(); self.again()
            self.assertEqual(self.transport.send.call_count, 1, "the refused wording is not tried again and again")
            self.transport.send.side_effect = None
            with self.g.store.connect() as db:
                db.execute("UPDATE contacts SET last_inbound=? WHERE role='maintainer'", (time.time(),))
            self.again()
        sent = self.transport.send.call_args[0][0]
        self.assertFalse(sent.get("content_sid"))
        self.assertIn("printer is out of toner", sent["body"])
        self.assertEqual(self.transport.send.call_count, 2)

    def test_wording_whatsapp_takes_and_then_fails_is_kept_for_when_nate_writes(self):
        self.note()
        with patch.dict(os.environ, {"WINSTON_TEMPLATE_OPERATOR_FEEDBACK": "HX" + "b" * 32}):
            self.again()
            self.assertEqual(self.rows()[0]["provider_sid"], "synthetic-sid")
            with patch("twilio.request_validator.RequestValidator.validate", return_value=True):
                self.g.status_callback({"MessageSid": "synthetic-sid", "MessageStatus": "undelivered", "ErrorCode": "63016"}, "sig")
            row = self.rows()[0]
            self.assertEqual((row["state"], row["provider_sid"]), ("blocked_service_window", None))
            self.again()
            self.assertEqual(self.transport.send.call_count, 1)
            with self.g.store.connect() as db:
                db.execute("UPDATE contacts SET last_inbound=? WHERE role='maintainer'", (time.time(),))
            self.again()
        self.assertEqual(self.transport.send.call_count, 2)
        self.assertFalse(self.transport.send.call_args[0][0].get("content_sid"))

    def test_nates_number_typed_in_settings_is_used_and_outlives_a_restart(self):
        for bad in ("0821234567", "+27 82 123 4567", "+1", None, "+12025550102; DROP"):
            self.assertFalse(self.gate.handle({"op": "maintainer_number", "number": bad})["ok"], bad)
        self.assertTrue(self.gate.handle({"op": "maintainer_number", "number": "+12025550101"})["ok"])
        m.accept_number(self.g, time.time())
        with self.g.store.connect() as db:
            self.assertEqual(db.execute("SELECT e164 FROM contacts WHERE role='maintainer'").fetchone()["e164"], "+12025550102", "his dad's own number is never Nate's")
            db.execute("UPDATE contacts SET last_inbound=?, events='[]' WHERE role='maintainer'", (time.time(),))
        self.assertTrue(self.gate.handle({"op": "maintainer_number", "number": "+12025550199"})["ok"])
        m.accept_number(self.g, time.time())
        self.assertFalse((self.g.state_dir / "maintenance-feedback" / "test" / "maintainer-number.set").exists())
        with self.g.store.connect() as db:
            now = db.execute("SELECT * FROM contacts WHERE role='maintainer'").fetchone()
        self.assertEqual((now["e164"], now["last_inbound"]), ("+12025550199", 0), "a new number has not written yet")
        self.assertIn("maintenance_incident", json.loads(now["events"]))
        self.g._install_contacts()                 # a restart reads the contacts file from the first pairing again
        with self.g.store.connect() as db:
            self.assertEqual(db.execute("SELECT e164 FROM contacts WHERE role='maintainer'").fetchone()["e164"], "+12025550199")
        self.note()
        self.assertEqual(self.rows()[-1]["recipient"], "+12025550199")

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
