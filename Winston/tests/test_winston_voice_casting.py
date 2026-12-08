"""Original voice casting through synthetic provider responses only."""
from __future__ import annotations

import base64
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch


ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "pi"))
import winston_voice_casting as casting
import winston_voices as voices


class VoiceCastingTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory(prefix="winston-original-voices-")
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        self.tone = self.root / "source.mp3"
        subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i",
                        "sine=frequency=440:duration=1", "-y", str(self.tone)], check=True)
        self.preview = {
            "text": voices.design_payload("Fireside")["text"],
            "previews": [{"generated_voice_id": "preview-1",
                          "audio_base_64": base64.b64encode(self.tone.read_bytes()).decode("ascii")}],
        }
        self.account = {"identity": "fake-account", "remaining": 1000, "slots": 4, "edits": 4}
        self.cache = self.root / "cache"
        self.options = {"max_credits": 200, "request_ceiling": 100, "entitlement_confirmed": True}

    def cast(self, slot="Fireside"):
        return casting.cast(self.cache, "fake-key", slot, **self.options)

    def test_create_and_replay_without_repeating_provider_mutations(self):
        with patch.object(casting, "account", return_value=self.account), \
                patch.object(casting, "post_json", side_effect=[self.preview, {"voice_id": "voice-1"}]) as post:
            result = self.cast()
            replay = self.cast()
        self.assertEqual(result["state"], "complete")
        self.assertEqual(result["voice_id"], "voice-1")
        self.assertEqual(result["sha256"], replay["sha256"])
        self.assertEqual([call.args[0] for call in post.call_args_list],
                         ["/text-to-voice/design", "/text-to-voice"])
        self.assertEqual(post.call_args_list[1].args[2]["generated_voice_id"], "preview-1")
        with patch.object(casting, "account") as account, patch.object(casting, "post_json") as offline:
            catalog = casting.local_catalog(self.cache)
            self.assertEqual(catalog["playable"], 1)
            self.assertTrue(catalog["voices"][0]["playable"])
            self.assertTrue(casting.cached_preview(self.cache, "voice-1").is_file())
            with self.assertRaisesRegex(ValueError, "not in"):
                casting.cached_preview(self.cache, "unknown")
            account.assert_not_called()
            offline.assert_not_called()

    def test_ambiguous_design_or_save_is_never_repeated(self):
        for failing_call in (0, 1):
            with self.subTest(failing_call=failing_call), tempfile.TemporaryDirectory() as directory:
                self.cache = Path(directory)
                responses = ([OSError("lost response")] if failing_call == 0 else
                             [self.preview, OSError("lost response")])
                with patch.object(casting, "account", return_value=self.account), \
                        patch.object(casting, "post_json", side_effect=responses) as post:
                    with self.assertRaises(OSError):
                        self.cast()
                    calls = post.call_count
                    with self.assertRaisesRegex(ValueError, "reconciliation"):
                        self.cast()
                    with self.assertRaisesRegex(ValueError, "reconciliation"):
                        self.cast("Dry Wit")
                    self.assertEqual(post.call_count, calls)

    def test_changed_preview_blocks_reuse(self):
        with patch.object(casting, "account", return_value=self.account), \
                patch.object(casting, "post_json", side_effect=[self.preview, {"voice_id": "voice-1"}]) as post:
            self.cast()
            (self.cache / "clips" / "fireside.mp3").write_bytes(b"not audio")
            with self.assertRaises(ValueError):
                self.cast()
            with self.assertRaises(ValueError):
                casting.local_catalog(self.cache)
            self.assertEqual(post.call_count, 2)

    def test_duplicate_decoded_audio_is_not_saved_as_another_voice(self):
        preview_two = {"text": self.preview["text"], "previews": [{
            "generated_voice_id": "preview-2", "audio_base_64": self.preview["previews"][0]["audio_base_64"],
        }]}
        with patch.object(casting, "account", return_value=self.account), \
                patch.object(casting, "post_json", side_effect=[self.preview, {"voice_id": "voice-1"}, preview_two]) as post:
            self.cast()
            with self.assertRaisesRegex(ValueError, "duplicates"):
                self.cast("Dry Wit")
            self.assertEqual(post.call_count, 3)
            with self.assertRaisesRegex(ValueError, "reconciliation"):
                self.cast("Dry Wit")
            self.assertEqual(post.call_count, 3)

    def test_budget_reservation_survives_provider_usage_reset(self):
        self.options["max_credits"] = 100
        with patch.object(casting, "account", return_value=self.account), \
                patch.object(casting, "post_json", side_effect=[self.preview, {"voice_id": "voice-1"}]) as post:
            self.cast()
            with self.assertRaisesRegex(ValueError, "budget"):
                self.cast("Dry Wit")
            self.assertEqual(post.call_count, 2)

    def test_usage_above_request_ceiling_blocks_all_further_requests(self):
        used = {**self.account, "remaining": 899}
        with patch.object(casting, "account", side_effect=[self.account, used, used]), \
                patch.object(casting, "post_json", return_value=self.preview) as post:
            with self.assertRaisesRegex(ValueError, "exceeded"):
                self.cast()
            with self.assertRaisesRegex(ValueError, "budget needs operator reconciliation"):
                self.cast("Dry Wit")
            self.assertEqual(post.call_count, 1)

    def test_provider_outage_before_save_retains_preview(self):
        with patch.object(casting, "account", side_effect=[self.account, OSError("offline")]), \
                patch.object(casting, "post_json", return_value=self.preview) as post:
            with self.assertRaises(OSError):
                self.cast()
            self.assertEqual(post.call_count, 1)
        with patch.object(casting, "account", return_value=self.account), \
                patch.object(casting, "post_json", return_value={"voice_id": "voice-1"}) as post:
            self.assertEqual(self.cast()["state"], "complete")
            self.assertEqual(post.call_args.args[0], "/text-to-voice")

    def test_missing_approval_budget_and_stale_lock_fail_before_requests(self):
        self.options["entitlement_confirmed"] = False
        with patch.object(casting, "account") as account, patch.object(casting, "post_json") as post:
            with self.assertRaisesRegex(ValueError, "entitlement"):
                self.cast()
            self.options["entitlement_confirmed"] = True
            self.options["request_ceiling"] = 201
            with self.assertRaisesRegex(ValueError, "budget"):
                self.cast()
            self.options["request_ceiling"] = 100
            self.cache.mkdir()
            (self.cache / ".casting-lock").mkdir()
            with self.assertRaisesRegex(ValueError, "locked"):
                self.cast()
            account.assert_not_called()
            post.assert_not_called()

    def test_overage_must_be_explicitly_disabled(self):
        subscription = {"character_count": 1, "character_limit": 1000,
                        "voice_slots_used": 0, "voice_limit": 12, "voice_add_edit_counter": 0,
                        "max_voice_add_edits": 12, "status": "active"}
        user = {"user_id": "synthetic", "workspace_id": "synthetic", "subscription": subscription}
        with patch.object(voices, "request_json", return_value=user):
            for value in (None, "unlimited", 1, False):
                subscription["max_credit_limit_extension"] = value
                with self.subTest(value=value), self.assertRaisesRegex(ValueError, "overage"):
                    casting.account("fake-key")
            subscription["max_credit_limit_extension"] = 0
            self.assertEqual(casting.account("fake-key")["slots"], 12)


if __name__ == "__main__":
    unittest.main()
