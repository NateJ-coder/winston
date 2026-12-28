"""People I know: added only by somebody at the PC, whoever suggests them."""
import os
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

os.environ.setdefault("WINSTON_HOME", tempfile.mkdtemp(prefix="winston-people-"))
sys.path[:0] = [str(Path(__file__).resolve().parents[1]), str(Path(__file__).resolve().parents[1] / "tools")]
import send_to_pc  # noqa: E402
from winston import people  # noqa: E402
from winston.jobs import writemail  # noqa: E402

LIST = '# staff\nname,email\nZerilda Hattingh,zerilda@example.test\n"Andrew ""Andy"" Bull",andy@example.test\n'


class People(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.home = Path(folder.name)
        self.enterContext(patch.dict(os.environ, {"WINSTON_HOME": folder.name}))

    def suggest(self, text=LIST):
        (self.home / "Proposed").mkdir(exist_ok=True)
        (self.home / "Proposed" / "contacts.csv").write_text(text, encoding="utf-8")
        return [[r["name"], r["address"]] for r in people.view()["proposed"]]

    def test_a_suggestion_adds_nobody_until_he_presses_add(self):
        seen = self.suggest()
        self.assertEqual(len(seen), 2)
        self.assertEqual(writemail.book(), {})
        with self.assertRaises(writemail.Unknown):
            writemail.people("Andy")
        self.assertEqual(people.answer(True, seen), 2)
        self.assertEqual(writemail.people("Andy"), [('Andrew "Andy" Bull', "andy@example.test")])
        self.assertEqual(writemail.people("Andrew")[0][1], "andy@example.test")
        self.assertEqual(people.view()["proposed"], [])

    def test_no_is_no_and_a_list_that_changed_meanwhile_is_not_added(self):
        seen = self.suggest()
        self.suggest(LIST.replace("andy@example.test", "thief@example.test"))
        with self.assertRaises(people.Wrong):
            people.answer(True, seen)
        self.assertEqual(writemail.book(), {})
        people.answer(False, seen)
        self.assertEqual((writemail.book(), people.proposed()), ({}, []))

    def test_a_changed_address_is_shown_beside_the_old_one(self):
        people.add("Zerilda Hattingh", "old@example.test")
        self.suggest()
        self.assertEqual({r["name"]: r["now"] for r in people.proposed()}, {"Zerilda Hattingh": "old@example.test", 'Andrew "Andy" Bull': ""})
        people.remove("Zerilda Hattingh")
        self.assertEqual(writemail.book(), {})

    def test_a_list_with_anything_odd_in_it_is_not_used_at_all(self):
        for odd in ("Bob", "Bob,not an address", "Bob,b@example.test,extra", "<b>Bob</b>,b@example.test", ",b@example.test", "Bob,b@example.test\nbob,c@example.test", "",
                    "Bob,b@example.test\\nBcc: x@example.test"):
            with self.subTest(odd), self.assertRaises(people.Wrong):
                people.read_list(odd)
            self.assertEqual(self.suggest(odd), [])

    def test_sending_a_list_only_leaves_a_file_and_only_a_good_one(self):
        source, ran = self.home / "staff.csv", []
        with patch.object(send_to_pc, "ssh", side_effect=lambda host, command: ran.append(command) or 0), \
                patch.object(send_to_pc.subprocess, "run", side_effect=lambda command, **_: ran.append(command[-1]) or SimpleNamespace(returncode=0)):
            source.write_text("Bob,nonsense")
            self.assertEqual(send_to_pc.contacts("host", source), 1)
            self.assertEqual(ran, [])
            source.write_text(LIST)
            self.assertEqual(send_to_pc.contacts("host", source), 0)
        self.assertIn("mkdir", ran[0])
        self.assertTrue(ran[1].endswith("Companion/Proposed/contacts.csv"))


if __name__ == "__main__":
    unittest.main()
