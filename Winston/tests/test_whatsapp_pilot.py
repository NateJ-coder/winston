"""Drive the actual webhook and Twilio transport with an isolated queue and synthetic contacts."""
import json
import os
from pathlib import Path
import sys
import tempfile
import threading
import unittest
from unittest.mock import Mock, patch

import requests
from twilio.request_validator import RequestValidator

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "pi"))
from winston_whatsapp import TwilioTransport, WhatsappGateway, create_server
from winston_jobs import add_device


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
        return self.provider.messages.create.call_args.kwargs.get("body", "")

    def test_maintainer_and_cancellation(self):
        self.message("Find the Azores report", "maintainer")
        self.message("Only 2022", "maintainer")
        self.assertFalse(list((self.jobs / "queue").glob("*.json")))
        self.message("Find the Azores report")
        self.assertIn("before it reached", self.message("cancel"))
        self.message("Find the Azores report")
        self.message("Only 2022")
        self.assertIn("cannot withdraw", self.message("cancel"))
        self.assertIn("queued", self.message("status"))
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
        self.assertIn("queued", self.message("2022"))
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
