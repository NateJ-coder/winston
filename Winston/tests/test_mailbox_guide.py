"""Winston walks him through adding the fuzio.co.za and the Proton mailbox. He never types or asks for a password himself."""
import ssl
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "Winston"))
from winston import mailbox, settingshelp  # noqa: E402
from winston.jobs import reading  # noqa: E402

PAGE = (ROOT / "Winston" / "winston" / "ui" / "index.html").read_text(encoding="utf-8")


class Guide(unittest.TestCase):
    def test_the_steps_use_the_words_that_are_on_the_settings_page(self):
        for kind in ("fuzio", "proton"):
            said = settingshelp.mailbox_guide(kind)
            for label in ("Other mailboxes", "Add a mailbox", "Winston may read this", "Add this mailbox"):
                self.assertIn(label, said, (kind, label))
                self.assertIn(label, PAGE, label)
        self.assertIn("fuzio.co.za", settingshelp.mailbox_guide("fuzio"))
        proton = settingshelp.mailbox_guide("proton")
        for label in ("Proton Mail, through the Bridge on this PC", "Choose the Bridge’s certificate"):
            self.assertIn(label, proton)
            self.assertIn(label, PAGE)
        self.assertLess(proton.index("Proton Mail Bridge on this PC first"), proton.index("Add a mailbox"))

    def test_he_types_the_password_himself_and_winston_never_asks_for_it(self):
        for kind in ("fuzio", "proton", ""):
            said = settingshelp.mailbox_guide(kind).casefold()
            self.assertIn("yourself", said)
            for bad in ("tell me your password", "send me", "say your password", "type it here", "whatsapp me"):
                self.assertNotIn(bad, said)
        self.assertIn("not your proton password", settingshelp.mailbox_guide("proton").casefold())

    def test_open_that_setting_then_opens_the_card_where_a_mailbox_is_added(self):
        app = SimpleNamespace(blocked_setting="", shown=[])
        app.show_setting = app.shown.append
        settingshelp.mailbox_guide("fuzio", app)
        settingshelp.open_last(app)
        self.assertEqual(app.shown, ["microsoft"])

    def test_asking_for_a_mailbox_that_is_not_added_gets_the_steps_and_remembers_the_card(self):
        asked = []
        boxes = SimpleNamespace(find=lambda said: None)
        store = SimpleNamespace(enqueue_desktop_request=lambda mark, kind, payload: asked.append((kind, payload)))
        ctx = SimpleNamespace(w=SimpleNamespace(cfg=None, m365=None, store=store), step=lambda *a, **k: None)
        with patch.object(mailbox, "here", lambda cfg: boxes):
            for words, wanted in (("my proton mail", "Proton Mail Bridge"), ("the fuzio one", "fuzio.co.za")):
                answer = reading.run_mail("j1", {"mailbox": words, "want": "list"}, ctx)
                self.assertIn("isn’t added yet", answer["headline"])
                self.assertIn(wanted, answer["headline"])
        self.assertEqual(asked[0], ("blocked_setting", {"card": "microsoft"}))


class Trust(unittest.TestCase):
    def test_the_company_host_is_checked_the_way_windows_checks_it_and_never_unchecked(self):
        context = mailbox.system_context()
        self.assertEqual(context.verify_mode, ssl.CERT_REQUIRED)
        self.assertTrue(context.check_hostname)
        self.assertIn("truststore", (ROOT / "Winston" / "requirements-runtime.txt").read_text())


if __name__ == "__main__":
    unittest.main()
