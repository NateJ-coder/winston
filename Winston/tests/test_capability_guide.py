"""The capability guide describes current handlers and never starts work."""
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch

root = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(root / path) for path in ("Winston", "pi", "core")]
from winston import capabilityguide as guide
from winston.server import App
from winston.worker import JOB_KINDS
from winston_core.toollibrary import TOOLS
from winston_jobs import RELEASE_TOOLS
from winston_whatsapp import WhatsappGateway


class GuideTests(unittest.TestCase):
    def test_coverage_and_snapshot_match_the_authoritative_catalog(self):
        index = guide.capability_index(JOB_KINDS)
        self.assertEqual({k for k, v in index.items() if v["state"] == "registered"},
                         set(JOB_KINDS) & set(RELEASE_TOOLS))
        for tool in TOOLS:
            self.assertEqual(index[tool.name]["description"], tool.does)
            self.assertEqual(index[tool.name]["approval"], tool.approval)
            self.assertEqual(index[tool.name]["required_inputs"],
                             [name for name, arg in tool.inputs.items() if arg.required])

    def test_statuses_and_private_requirements(self):
        self.assertIn("unavailable", guide.explain("How do I send an email?", [])["answer"])
        result = guide.explain("How do I send an email?", RELEASE_TOOLS, connected=False)
        self.assertIn("confirm", result["answer"])
        self.assertIn("disconnected", result["answer"])
        self.assertIn("three times", guide.explain("How do I select part of my screen?", [])["answer"])
        self.assertIn("unavailable", guide.explain("Can you record a meeting?", [])["answer"])
        self.assertEqual(guide.explain("How do I order pizza?", [])["matches"], [])
        self.assertFalse(guide.help_request("Find the Azores report"))
        self.assertTrue(guide.help_request("Documents"))

    def test_app_uses_read_only_help_endpoint(self):
        app = Mock()
        app.practice_mode = False
        app.cfg.get.return_value = "demo"
        app.worker.state = {"code": "connected"}
        result = App.action(app, "capability-help", {"question": "How do I test my microphone?"})
        self.assertIn("meter", result["answer"])
        self.assertIn("practice", result["answer"])
        self.assertFalse(app.audio.mock_calls)

    def test_help_from_whatsapp_does_not_enter_azores_job_flow(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder)
            contacts = path / "contacts.json"
            contacts.write_text(json.dumps({"contacts": [
                {"role": "operator", "name": "Test", "e164": "+12025550102", "events": []},
                {"role": "maintainer", "name": "Test maintainer", "e164": "+12025550103", "events": []},
            ]}))
            gateway = WhatsappGateway(state_dir=path/"state", private_dir=path/"private",
                                      contact_file=contacts, public_base_url="https://example.test",
                                      auth_token="fixture", sender="+12025550101")
            with gateway.store.connect() as db:
                db.execute("INSERT INTO inbound VALUES(?,?,?,?,?,?)",
                           ("sid", "+12025550102", "How do I find the Azores report?", "operator", "queued", 1))
            with patch("winston_whatsapp.submit_call") as submit:
                self.assertTrue(gateway.process_one())
                submit.assert_not_called()
            with gateway.store.connect() as db:
                self.assertEqual(db.execute("SELECT count(*) FROM conversations").fetchone()[0], 0)
                self.assertIn("unsent draft", db.execute("SELECT body FROM outbox").fetchone()[0])


if __name__ == "__main__":
    unittest.main()
