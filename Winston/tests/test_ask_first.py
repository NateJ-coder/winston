"""What needs his yes, asked aloud, all the way: the desk's line, the gateway, the real submit_call, the real job gate, the card, his
yes, no or silence, and the sentence he hears. Only Claude's choice of tool and the PC's own work are played. Nothing is sent."""
import json
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / "pi"), str(ROOT / "Winston")]
import whatsapp_dialogue as wd  # noqa: E402
import winston_jobs as wj  # noqa: E402
import winston_whatsapp as ww  # noqa: E402
from winston_job_gate import Gate  # noqa: E402

ARGS = {"look_at_screen": ("what is on my screen", {"question": "What does this error mean?"}),
        "point_at_screen": ("where can I find the save button", {"question": "Where is the save button?"}),
        "watch_screen": ("watch my screen", {"question": "What happens?"}),
        "print_document": ("print the levy statement", {"query": "levy statement"}),
        "sign_document": ("sign the lease for unit 4", {"document": "lease for unit 4"}),
        "change_preference": ("please make your cards bigger", {"request": "make your cards bigger"}),
        "search_files": ("find the levy statement", {"query": "levy statement"}),
        "read_email": ("read my latest email", {"sender": "anyone", "subject": "any", "when": "any", "unread": "no", "want": "latest", "mailbox": "main"}),
        "read_calendar": ("what is on today", {"when": "today", "want": "list", "calendar": "all"}),
        "open_meeting_link": ("open my next meeting", {"which": "next"}),
        "write_email": ("draft an email to Bob saying hello", {"to": "Bob", "subject": "Hello", "message": "Hello"}),
        "prepare_azores_draft": ("draft the Azores report for 2022", {"year": "2022"}),
        "check_pc": ("is my wifi all right", {"what": "wifi"})}
OTHER = {"about_last_answer", "get_status", "get_help", "get_results", "look_up_online", "work_it_out", "keep_that_tool", "send_last_draft"}      # these submit nothing that waits


