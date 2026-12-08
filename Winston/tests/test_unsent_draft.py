import base64
import hashlib
import datetime
import tempfile
import sys
import unittest
from email.message import EmailMessage
from email import policy
from pathlib import Path
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from winston.outlook import Microsoft365, MAILBOX, ConnectionProblem, TemporaryConnectionProblem, _account_key
from winston.fixtures import create_sample_folder
from winston.jobs import azores
from winston.worker import _summary


class UnsentDraft(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        self.connector = Microsoft365(root / "m365")
        self.connector.registry[_account_key(MAILBOX)] = {
            "state": "signed_in",
            "capabilities": {"outlook_draft": {"state": "verified"}},
        }
        message = EmailMessage()
        message["To"] = "Example <person@example.invalid>"
        message["Subject"] = "Synthetic report"
        message.set_content("Test body")
        message.add_attachment(b"synthetic bytes", maintype="application", subtype="pdf", filename="report.pdf")
        self.path = root / "draft.eml"
        self.path.write_bytes(message.as_bytes(policy=policy.SMTP))
        self.digest = hashlib.sha256(self.path.read_bytes()).hexdigest()
        self.calls = []
        self.attachment = b"synthetic bytes"
        self.is_draft = True
        self.folder = "draft-folder"

    def graph(self, token, path, params=None, method="GET", payload=None, prefer_text=False):
        self.calls.append((method, path))
        if method == "POST":
            return {"id": "draft-id"}
        if path.endswith("/mailFolders/drafts"):
            return {"id": "draft-folder"}
        if path.endswith("/attachments"):
            return {"value": [{"name": "report.pdf", "size": len(self.attachment),
                               "contentBytes": base64.b64encode(self.attachment).decode()}]}
        return {"id": "draft-id", "isDraft": self.is_draft, "parentFolderId": self.folder,
                "subject": "Synthetic report",
                "body": {"contentType": "text", "content": "Test body\n"},
                "toRecipients": [{"emailAddress": {"address": "person@example.invalid"}}],
                "ccRecipients": [], "bccRecipients": []}

    def run_draft(self, job="job-1"):
        return self.connector.prepare_unsent_draft(
            job_id=job, mailbox=MAILBOX, eml_path=self.path, input_sha256=self.digest)

    def test_create_readback_and_replay_never_send(self):
        with patch.object(self.connector, "_token", return_value="token"), \
             patch("winston.outlook.graph", side_effect=self.graph):
            self.assertEqual(self.run_draft()["state"], "verified_unsent")
            self.assertEqual(self.run_draft()["state"], "verified_unsent")
        self.assertEqual(sum(method == "POST" for method, _ in self.calls), 1)
        self.assertFalse(any(path.endswith("/send") for _, path in self.calls))

    def test_permission_and_changed_attachment_are_not_success(self):
        self.connector.registry[_account_key(MAILBOX)]["capabilities"]["outlook_draft"]["state"] = "needs_consent"
        with self.assertRaises(ConnectionProblem):
            self.run_draft()
        self.connector.registry[_account_key(MAILBOX)]["capabilities"]["outlook_draft"]["state"] = "verified"
        self.attachment = b"wrong bytes"
        with patch.object(self.connector, "_token", return_value="token"), \
             patch("winston.outlook.graph", side_effect=self.graph), self.assertRaises(ConnectionProblem):
            self.run_draft()

    def test_timeout_creating_draft_is_unknown_and_not_replayed(self):
        with patch.object(self.connector, "_token", return_value="token"), \
             patch("winston.outlook.graph", side_effect=TemporaryConnectionProblem("offline")) as graph:
            self.assertEqual(self.run_draft()["state"], "unknown")
            self.assertEqual(self.run_draft()["state"], "unknown")
            graph.assert_called_once()

    def test_confirmed_send_reuses_verified_draft_and_rechecks_it(self):
        message = __import__("email").message_from_bytes(self.path.read_bytes(), policy=policy.default)
        preview = self.connector._message_preview(message)
        with patch.object(self.connector, "_token", return_value="token"), \
             patch("winston.outlook.graph", side_effect=self.graph):
            draft = self.run_draft()
            sent = self.connector.confirmed_send(
                job_id="send-1", mailbox=MAILBOX, eml_path=self.path, input_sha256=self.digest,
                approved_preview=preview, existing_draft_id=draft["draft_id"])
        self.assertEqual(sent["state"], "accepted_by_microsoft")
        self.assertEqual(sum(method == "POST" and path.endswith("/messages") for method, path in self.calls), 1)
        self.assertEqual(sum(method == "POST" and path.endswith("/send") for method, path in self.calls), 1)

    def test_confirmed_send_refuses_changed_cc(self):
        message = __import__("email").message_from_bytes(self.path.read_bytes(), policy=policy.default)
        preview = self.connector._message_preview(message)
        def altered(token, path, params=None, method="GET", payload=None, prefer_text=False):
            result = self.graph(token, path, params, method, payload, prefer_text)
            if method == "GET" and path.endswith("/draft-id"):
                result["ccRecipients"] = [{"emailAddress": {"address": "other@example.invalid"}}]
            return result
        with patch.object(self.connector, "_token", return_value="token"), \
             patch("winston.outlook.graph", side_effect=altered), self.assertRaises(ConnectionProblem):
            self.connector.confirmed_send(
                job_id="send-cc", mailbox=MAILBOX, eml_path=self.path, input_sha256=self.digest,
                approved_preview=preview, existing_draft_id="draft-id")
        self.assertFalse(any(path.endswith("/send") for _, path in self.calls))

    def test_item_must_still_be_an_unsent_draft(self):
        self.is_draft = False
        with patch.object(self.connector, "_token", return_value="token"), \
             patch("winston.outlook.graph", side_effect=self.graph), self.assertRaises(ConnectionProblem):
            self.run_draft()

    def test_item_must_be_in_the_selected_mailbox_drafts_folder(self):
        self.folder = "other-folder"
        with patch.object(self.connector, "_token", return_value="token"), \
             patch("winston.outlook.graph", side_effect=self.graph), self.assertRaises(ConnectionProblem):
            self.run_draft()

    def test_selects_only_one_explicitly_verified_account(self):
        self.connector.registry[_account_key(MAILBOX)]["mailbox"] = MAILBOX
        self.assertEqual(self.connector.selected_draft_mailbox(), MAILBOX)
        self.connector.registry["second"] = {
            "mailbox": "other@example.invalid", "state": "signed_in",
            "capabilities": {"outlook_draft": {"state": "verified"}},
        }
        self.assertIsNone(self.connector.selected_draft_mailbox())

    def test_synthetic_job_reaches_outlook_drafts_and_replays_once(self):
        root = create_sample_folder(self.path.parent)
        ctx = Mock()
        ctx.simulated = False
        ctx.w.m365 = self.connector
        ctx.sender = {"name": "Winston demo sender", "address": "demo.sender@example.invalid"}
        ctx.drafts_dir = self.path.parent / "drafts"
        ctx.root_path.return_value = root
        ctx.root_label.return_value = "sample"
        ctx.today.return_value = datetime.date(2026, 12, 4)
        ctx.now_iso.return_value = "2026-12-04T00:00:00"
        self.connector.registry[_account_key(MAILBOX)]["mailbox"] = MAILBOX
        saved = {}

        def graph(token, path, params=None, method="GET", payload=None, prefer_text=False):
            self.calls.append((method, path))
            if method == "POST":
                saved.update(payload)
                return {"id": "draft-id"}
            if path.endswith("/mailFolders/drafts"):
                return {"id": "draft-folder"}
            if path.endswith("/attachments"):
                return {"value": [{"name": a["name"], "size": len(base64.b64decode(a["contentBytes"])),
                                   "contentBytes": a["contentBytes"]} for a in saved["attachments"]]}
            return {"id": "draft-id", "isDraft": True, "parentFolderId": "draft-folder", **saved}

        params = {"building": "Azores", "unit": "3", "years": [2022], "root_id": "sample"}
        with patch.object(self.connector, "_token", return_value="token"), \
             patch("winston.outlook.graph", side_effect=graph):
            first = azores.run("job-1", params, ctx)
            replay = azores.run("job-1", params, ctx)
        self.assertEqual(first["outlook_draft"]["state"], "verified_unsent")
        self.assertEqual(_summary(first)["outlook_draft"]["state"], "verified_unsent")
        self.assertEqual(replay["outlook_draft"]["state"], "verified_unsent")
        self.assertEqual(first["sending_mailbox"], MAILBOX)
        self.assertEqual(sum(method == "POST" for method, _ in self.calls), 1)
        self.assertFalse(any(path.endswith("/send") for _, path in self.calls))


if __name__ == "__main__":
    unittest.main()
