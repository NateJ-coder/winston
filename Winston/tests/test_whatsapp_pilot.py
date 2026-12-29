"""Drive the actual webhook and Twilio transport with an isolated queue and synthetic contacts."""
import json
import os
os.environ["WINSTON_NATE_TEMPLATES"] = "0"      # these tests are about notes with no approved wording; the built-in ones are tested in test_talk.py
from pathlib import Path
import sys
import tempfile
import threading
import time
import unittest
from unittest.mock import Mock, patch

import requests
from twilio.request_validator import RequestValidator

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "pi"))
from winston_whatsapp import TwilioTransport, WhatsappGateway, create_server
from winston_jobs import add_device, job_status


class Pilot(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        self.jobs = root / "jobs"
        add_device(self.jobs, "fixture", ["work-documents"])
        self.roles = {"operator": "+12025550101", "maintainer": "+12025550102"}
        contacts = root / "contacts.json"
        contacts.write_text(json.dumps({"contacts": [
            {"name": role, "role": role, "e164": phone, "events": ["job_completed", "operator_feedback"]}
            for role, phone in self.roles.items()]}))
        self.base = "https://winston.invalid"
        transport = TwilioTransport("ACfixture", "SKfixture", "fixture", "whatsapp:+12025550103", self.base + "/twilio/whatsapp/status")
        self.provider = Mock()
        self.provider.messages.create.side_effect = lambda **kw: Mock(sid="SM" + str(self.provider.messages.create.call_count))
        transport.client = self.provider
        self.gateway = WhatsappGateway(state_dir=self.jobs, private_dir=root / "private", contact_file=contacts,
                                       public_base_url=self.base, auth_token="fixture", sender=transport.sender,
                                       transport=transport, device="fixture")
        self.http = create_server(self.gateway, port=0)
        threading.Thread(target=self.http.serve_forever, daemon=True).start()
        self.addCleanup(self.http.server_close)
        self.addCleanup(self.http.shutdown)
        self.counter = 0
        self.checkin()                     # his PC is on, unless a test says otherwise

    def checkin(self, ago=0):
        folder = self.jobs / "checkins"
        folder.mkdir(exist_ok=True)
        (folder / "fixture.json").write_text(json.dumps({"device": "fixture", "seen": time.time() - ago}))

    def message(self, body, role="operator", **extra):
        self.counter += 1
        route = "/twilio/whatsapp/inbound"
        data = dict(From="whatsapp:" + self.roles[role], To="whatsapp:+12025550103", Body=body,
                    MessageSid="SMfixture" + str(self.counter))
        data.update(extra)
        sig = RequestValidator("fixture").compute_signature(self.base + route, data)
        response = requests.post("http://127.0.0.1:" + str(self.http.server_port) + route, data=data,
                                 headers={"X-Twilio-Signature": sig}, timeout=3)
        self.assertEqual(response.status_code, 200)
        self.gateway.process_one()
        self.gateway.send_pending()
        last = self.provider.messages.create.call_args
        return last.kwargs.get("body", "") if last else ""

    def test_a_message_that_comes_in_a_moment_late_still_reaches_claude(self):
        self.message("status")
        self.gateway.dialogue = Mock(manner="", mishears=[])
        self.gateway.dialogue.plan.return_value = ("reply", {"text": "It moves heat."})
        real, came = self.gateway._plan_dialogue, []

        def late():
            plan = real()
            if not came:
                came.append(1)
                with self.gateway.store.connect() as db:
                    sender = db.execute("SELECT sender FROM inbound LIMIT 1").fetchone()[0]
                    db.execute("INSERT INTO inbound(sid,sender,body,role,state,created) VALUES('late',?,'what does a heat pump do','operator','queued',?)", (sender, time.time()))
            return plan
        with patch.object(self.gateway, "_plan_dialogue", late):
            self.assertFalse(self.gateway.process_one())
            self.assertTrue(self.gateway.process_one())
        self.gateway.send_pending()
        self.assertEqual(self.provider.messages.create.call_args.kwargs["body"], "It moves heat.")

    def test_maintainer_and_cancellation(self):
        self.message("Find the Azores report", "maintainer")
        self.message("Only 2022", "maintainer")
        self.assertFalse(list((self.jobs / "queue").glob("*.json")))
        self.message("Find the Azores report")
        self.assertIn("hadn’t reached", self.message("cancel"))
        self.message("Find the Azores report")
        self.message("Only 2022")
        self.checkin()
        job = next((self.jobs / "queue").glob("*.json"))
        waiting = json.loads(job.read_text())
        job.write_text(json.dumps(waiting | {"state": "leased", "deliveries": 1, "lease_until": time.time() + 60}))
        self.assertIn("Stopping", self.message("cancel"))
        self.assertEqual(json.loads(job.read_text()).get("stop_requested"), "whatsapp")
        self.assertIn("running", self.message("status"))
        self.assertEqual(len(list((self.jobs / "queue").glob("*.json"))), 1)

    def test_dialogue_year_followup_scope_and_replay(self):
        brain = self.gateway.dialogue = Mock()
        brain.plan.side_effect = [
            ("reply", {"text": "Which year?"}),
            ("search_files", {"query": "Azores financial report 2023"}),
            ("search_files", {"query": "private file"}),
        ]
        self.message("Could you find the adores report please?")
        self.assertIn("queued", self.message("2023"))
        history = brain.plan.call_args.args[1]
        self.assertIn(("assistant", "Which year?"), history)
        self.assertEqual(self.message("2023", MessageSid="SMfixture2"), self.provider.messages.create.call_args.kwargs["body"])
        self.assertIn("unavailable", self.message("Run that search for me", role="maintainer"))
        self.assertEqual(brain.plan.call_args.args[1], [])
        jobs = [json.loads(p.read_text()) for p in (self.jobs / "queue").glob("*.json")]
        self.assertEqual([(j["kind"], j["params"]["description"]) for j in jobs],
                         [("doc_search", "Azores financial report 2023")])
        with self.gateway.store.connect() as db:
            self.assertEqual(db.execute("SELECT count(*) FROM outbox").fetchone()[0], 3)
        job = jobs[0]
        job["state"] = "done"
        job_file = job["id"] + ".json"
        (self.jobs / "queue" / job_file).write_text(json.dumps(job))
        (self.jobs / "results" / job_file).write_text(json.dumps({
            "status": "partial", "result": {"candidates": [{"path": "fixture/2023 report.pdf"}]}}))
        self.assertEqual(self.gateway.complete_jobs(), 1)
        self.assertEqual(self.gateway.complete_jobs(), 0)
        brain.plan.side_effect = None
        brain.plan.return_value = ("get_results", {})
        answer = self.message("What did you find?")
        self.assertIn("2023 report.pdf", answer)
        self.assertIn("could not be checked", answer)

    def test_dialogue_offline_and_reserved_commands(self):
        self.gateway.dialogue = Mock()
        self.gateway.dialogue.plan.side_effect = TimeoutError()
        self.assertIn("temporarily unavailable", self.message("hello"))
        self.assertIn("preview", self.message("send it"))
        self.assertIn("off", self.message("STOP"))
        self.message("find a report")
        self.assertEqual(self.gateway.dialogue.plan.call_count, 1)
        self.assertFalse(list((self.jobs / "queue").glob("*.json")))

    def test_draft_year_given_after_a_question(self):
        brain = self.gateway.dialogue = Mock()
        brain.plan.side_effect = [
            ("reply", {"text": "Which year?"}),
            ("prepare_azores_draft", {"year": "2022"}),
        ]
        self.message("Please draft the Azores Unit 3 report")
        self.assertIn("won't be sent", self.message("2022").replace("’", "'"))
        jobs = [json.loads(p.read_text()) for p in (self.jobs / "queue").glob("*.json")]
        self.assertEqual([(j["kind"], j["params"]["years"]) for j in jobs], [("azores_financials_draft", [2022])])

    def test_draft_needs_his_own_words(self):
        brain = self.gateway.dialogue = Mock()
        brain.plan.side_effect = [
            ("reply", {"text": "Which year?"}),
            ("prepare_azores_draft", {"year": "2022"}),
            ("prepare_azores_draft", {"year": "2021"}),
        ]
        self.message("Find the Azores report")
        self.assertIn("tell me", self.message("2022"))
        self.assertIn("tell me", self.message("Draft it"))
        self.assertFalse(list((self.jobs / "queue").glob("*.json")))

    def test_he_can_change_a_preference_in_his_own_words(self):
        brain = self.gateway.dialogue = Mock()
        brain.plan.return_value = ("change_preference", {"request": "Make the cards larger"})
        self.assertIn("queued the change", self.message("I don't like your small cards, make them bigger"))
        job_file = next((self.jobs / "queue").glob("*.json"))
        job = json.loads(job_file.read_text())
        self.assertEqual((job["kind"], job["params"]["request"]), ("preference_change", "I don't like your small cards, make them bigger"))
        job["state"] = "done"
        job_file.write_text(json.dumps(job))
        (self.jobs / "results" / job_file.name).write_text(json.dumps({
            "status": "completed", "result": {"headline": "Done. Size of my cards: Large."}}))
        self.gateway.complete_jobs()
        self.gateway.send_pending()
        self.assertEqual(self.provider.messages.create.call_args.kwargs["body"], "Done. Size of my cards: Large.")
        self.assertIn("unavailable", self.message("Make your cards bigger", role="maintainer"))

    def finish(self, **result):
        """The PC writes the email and reports back."""
        job_file = max((self.jobs / "queue").glob("*.json"), key=lambda p: json.loads(p.read_text())["submitted"])
        job = json.loads(job_file.read_text())
        job_file.write_text(json.dumps(job | {"state": "done"}))
        (self.jobs / "results" / job_file.name).write_text(json.dumps({"status": "completed", "result": result}))
        self.gateway.complete_jobs()
        self.gateway.send_pending()
        return job

    def test_draft_and_send_are_his_words_not_the_models(self):
        brain = self.gateway.dialogue = Mock()
        brain.plan.return_value = ("write_email", {"to": "Antonio", "subject": "Plumber", "message": "Dear Antonio, the plumber comes on Friday."})
        self.checkin()
        self.assertIn("won’t be sent", self.message("Draft an email to Antonio saying the plumber comes on Friday"))
        draft = self.finish(headline="Drafted, not sent.", draft_file="x")
        self.assertEqual(self.provider.messages.create.call_args.kwargs["body"], "Drafted, not sent.")
        self.assertEqual(draft["params"]["_consent"]["words"], ["Draft an email to Antonio saying the plumber comes on Friday"])
        said = "Send an email to Antonio saying the plumber comes on Friday"
        self.assertIn("sending it now", self.message(said))
        job = self.finish(headline="Sent.", sent=True, body="Dear Antonio, the plumber comes on Friday.")
        self.assertEqual((job["params"]["_consent"]["words"], job["params"]["_consent"]["channel"]), ([said], "whatsapp"))
        self.assertEqual(self.provider.messages.create.call_args.kwargs["body"], "Sent.\n\nDear Antonio, the plumber comes on Friday.")
        self.assertIn("already gone", self.message("send it"))
        self.assertIn("won’t be sent", self.message("Email Antonio that the plumber comes on Friday"))
        self.finish(headline="Drafted.")
        self.assertIn("won’t be sent", self.message("Send an email to Bev saying the plumber comes on Friday"), "the model named somebody he didn't")
        self.finish(headline="Drafted.")
        self.assertIn("attach", self.message("Send an email to Antonio with the invoice attached"))

    def test_send_it_sends_the_draft_he_was_told_about(self):
        brain = self.gateway.dialogue = Mock()
        brain.plan.return_value = ("write_email", {"to": "[email]", "subject": "Lift", "message": "The lift is fixed. Call [number]."})
        self.assertIn("preview", self.message("send it"))
        self.message("Draft an email to a@example.com saying the lift is fixed, call 082 555 0101")
        job = self.finish(headline="Drafted.", draft_file="x")
        self.assertEqual((job["params"]["to"], job["params"]["message"]), ("a@example.com", "The lift is fixed. Call 082 555 0101."))
        self.assertIn("Sending it now", self.message("Yes, send it"))
        send = self.finish(headline="Sent.", sent=True)
        self.assertEqual((send["params"]["from_job"], send["params"]["_consent"]["words"]), (job["id"], ["Yes, send it"]))
        self.assertIn("unavailable", self.message("write it", role="maintainer"))

    def test_an_address_given_when_asked_keeps_his_first_word(self):
        brain = self.gateway.dialogue = Mock()
        brain.plan.side_effect = [("reply", {"text": "What is his address?"}),
                                  ("write_email", {"to": "Sipho", "subject": "Keys", "message": "The keys are ready."})]
        self.message("Send an email to Sipho saying the keys are ready")
        self.assertIn("sending it now", self.message("sipho@example.com"))
        job = json.loads(next((self.jobs / "queue").glob("*.json")).read_text())
        self.assertEqual((job["params"]["to"], len(job["params"]["_consent"]["words"])), ("Sipho <sipho@example.com>", 2))

    def test_what_he_switched_off_is_said_and_nate_is_not_alarmed(self):
        brain = self.gateway.dialogue = Mock()
        brain.plan.return_value = ("search_files", {"query": "levy letter"})
        self.message("Find the levy letter")
        job_file = next((self.jobs / "queue").glob("*.json"))
        job_file.write_text(json.dumps(json.loads(job_file.read_text()) | {"state": "done"}))
        said = "You've switched this off: Find and open files. You can switch it on again in Settings."
        (self.jobs / "results" / job_file.name).write_text(json.dumps({"status": "rejected", "message": said, "result": None}))
        self.gateway.complete_jobs()
        self.gateway.send_pending()
        self.assertEqual(self.provider.messages.create.call_args.kwargs["body"], said)

    def test_what_he_chose_on_the_pc_reaches_whatsapp_and_the_touch_service(self):
        from winston_job_gate import Gate
        from winston_touch import idle_seconds
        gate = Gate(self.jobs, "fixture")
        chosen = {"name": "Craige", "manner": "brief", "manner_prompt": "Use few words.", "voice": "", "quiet": True, "idle_minutes": 40}
        self.assertEqual(idle_seconds(self.jobs, "fixture", 900), 900)
        self.assertTrue(gate.handle({"op": "preferences_sync", "preferences": chosen})["ok"])
        self.assertEqual(idle_seconds(self.jobs, "fixture", 900), 2400)
        brain = self.gateway.dialogue = Mock()
        brain.plan.return_value = ("reply", {"text": "Hello"})
        self.message("Hello there")
        self.assertEqual(brain.manner, "Use few words.")
        for wrong in ({**chosen, "extra": 1}, {**chosen, "quiet": "yes"}, {**chosen, "idle_minutes": 9999}, {**chosen, "name": "x" * 400}, None):
            self.assertFalse(gate.handle({"op": "preferences_sync", "preferences": wrong})["ok"])
        self.assertEqual(idle_seconds(self.jobs, "fixture", 900), 2400)

    def test_whole_pc_search_uses_indexed_root_and_reports_partial_results(self):
        add_device(self.jobs, "fixture", ["work-documents", "local-disk-c"])
        self.gateway.dialogue = Mock()
        self.gateway.dialogue.plan.return_value = ("search_files", {"query": "synthetic report"})
        with patch.dict(os.environ, {"WINSTON_WHATSAPP_SEARCH_TOOL": "filepath_search",
                                     "WINSTON_WHATSAPP_SEARCH_ROOT": "local-disk-c"}):
            self.assertIn("queued", self.message("Find my synthetic report"))
        job_file = next((self.jobs / "queue").glob("*.json"))
        job = json.loads(job_file.read_text())
        self.assertEqual(job["kind"], "filepath_search")
        self.assertEqual(job["params"]["folder"], "local-disk-c")
        job["state"] = "done"
        job_file.write_text(json.dumps(job))
        (self.jobs / "results" / job_file.name).write_text(json.dumps({
            "status": "partial", "result": {"candidates": [], "coverage": {"complete": False}}}))
        self.assertEqual(self.gateway.complete_jobs(), 1)
        self.gateway.send_pending()
        self.assertIn("could not be checked", self.provider.messages.create.call_args.kwargs["body"])

    def test_template_and_timeout(self):
        self.gateway.notify("operator", "job_completed", "A draft is ready.")
        with self.gateway.store.connect() as db:
            db.execute("UPDATE outbox SET updated=0")
        template = "HX" + "b" * 32
        with patch.dict(os.environ, {"WINSTON_TEMPLATE_JOB_COMPLETED": template}):
            self.assertEqual(self.gateway.send_pending(), 1)
        args = self.provider.messages.create.call_args.kwargs
        self.assertNotIn("body", args)
        self.assertEqual(args["content_sid"], template)
        self.assertEqual(json.loads(args["content_variables"]), {"1": "A draft is ready."})
        self.provider.messages.create.side_effect = TimeoutError
        self.message("status")
        count = self.provider.messages.create.call_count
        self.gateway.send_pending()
        self.assertEqual(self.provider.messages.create.call_count, count)
        with self.gateway.store.connect() as db:
            self.assertEqual(db.execute("SELECT state FROM outbox ORDER BY id DESC LIMIT 1").fetchone()[0], "outcome_unknown")

    def test_media_does_not_run_filename_as_command(self):
        result = self.message("Find the Azores report", NumMedia="1", MediaContentType0="audio/ogg")
        self.assertIn("type your request", result)
        with self.gateway.store.connect() as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM conversations").fetchone()[0], 0)


    # ---- staying alive
    def last_state(self):
        with self.gateway.store.connect() as db:
            return db.execute("SELECT state FROM outbox ORDER BY id DESC LIMIT 1").fetchone()[0]

    def loop(self, seconds=1.5):
        stop = threading.Event()
        thread = threading.Thread(target=self.gateway.loop, args=(stop,), daemon=True)
        thread.start()
        time.sleep(seconds)
        alive = thread.is_alive()
        stop.set()
        thread.join(5)
        return alive

    def health(self):
        return requests.get(f"http://127.0.0.1:{self.http.server_port}/healthz", timeout=3).status_code

    def test_an_unreadable_desk_note_is_set_aside(self):
        folder = self.jobs / "maintenance-feedback" / "fixture"
        folder.mkdir(parents=True)
        (folder / "a.json").write_text("{}")
        (folder / "b.json").write_text(json.dumps({"message": "The printer is out of ink"}))
        self.assertTrue(self.loop())
        with self.gateway.store.connect() as db:
            self.assertIn("printer", db.execute("SELECT body FROM outbox WHERE event='operator_feedback'").fetchone()[0])
        self.assertEqual([p.name for p in folder.iterdir()], ["a.unreadable"])

    def test_a_message_that_always_fails_does_not_block_the_next(self):
        self.gateway.dialogue = Mock()
        self.gateway.dialogue.plan.return_value = ("get_help", {})        # no topic: raises every time
        self.assertEqual(self.message("help me"), "")
        self.gateway.process_one()
        self.gateway.process_one()
        self.gateway.send_pending()
        self.assertIn("went wrong", self.provider.messages.create.call_args.kwargs["body"])
        self.assertIn("I’m here", self.message("status"))

    def test_a_vanished_job_is_let_go(self):
        self.message("Find the Azores report")
        self.message("Only 2022")
        for path in (self.jobs / "queue").glob("*.json"):
            path.unlink()
        self.assertIn("lost track", self.message("status"))
        self.assertEqual(self.gateway.complete_jobs(), 1)
        self.assertEqual(self.gateway.complete_jobs(), 0)

    def test_health_fails_when_the_loop_stalls(self):
        self.assertEqual(self.health(), 200)
        self.gateway.last_cycle = time.monotonic() - 301
        self.assertEqual(self.health(), 503)

    # ---- Claude can't be reached: the small model on the Pi does the simple things
    def test_the_local_model_steps_in_for_a_simple_request(self):
        self.gateway.dialogue = Mock()
        self.gateway.dialogue.plan.side_effect = TimeoutError
        local = self.gateway.local = Mock()
        local.ask.return_value = json.dumps({"tool": "search_files", "query": "Azores levy statement"})
        self.assertIn("queued the search for “Azores levy statement”", self.message("I want the Azores levy statement"))
        local.ask.return_value = json.dumps({"tool": "search_files", "query": "file"})
        self.assertIn("Which building", self.message("find that file"))
        local.ask.return_value = json.dumps({"tool": "search_files", "query": "Rosewood 2019"})        # words he never said
        self.assertIn("temporarily unavailable", self.message("have we got the plumber's quote"))
        asked = local.ask.call_count
        self.assertIn("temporarily unavailable", self.message("send the statement to Antonio"))
        self.assertEqual(local.ask.call_count, asked)                                                  # never even asked
        self.message("find the Azores report please", "maintainer")
        self.assertEqual(local.ask.call_count, asked)

    def test_claude_comes_first_until_the_pi_has_shown_it_is_quick(self):
        brain = self.gateway.dialogue = Mock()
        brain.plan.return_value = ("reply", {"text": "Hello"})
        local = self.gateway.local = Mock()
        local.ask.return_value = json.dumps({"tool": "get_status"})
        self.message("have you finished yet")
        local.ask.assert_not_called()
        self.gateway.local_first = True
        brain.plan.reset_mock()
        self.assertIn("I’m here", self.message("have you finished yet"))
        brain.plan.assert_not_called()

    # ---- looking something up, on the Pi itself
    def ask_the_web(self, answer, question="What is the repo rate?"):
        import winston_whatsapp
        brain = self.gateway.dialogue = Mock(key="k")
        brain.plan.side_effect = lambda role, history, body: ("look_up_online", {"question": question})
        search = patch.object(winston_whatsapp.lookup_web, "search", side_effect=answer)
        self.addCleanup(search.stop)
        return search.start()

    def finish_look_up(self):
        self.gateway.look_up()
        if self.gateway._looking:
            self.gateway._looking.join(5)
        self.gateway.send_pending()
        return self.provider.messages.create.call_args.kwargs["body"]

    FOUND = {"sources": {"s1": {"title": "Rates", "publisher": "South African Reserve Bank", "url": "https://www.resbank.co.za/rates", "date": "20 November 2026"}},
             "chapters": [{"sentences": [{"text": "The example rate is 9.99%.", "evidence": {"source": "s1", "passage": ["9.99%"]}}]}]}

    def test_a_question_for_the_web_is_answered_with_his_pc_off(self):
        self.checkin(ago=6000)
        search = self.ask_the_web(lambda *a, **k: self.FOUND)
        self.assertIn("looking that up", self.message("whats the repo rate"))
        said = self.finish_look_up()
        self.assertIn("The example rate is 9.99%.", said)
        self.assertIn("South African Reserve Bank, 20 November 2026: https://www.resbank.co.za/rates", said)
        self.assertEqual(search.call_args.args, ("What is the repo rate?", "k"))
        self.assertFalse(list((self.jobs / "queue").glob("*.json")))         # nothing was given to the PC
        self.gateway.look_up()
        self.assertEqual(search.call_count, 1)

    def test_a_failed_look_up_is_said_and_a_private_one_is_not_sent(self):
        search = self.ask_the_web(RuntimeError)
        self.message("whats the repo rate")
        self.assertIn("Something went wrong", self.finish_look_up())
        self.ask_the_web(RuntimeError, question="Who is [email]?")
        self.assertIn("haven’t sent it", self.message("who is jan@example.com"))
        self.gateway.look_up()
        self.assertEqual(search.call_count, 1)

    def test_cancel_all_stops_the_look_up_and_the_pc_work(self):
        self.ask_the_web(lambda *a, **k: self.FOUND)
        self.gateway.dialogue.plan.side_effect = [("search_files", {"query": "Azores"}), ("look_up_online", {"question": "What is the repo rate?"})]
        self.message("find the azores file")
        self.message("whats the repo rate")
        with self.gateway.store.connect() as db:
            job_id = db.execute("SELECT job_id FROM conversations").fetchone()[0]
        said = self.message("cancel all")
        self.assertIn("stopped looking", said)
        self.assertGreater(len(said), 35)                 # and what became of the PC work
        job = job_status(str(self.jobs), job_id)
        self.assertTrue(job["state"] == "cancelled" or job.get("stop_requested"), job["state"])

    def test_status_mentions_the_look_up_and_a_stopped_one_does_not_hold_up_the_next(self):
        gate = threading.Event()
        self.addCleanup(gate.set)
        search = self.ask_the_web(lambda *a, **k: gate.wait(5) and self.FOUND)
        self.message("whats the repo rate")
        self.gateway.look_up()
        self.assertIn("looking something up", self.message("status"))
        self.message("cancel")
        self.message("whats the repo rate")
        self.gateway.look_up()
        time.sleep(.3)
        self.assertEqual(search.call_count, 2)

    def test_cancel_stops_a_look_up_and_nate_is_not_offered_it(self):
        search = self.ask_the_web(lambda *a, **k: self.FOUND)
        self.message("whats the repo rate")
        self.assertIn("stopped looking", self.message("cancel"))
        self.gateway.look_up()
        search.assert_not_called()
        self.assertIn("unavailable", self.message("whats the repo rate", "maintainer"))

    # ---- his PC is off
    def test_pc_off_is_said_and_a_waiting_request_can_be_dropped(self):
        brain = self.gateway.dialogue = Mock()
        brain.plan.side_effect = lambda role, history, body: ("search_files", {"query": body})
        self.checkin(ago=600)
        self.assertIn("looks off", self.message("levy statement"))
        self.assertIn("I’ve saved the search for “another thing”", self.message("another thing"))
        self.assertIn("I still have the search for “levy statement” saved", self.message("cancel"))
        self.assertIn("Cancelled", self.message("cancel"))
        self.assertIn("nothing", self.message("cancel").replace("no pending", "nothing"))
        self.assertEqual(self.gateway.complete_jobs(), 0)
        self.checkin()
        answer = self.message("another thing")
        self.assertIn("on your PC", answer)
        states = sorted(json.loads(p.read_text())["state"] for p in (self.jobs / "queue").glob("*.json"))
        self.assertEqual(states, ["done", "done", "queued"])
        self.assertIn("still tracking", self.message("a third thing"))
        with self.gateway.store.connect() as db:
            db.execute("UPDATE conversations SET updated=updated-1900")
        self.assertIn("on your PC", self.message("a third thing"))

    def sent(self):
        """Everything he has been sent, in order."""
        self.gateway.send_pending()
        return [c.kwargs.get("body", "") for c in self.provider.messages.create.call_args_list]

    def pc(self):
        from winston_job_gate import Gate
        return Gate(self.jobs, "fixture")

    def do_next(self, gate, status="completed", message=None, **result):
        """The PC collects one job and reports how it went."""
        job = gate.handle({"op": "poll", "wait": 0})["job"]
        gate.handle({"op": "result", "id": job["id"], "status": status, "message": message, "result": result})
        return job

    def test_requests_wait_for_the_pc_and_run_in_order_when_it_is_back(self):
        brain = self.gateway.dialogue = Mock()
        brain.plan.side_effect = lambda role, history, body: ("search_files", {"query": body})
        self.checkin(ago=600)
        asked = ["levy statement", "roof quote", "Genesis letter", "insurance schedule"]
        for text in asked:
            reply = self.message(text)
            self.assertIn("looks off", reply)
            self.assertIn("as soon as the PC is back", reply)
        for text in asked:
            self.assertIn(text, self.message("status"))
        self.gateway.pc_watch()
        self.assertEqual(len(self.sent()), 8, "he has been told once per request; the watch adds nothing")
        # The Pi restarts while the PC is still off: the list is on its storage.
        self.gateway = WhatsappGateway(state_dir=self.jobs, private_dir=self.gateway.private_dir,
                                       contact_file=self.gateway.private_dir.parent / "contacts.json", public_base_url=self.base,
                                       auth_token="fixture", sender=self.gateway.sender, transport=self.gateway.transport, device="fixture")
        gate = self.pc()
        first = gate.handle({"op": "poll", "wait": 0})["job"]
        self.gateway.pc_watch(); self.gateway.pc_watch()
        back = [m for m in self.sent() if "back on" in m]
        self.assertEqual(len(back), 1)
        self.assertIn("4 things you asked for", back[0])
        gate.handle({"op": "result", "id": first["id"], "status": "completed", "result": {"candidates": []}})
        done = [first] + [self.do_next(gate, candidates=[]) for _ in asked[1:]]
        self.assertEqual([job["params"]["description"] for job in done], asked, "in the order he asked")
        self.assertIsNone(gate.handle({"op": "poll", "wait": 0})["job"])
        self.gateway.complete_jobs(); self.gateway.complete_jobs()
        results = [m for m in self.sent() if "I didn't find a file like" in m]
        self.assertEqual(len(results), 4)
        for text, message in zip(asked, results):
            self.assertTrue(message.startswith(f"Search for “{text}”: "), message)
        self.assertIn("completed", self.gateway._status_reply(*self.asking()))

    def asking(self):
        db = self.gateway.store.connect()
        opened = db.__enter__()
        self.addCleanup(lambda: db.__exit__(None, None, None))
        item = {"sender": self.roles["operator"], "role": "operator"}
        return opened, item, self.gateway._conversation(opened, item)

    def test_pc_goes_off_after_he_asked(self):
        brain = self.gateway.dialogue = Mock()
        brain.plan.side_effect = lambda role, history, body: ("search_files", {"query": body})
        self.checkin()
        self.assertIn("on your PC", self.message("levy statement"))
        self.gateway.pc_watch()
        self.assertEqual(len(self.sent()), 1)
        self.checkin(ago=600)
        self.gateway.pc_watch(); self.gateway.pc_watch()
        self.assertEqual(len(self.sent()), 2)
        self.assertIn("went off before it finished the search for “levy statement”", self.sent()[-1])
        self.assertIn("I’ve saved", self.message("roof quote"))          # the first is kept as well
        self.checkin()
        self.gateway.pc_watch()
        self.assertIn("2 things", self.sent()[-1])

    def test_a_busy_pc_is_not_called_off(self):
        brain = self.gateway.dialogue = Mock()
        brain.plan.side_effect = lambda role, history, body: ("search_files", {"query": body})
        self.checkin()
        self.message("levy statement")
        self.pc().handle({"op": "poll", "wait": 0})
        self.checkin(ago=400)                          # quiet for a while, in the middle of a long step
        self.assertEqual(self.gateway.pc_watch(), 0)
        self.checkin(ago=700)
        self.assertEqual(self.gateway.pc_watch(), 1)

    def test_cancel_all_and_the_limit(self):
        brain = self.gateway.dialogue = Mock()
        brain.plan.side_effect = lambda role, history, body: ("search_files", {"query": body})
        self.checkin(ago=600)
        for n in range(10):
            self.assertIn("I’ve saved", self.message(f"file number {n}"))
        self.assertIn("already have 10", self.message("one more"))
        self.assertEqual(self.message("cancel all"), "Cancelled all 10.")
        self.checkin()
        self.assertIsNone(self.pc().handle({"op": "poll", "wait": 0})["job"])
        self.assertEqual(self.gateway.pc_watch(), 0)
        self.assertIn("no WhatsApp job", self.message("status"))

    def test_cancel_a_job_the_pc_had_started_before_it_went_off(self):
        brain = self.gateway.dialogue = Mock()
        brain.plan.side_effect = lambda role, history, body: ("search_files", {"query": body})
        self.checkin()
        self.message("levy statement")
        gate = self.pc()
        job = gate.handle({"op": "poll", "wait": 0})["job"]
        self.checkin(ago=700)
        self.assertIn("won’t carry on", self.message("cancel"))
        self.assertEqual(self.gateway.pc_watch(), 0)
        # Back on, the PC picks its own unfinished job up first, and is told to stop at its first step.
        self.assertTrue(gate.handle({"op": "progress", "id": job["id"], "status": "running", "text": "Reading"})["stop"])

    def test_stopping_from_whatsapp_is_not_called_stopping_at_the_desk(self):
        brain = self.gateway.dialogue = Mock()
        brain.plan.side_effect = lambda role, history, body: ("search_files", {"query": body})
        self.checkin()
        self.message("levy statement")
        gate = self.pc()
        job = gate.handle({"op": "poll", "wait": 0})["job"]
        self.assertIn("Stopping", self.message("cancel"))
        gate.handle({"op": "result", "id": job["id"], "status": "cancelled", "message": "Done before that: Reading. Stopped at your request."})
        self.gateway.complete_jobs()
        self.assertIn("Done before that: Reading", self.sent()[-1])

    def test_emails_saved_while_the_pc_was_off(self):
        brain = self.gateway.dialogue = Mock()
        people = {"antonio": "Antonio", "sulize": "Sulize"}
        def plan(role, history, body):
            if body.casefold().startswith("send it"):
                return "send_last_draft", {}
            name = next(n for key, n in people.items() if key in body.casefold())
            return "write_email", {"to": name, "subject": "", "message": "the plumber comes on Friday"}
        brain.plan.side_effect = plan
        self.checkin(ago=600)
        now = self.message("Send an email to Antonio saying the plumber comes on Friday")
        self.assertIn("I’ve saved the email to Antonio", now)
        self.assertIn("12 hours", now)
        self.assertNotIn("sending it now", now)
        self.assertEqual(self.message("cancel"), "Cancelled. It hadn’t reached your PC.")
        for name in people.values():
            self.assertIn("won’t be sent until", self.message(f"Draft an email to {name} saying the plumber comes on Friday"))
        gate = self.pc()
        jobs = [self.do_next(gate, draft_file="x.eml", recipient=f"{name.lower()}@example.test", headline=f"Draft for {name}.", sent=False)
                for name in people.values()]
        self.gateway.complete_jobs()
        self.assertEqual(self.sent()[-2:], ["Draft for Antonio.", "Draft for Sulize."])
        self.assertIn("Which one", self.message("send it"))
        self.assertIsNone(gate.handle({"op": "poll", "wait": 0})["job"], "nothing goes until he says which")
        self.assertIn("Sending it now", self.message("send it to Antonio"))
        self.assertEqual(gate.handle({"op": "poll", "wait": 0})["job"]["params"]["from_job"], jobs[0]["id"])

    def test_any_year_works_without_the_conversation_service(self):
        self.message("Find the Azores report")
        self.assertIn("2023 report", self.message("2023"))
        job = json.loads(next((self.jobs / "queue").glob("*.json")).read_text())
        self.assertEqual(job["params"]["years"], [2023])

    # ---- delivery
    def test_a_reply_that_never_left_is_sent_later(self):
        from urllib3.exceptions import MaxRetryError, NewConnectionError
        working = self.provider.messages.create.side_effect
        self.provider.messages.create.side_effect = requests.exceptions.ConnectionError(
            MaxRetryError(None, "/", NewConnectionError(None, "no network")))
        self.message("status")
        self.assertEqual(self.last_state(), "retry")
        self.provider.messages.create.side_effect = working
        self.assertEqual(self.gateway.send_pending(), 0, "not straight away")
        with self.gateway.store.connect() as db:
            db.execute("UPDATE outbox SET updated=updated-40")
        self.assertEqual(self.gateway.send_pending(), 1)

    def test_a_refusal_is_final_and_a_doubt_is_never_resent(self):
        from twilio.base.exceptions import TwilioRestException
        for error, state in ((TwilioRestException(400, "/", "bad", 21211), "failed"),
                             (TwilioRestException(429, "/", "slow down", 20429), "retry"),
                             (TwilioRestException(500, "/", "oops"), "outcome_unknown"),
                             (requests.exceptions.ReadTimeout("read"), "outcome_unknown"),
                             (requests.exceptions.ConnectionError("Connection aborted."), "outcome_unknown")):
            self.provider.messages.create.side_effect = error
            self.message("status")
            self.assertEqual(self.last_state(), state, repr(error))

    def test_long_answers_and_lists_arrive_whole(self):
        self.gateway.dialogue = Mock()
        self.gateway.dialogue.plan.return_value = ("reply", {"text": "One\n\n- two\n" + "word " * 200})
        answer = self.message("hello")
        self.assertTrue(answer.startswith("One\n\n- two\n") and len(answer) > 1000)
        self.gateway.dialogue.plan.return_value = ("reply", {"text": "word " * 600})
        self.assertTrue(len(self.message("hello")) <= 1500)

    def test_one_outage_is_one_alert(self):
        with self.gateway.store.connect() as db:
            db.execute("UPDATE contacts SET events=? WHERE role='maintainer'", (json.dumps(["maintenance_incident"]),))
        self.gateway.dialogue = Mock()
        self.gateway.dialogue.plan.side_effect = TimeoutError()
        for number in range(4):
            self.assertIn("temporarily", self.message(f"hello {number}"))
        with self.gateway.store.connect() as db:
            self.assertLessEqual(db.execute("SELECT count(*) FROM outbox WHERE event='maintenance_incident'").fetchone()[0], 2)


class Taps(unittest.TestCase):
    def test_old_taps_are_dropped_and_new_ones_keep_their_order(self):
        from winston_job_gate import Gate
        with tempfile.TemporaryDirectory() as folder:
            gate, now = Gate(folder, "pc"), time.time()

            def event(name, ago, kind="touch_pressed", **more):
                path = Path(folder) / "events" / f"{name}.json"
                path.write_text(json.dumps({"id": name, "kind": kind, "at": now - ago, "device": "pc",
                                            "state": "pending", "acked_by": [], "payload": {}} | more))
                return path
            old = event("m-old", 3600)
            event("z-first", 3)
            event("a-second", 1)
            event("b-notice", 7200, kind="desk_notice")
            done = event("done", 9 * 86400, state="acked", acked_by=["pc"], acked_at=now - 8 * 86400)
            sent = [e["id"] for e in gate.handle({"op": "poll", "wait": 0})["events"]]
            self.assertEqual(sent, ["b-notice", "z-first", "a-second"])
            self.assertTrue(json.loads(old.read_text())["expired"])
            gate.handle({"op": "hello"})
            self.assertFalse(done.exists())


class DialogueAnswers(unittest.TestCase):
    """How the model's answer is read. No network: the request is replaced."""

    def setUp(self):
        from whatsapp_dialogue import Dialogue
        self.dialogue = Dialogue("key", "model")

    @staticmethod
    def call(name, **fields):
        return {"stop_reason": "tool_use", "content": [
            {"type": "text", "text": "Let me look."}, {"type": "tool_use", "name": name, "input": fields}]}

    def test_a_malformed_call_gets_one_more_try(self):
        with patch.object(self.dialogue, "_ask", side_effect=[
                self.call("search_files", query="Azores 2022", year="2022"),     # extra field
                self.call("search_files", query=" Azores 2022 ")]) as ask:
            self.assertEqual(self.dialogue.plan("operator", [], "Find the Azores 2022 report"),
                             ("search_files", {"query": "Azores 2022"}))
        self.assertEqual(ask.call_count, 2)
        self.assertIn("could not be used", ask.call_args.args[0]["system"])

    def test_a_cut_off_answer_is_retried_then_refused(self):
        cut = {"stop_reason": "max_tokens", "content": [{"type": "text", "text": "I will"}]}
        with patch.object(self.dialogue, "_ask", side_effect=[cut, cut]) as ask:
            with self.assertRaises(ValueError):
                self.dialogue.plan("operator", [], "hello")
        self.assertEqual(ask.call_count, 2)

    def test_his_manner_is_used_for_him_and_not_for_nate(self):
        self.dialogue.manner = "Use few words."
        seen = []
        with patch.object(self.dialogue, "_ask", side_effect=lambda payload: seen.append(payload["system"]) or {
                "stop_reason": "end_turn", "content": [{"type": "text", "text": "Hi"}]}):
            self.dialogue.plan("operator", [], "hello")
            self.dialogue.plan("maintainer", [], "hello")
        self.assertIn("Use few words.", seen[0])
        self.assertNotIn("Use few words.", seen[1])

    def test_network_errors_are_not_retried(self):
        with patch.object(self.dialogue, "_ask", side_effect=TimeoutError) as ask:
            with self.assertRaises(TimeoutError):
                self.dialogue.plan("operator", [], "hello")
        self.assertEqual(ask.call_count, 1)

    def test_the_maintainer_is_not_offered_pc_tools(self):
        with patch.object(self.dialogue, "_ask", side_effect=[self.call("search_files", query="x")] * 2):
            with self.assertRaises(ValueError):
                self.dialogue.plan("maintainer", [], "find x")


if __name__ == "__main__":
    unittest.main()
