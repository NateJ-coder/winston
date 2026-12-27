"""Replacing the ElevenLabs key: tried first, never shown, and one that doesn't work changes nothing. ElevenLabs is a stand-in."""
import io
import json
import sys
import tempfile
import unittest
import urllib.error
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "pi"))
import replace_voice_key as r  # noqa: E402

KEY = "sk_" + "a1" * 24


def service(**refuses):
    def opener(request, timeout):
        what = request.full_url.rsplit("/", 1)[1]
        if what in refuses:
            code, said = refuses[what]
            raise urllib.error.HTTPError("u", code, "no", {}, io.BytesIO(json.dumps({"detail": {"code": said}}).encode()))
        return io.BytesIO(b"{}")
    return opener


class Key(unittest.TestCase):
    def test_paste_marks_go_and_half_a_key_is_refused(self):
        self.assertEqual(r.tidy(f"\x1b[200~{KEY}\x1b[201~ "), KEY)
        for bad in ("", "sk_short", KEY + " x", "\x1b[A" + KEY):
            with self.assertRaises(r.Problem):
                r.tidy(bad)

    def test_it_is_tried_first(self):
        self.assertEqual(r.try_out(KEY, service()), [])
        self.assertEqual(r.try_out(KEY, service(**{"speech-to-text": (401, "missing_permissions")})), ["Speech to Text"])
        self.assertEqual(r.try_out(KEY, service(**{"speech-to-text": (400, "audio_too_short")})), [])
        with self.assertRaisesRegex(r.Problem, "invalid_api_key") as wrong:
            r.try_out(KEY, service(models=(400, "invalid_api_key")))
        self.assertNotIn(KEY, str(wrong.exception))
        with self.assertRaisesRegex(r.Problem, "may not read Voices"):
            r.try_out(KEY, service(voices=(401, "missing_permissions")))

    def test_which_key_is_there(self):
        with tempfile.TemporaryDirectory() as folder:
            place = Path(folder) / r.NAME
            self.assertIn("no ElevenLabs key", r.present(place))
            place.write_text("x")
            reads = lambda text: lambda *a, **k: type("Done", (), {"stdout": text.encode()})
            said = r.present(place, reads(KEY + "0c89"), service(voices=(401, "missing_permissions")))
            self.assertIn("ends in 0c89", said)
            self.assertIn("models: it may read them", said)
            self.assertIn("voices: ElevenLabs says missing_permissions", said)
            self.assertNotIn(KEY[:12], said)
            self.assertIn("odd characters", r.present(place, reads("\x1b[200~" + KEY), service()))

    def test_the_old_one_stays_when_keeping_fails(self):
        with tempfile.TemporaryDirectory() as folder:
            place = Path(folder) / r.NAME
            place.write_text("old")

            def run(command, **more):
                if command[1] == "encrypt":
                    self.assertNotIn(KEY, " ".join(command))
                    Path(command[-1]).write_text("new")
                elif run.fails:
                    raise r.subprocess.CalledProcessError(1, "x")
            run.fails = True
            with self.assertRaises(r.subprocess.CalledProcessError):
                r.keep(KEY, place, run)
            self.assertEqual(place.read_text(), "old")
            run.fails = False
            r.keep(KEY, place, run)
            self.assertEqual(place.read_text(), "new")


if __name__ == "__main__":
    unittest.main()