class AskFirst(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        self.jobs = root / "jobs"
        wj.add_device(self.jobs, "pc", ["work-documents"])
        contacts = root / "contacts.json"
        contacts.write_text(json.dumps({"contacts": [{"name": r, "role": r, "e164": p, "events": ["job_completed", "maintenance_incident"]}
                                                     for r, p in (("operator", "+12025550101"), ("maintainer", "+12025550102"))]}))
        self.g = ww.WhatsappGateway(state_dir=self.jobs, private_dir=root / "private", contact_file=contacts, public_base_url="https://example.test",
                                    auth_token="fixture", sender="+12025550103", transport=Mock(), device="pc")
        self.choice = None
        self.g.dialogue = Mock(plan=lambda *a, **k: self.choice)
        self.gate = Gate(self.jobs, "pc")
        self.gate.handle({"op": "hello"})
        self.poll()
        self.after = ww.desk_request(self.g, {"op": "news", "after": -1})["last"]

    def poll(self):
        return self.gate.handle({"op": "poll", "wait": 0})

    def turn(self):
        """One round of the service, the stages in their real order."""
        for stage in (self.g.process_one, self.g.follow_yes, self.g.complete_jobs):
            stage()

    def heard(self):
        self.turn()
        found = ww.desk_request(self.g, {"op": "news", "after": self.after})
        self.after = found["last"]
        return " ".join(found["items"])

    def say(self, words, tool=None, args=None):
        self.choice = (tool, args) if tool else ("reply", {"text": "Yes?"})
        self.assertTrue(ww.desk_request(self.g, {"op": "say", "text": words, "him": True})["ok"])
        return self.heard()

    def look(self):
        said = self.say(*ARGS["look_at_screen"][:1], "look_at_screen", ARGS["look_at_screen"][1])
        self.assertEqual(said, "I’ll take one look at your screen. If your PC asks first, say yes there.")
        card, = self.poll()["approvals"]
        self.assertEqual((card["tool"], card["action"]["inputs"]["question"]), ("screen_observe", "What does this error mean?"))
        return card

    def alerts(self):
        with self.g.store.connect() as db:
            return [dict(r) for r in db.execute("SELECT * FROM technical_incidents")]

    def finish(self, job, **result):
        self.assertTrue(self.gate.handle({"op": "result", "id": job["id"], "status": result.pop("status", "completed"), "message": result.pop("message", ""), "result": result})["ok"])

    def test_yes_and_the_answer_is_spoken(self):
        card = self.look()
        self.assertEqual(self.heard(), "", "nothing more is said while he has not answered")
        self.assertIsNone(self.poll()["job"], "and nothing has started")
        self.assertTrue(self.gate.handle({"op": "approval_confirm", "id": card["id"]})["ok"])
        self.assertEqual(self.heard(), "")
        job = self.poll()["job"]
        self.assertEqual(job["kind"], "screen_observe")
        self.assertIn("_permission", job["params"])
        self.finish(job, vision={"answer": "It says the attachment is too large."})
        self.assertIn("It says the attachment is too large.", self.heard())
        self.assertEqual(self.heard(), "", "once")
        self.assertEqual(self.alerts(), [])

    def test_no(self):
        card = self.look()
        self.gate.handle({"op": "approval_decide", "id": card["id"], "decision": "declined"})
        self.assertEqual(self.heard(), "All right, I won’t look at your screen.")
        self.assertEqual((self.heard(), self.alerts()), ("", []))

    def later(self, seconds):
        real = time.time
        clock = patch("time.time", side_effect=lambda: real() + seconds)
        clock.start()
        self.addCleanup(clock.stop)

    def test_no_answer_in_a_minute(self):
        card = self.look()
        self.later(63)
        self.poll()
        self.assertIn("I didn’t get your yes on your PC in time, so I didn’t look at your screen.", self.heard())
        self.assertFalse(self.gate.handle({"op": "approval_confirm", "id": card["id"]})["ok"], "a late yes starts nothing")
        self.assertEqual((self.heard(), self.alerts()), ("", []))
        self.assertIn("say yes there", self.say("look at my screen", "look_at_screen", ARGS["look_at_screen"][1]))

    def test_pc_away_before_and_after_asking(self):
        with patch.object(self.g, "_pc_away", return_value=True):
            self.assertIn("Your PC looks off or asleep, so I can’t look at your screen now.", self.say("look at my screen", "look_at_screen", ARGS["look_at_screen"][1]))
        self.assertEqual(self.poll()["approvals"], [])
        self.look()
        self.later(3600)
        self.assertIn("Your PC went off before you could say yes", self.heard())
        self.assertEqual(self.alerts(), [])

    def test_cancel_and_asking_twice(self):
        card = self.look()
        self.assertIn("still waiting for your yes", self.say("look at my screen", "look_at_screen", ARGS["look_at_screen"][1]))
        self.assertIn("Cancelled", self.say("cancel that"))
        self.assertFalse(self.gate.handle({"op": "approval_confirm", "id": card["id"]}).get("ok"))
        self.assertEqual((self.heard(), self.alerts()), ("", []))

    def test_switched_off_on_the_pc_is_said_and_is_no_fault(self):
        for status in ("rejected", "failed"):
            card = self.look()
            self.gate.handle({"op": "approval_confirm", "id": card["id"]})
            self.heard()
            self.finish(self.poll()["job"], status=status, message="Looking at your screen is switched off. You can switch it on in Settings.")
            self.assertIn("Looking at your screen is switched off.", self.heard())
        self.assertEqual(self.alerts(), [])

    def test_a_restart_in_between_loses_nothing(self):
        card = self.look()
        self.g.store = type(self.g.store)(self.g.store.path) if hasattr(self.g.store, "path") else self.g.store
        self.gate.handle({"op": "approval_confirm", "id": card["id"]})
        self.heard()
        self.finish(self.poll()["job"], vision={"answer": "A letter."})
        self.assertIn("A letter.", self.heard())

    def test_every_tool_he_can_ask_for_is_accepted_by_the_real_line_to_the_pc(self):
        self.assertEqual(set(ARGS) | OTHER, {t["name"] for t in wd.COMMON + wd.OPERATOR}, "a new tool must be put in one list or the other")
        for tool, (words, args) in ARGS.items():
            with self.subTest(tool), self.g.store.connect() as db:
                db.execute("DELETE FROM conversations")
                db.execute("DELETE FROM awaiting_yes")
            with self.subTest(tool):
                said = self.say(words, tool, args)
                self.assertNotRegex(said, "didn’t accept|couldn’t queue|couldn’t ask|unavailable")
                got = self.poll()
                waits = tool in ("look_at_screen", "point_at_screen", "watch_screen")
                self.assertEqual((len(got["approvals"]), bool(got["job"])), (1, False) if waits else (0, True), said)
                if got["job"]:
                    self.finish(got["job"], headline="Done.")
        self.assertEqual(self.alerts(), [])

    def test_what_the_fallback_and_the_workshop_ask_for_is_followed_too(self):
        starts = {"screen_observe": {"question": "q"}, "browser_task": {"site": "example.com", "address": "https://example.com/", "task": "find it"}}
        for tool, inputs in starts.items():
            for answer in ("yes", "no", "late"):
                with self.subTest(tool=tool, answer=answer):
                    approval = self.g._start_job(tool, inputs)
                    self.assertIsNone(self.g._outcome(approval))
                    if answer == "yes":
                        self.assertTrue(self.gate.handle({"op": "approval_confirm", "id": approval})["ok"])
                        self.assertIsNone(self.g._outcome(approval))
                        self.finish(self.poll()["job"], headline="Found it.")
                        self.assertTrue(self.g._outcome(approval)["ok"])
                        continue
                    if answer == "no":
                        self.gate.handle({"op": "approval_decide", "id": approval, "decision": "declined"})
                        self.assertTrue(self.g._outcome(approval)["declined"])
                        continue
                    real = time.time
                    with patch("time.time", side_effect=lambda: real() + 700):
                        self.assertTrue(self.g._outcome(approval)["declined"])


if __name__ == "__main__":
    unittest.main()
