"""Exercise the browser-login boundary, Windows DPAPI and the single-message limit offline."""
import json
from contextlib import closing
from pathlib import Path
import sqlite3
import sys
import tempfile
import threading
import time
import unittest
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from winston import outlook


class OutlookWelcome(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.outlook = outlook.Outlook(self.root)
        self.app = Mock()
        self.app.acquire_token_interactive.return_value = {"access_token": "synthetic"}
        self.app.acquire_token_silent_with_error.return_value = {"access_token": "synthetic"}
        self.app.get_accounts.return_value = [{"username": outlook.MAILBOX}]
        self.enterContext(patch.object(self.outlook, "_application", return_value=self.app))
        self.identity = {"id": "example", "mail": outlook.MAILBOX}
        self.graph = self.enterContext(patch.object(outlook, "graph", return_value=self.identity))

    def test_failed_or_wrong_account_never_connects(self):
        self.graph.return_value = {"id": "another", "mail": "other@example.test"}
        self.outlook._sign_in()
        self.assertEqual(self.outlook.status()["state"], "saved")
        self.assertIn("target mailbox access", self.outlook.status()["message"].lower())
        self.app.acquire_token_interactive.return_value = {"error_description": "AADSTS50011"}
        self.app.acquire_token_silent_with_error.return_value = {"error": "interaction_required"}
        self.outlook._sign_in()
        self.assertIn("AADSTS50011", self.outlook.status()["message"])
        self.assertTrue(self.outlook.cache_file.exists())

    def test_saved_account_and_pinned_sample(self):
        self.outlook._sign_in()
        self.assertEqual(outlook.Outlook(self.root).status()["state"], "saved")
        self.assertNotEqual(self.outlook.cache_file.read_bytes().strip(), b"{}")
        self.graph.reset_mock()
        item = {"id": "sample/id", "subject": "Synthetic private subject", "receivedDateTime": "2026-12-01"}
        self.graph.side_effect = [
            self.identity, {"value": [item]},
            self.identity, item,
        ]
        first = self.outlook.check_one()
        second = self.outlook.check_one()
        self.assertEqual((first["result"], second["result"]), ("indexed", "rechecked"))
        self.assertNotIn(item["subject"], json.dumps(first))
        mailbox_list = [call for call in self.graph.call_args_list
                        if "/mailFolders/inbox/messages" in call.args[1]]
        self.assertEqual(mailbox_list[0].args[2]["$top"], "1")
        self.assertTrue(self.graph.call_args.args[1].endswith("/messages/sample%2Fid"))
        with closing(sqlite3.connect(self.root / "outlook-sample.sqlite")) as db:
            self.assertEqual(db.execute("SELECT message_id FROM sample").fetchone(), (item["id"],))

    def test_missing_or_expired_signin_and_empty_inbox(self):
        with self.assertRaises(outlook.ConnectionProblem):
            self.outlook.check_one()

    def wait_for_readiness(self, expected):
        end = time.monotonic() + 9
        while time.monotonic() < end:
            state = self.outlook.status()
            if state["accounts"][0]["readiness"] == expected:
                return
            time.sleep(.02)
        self.fail(f"Warm-up did not reach {expected}")

    def test_warmup_retries_without_browser_and_connect_reuses_session(self):
        self.outlook.warm_connections()  # skipped onboarding
        self.app.acquire_token_interactive.assert_not_called()
        self.outlook._sign_in()
        self.app.acquire_token_interactive.reset_mock()
        self.graph.reset_mock()
        self.app.acquire_token_silent_with_error.side_effect = [
            {"error": "temporarily_unavailable"}, {"access_token": "synthetic"},
            {"access_token": "synthetic"},
        ]
        self.addCleanup(self.outlook.stop_warmup)
        self.outlook.warm_connections()
        self.wait_for_readiness("retrying")
        self.outlook.warm_connections()
        self.wait_for_readiness("ready")
        self.assertEqual(self.app.acquire_token_silent_with_error.call_count, 2)
        self.graph.assert_not_called()
        self.outlook.start(capabilities=["calendar_read"])
        end = time.monotonic() + 3
        while self.outlook.status()["working"] and time.monotonic() < end:
            time.sleep(.02)
        self.assertFalse(self.outlook.status()["working"])
        self.app.acquire_token_interactive.assert_not_called()
        self.assertEqual(self.outlook.status()["accounts"][0]["readiness"], "ready")

    def test_interaction_required_stays_quiet_and_disconnect_cancels_pending_refresh(self):
        self.outlook._sign_in()
        self.app.acquire_token_interactive.reset_mock()
        self.app.acquire_token_silent_with_error.return_value = {"error": "interaction_required"}
        self.outlook.warm_connections()
        self.wait_for_readiness("needs_sign_in")
        self.app.acquire_token_interactive.assert_not_called()
        entered, release = threading.Event(), threading.Event()
        def slow(*args, **kw):
            entered.set()
            release.wait(3)
            return {"access_token": "synthetic"}
        self.app.acquire_token_silent_with_error.side_effect = slow
        self.outlook.warm_connections()
        self.assertTrue(entered.wait(2))
        self.outlook.disconnect(outlook.MAILBOX)
        release.set()
        self.assertFalse(self.outlook.cache_file.exists())
        self.assertEqual(self.outlook.status()["accounts"], [])

    def test_connect_automatically_rechecks_one_item_then_skips_it_after_restart(self):
        def reply(token, path, params=None):
            if path == "/me":
                return self.identity
            self.assertEqual(params["$select"], "id,receivedDateTime")
            if path.endswith("/inbox/messages"):
                self.assertEqual(params["$top"], "1")
                return {"value": [{"id": "synthetic/1"}]}
            self.assertTrue(path.endswith("/messages/synthetic%2F1"))
            return {"id": "synthetic/1"}
        self.graph.side_effect = reply
        self.outlook.start(capabilities=["outlook_index"])
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline:
            row = self.outlook.status()["accounts"][0]
            if row.get("sample_check") == "passed":
                break
            time.sleep(.02)
        self.assertEqual(row.get("sample_check"), "passed")
        self.assertEqual(sum("/messages" in c.args[1] for c in self.graph.call_args_list), 2)
        reopened = outlook.Outlook(self.root)
        self.graph.reset_mock()
        with patch.object(reopened, "_application", return_value=self.app):
            reopened.warm_connections()
            end = time.monotonic() + 3
            while reopened.status()["accounts"][0]["readiness"] == "checking" and time.monotonic() < end:
                time.sleep(.02)
            self.assertEqual(reopened.status()["accounts"][0]["readiness"], "ready")
        self.graph.assert_not_called()
        self.assertEqual(reopened.status()["accounts"][0]["sample_check"], "passed")

    def test_zero_capabilities_never_starts_inbox_check(self):
        with self.assertRaises(outlook.ConnectionProblem):
            self.outlook.start(capabilities=[])
        self.graph.assert_not_called()

    def test_capability_registry_and_duplicate_alias(self):
        self.outlook.registry["saved-primary"] = {
            "id": "saved-primary", "mailbox": outlook.MAILBOX,
            "state": "signed_in",
            "identity": {"target_id": "same-target"},
            "capabilities": {},
        }
        self.outlook.registry.pop("saved-primary", None)
        catalog = self.outlook.catalog()
        self.assertEqual(
            {(item["label"], item["kind"]) for item in catalog["accounts"]},
            {(outlook.MAILBOX, "primary"), (outlook.SECOND_MAILBOX, "secondary")},
        )
        self.assertTrue(
            {"outlook_index", "outlook_read", "outlook_draft", "outlook_send",
             "calendar_read", "calendar_write", "onedrive", "sharepoint",
             "teams_chat", "teams_channel"}
            <= set(catalog["capabilities"])
        )
        self.assertIn("Mail.ReadBasic", catalog["capabilities"]["outlook_index"]["scopes"])
        self.assertIn("Mail.Send", catalog["capabilities"]["outlook_send"]["scopes"])
        target = {"id": "second", "mail": outlook.SECOND_MAILBOX,
                  "userPrincipalName": outlook.SECOND_MAILBOX}
        second_id = outlook._account_key(outlook.SECOND_MAILBOX)
        self.outlook.registry[second_id] = {
            "id": second_id, "mailbox": outlook.SECOND_MAILBOX,
            "state": "disconnected", "identity": {},
            "capabilities": {"outlook_index": {
                "requested": True, "resource": outlook.SECOND_MAILBOX,
                "state": "needs_consent",
                "scopes": self.outlook.scopes_for("outlook_index"),
            }},
            "message": "",
        }
        with patch.object(self.outlook, "_save_cache"), \
             patch.object(self.app, "acquire_token_interactive",
                          return_value={"access_token": "synthetic"}), \
             patch.object(outlook, "graph",
                          side_effect=[{"id": "first", "mail": "other@example.test"},
                                       target]):
            self.outlook._sign_in(
                second_id,
                self.outlook.scopes_for("outlook_index"),
            )
        self.assertIn(
            self.outlook.status()["accounts"][0]["state"],
            ("signed_in", "disconnected"),
        )
        self.outlook._sign_in()
        self.graph.side_effect = [self.identity, {"value": []}]
        self.assertEqual(self.outlook.check_one()["indexed"], 0)
        self.app.acquire_token_silent_with_error.return_value = None
        with self.assertRaises(outlook.ConnectionProblem):
            self.outlook.check_one()


if __name__ == "__main__":
    unittest.main()
