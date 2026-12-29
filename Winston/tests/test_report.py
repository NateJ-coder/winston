"""Nate's fault record: what goes in, and above all what never does."""
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock

HERE = Path(__file__).resolve().parent
os.environ["WINSTON_HOME"] = tempfile.mkdtemp(prefix="winston-report-")
sys.path[:0] = [str(HERE.parent), str(HERE.parents[1] / "pi"), str(HERE.parents[1] / "core")]

from winston import paths, report  # noqa: E402

PLANTED = ("antonio@sectionalts.co", "+27 82 555 0199", "Levy statement for unit twelve", "C:\\Users\\craig\\Documents\\Azores\\levies.pdf",
           "sk-ant-abcdefghijklmnopqrstuvwx", "HX8f3439bb83708365bf35f612baceab15", "the geyser at Genesis burst")


class Report(unittest.TestCase):
    def setUp(self):
        for old in report.folder().glob("*"):
            old.unlink()
        self.cfg = {"welcome_complete": True, "share_setup": False, "welcome_settings": {"name": "Craige", "about": "I like short answers", "manner": "butler"},
                    "touch_shortcuts": {"one": "listen_toggle"}, "idle_minutes": 15}
        report.WORKER = Mock(cfg=self.cfg, state={"code": "connected"}, resting=False)
        self.addCleanup(setattr, report, "WORKER", None)

    def text(self):
        return "".join(p.read_text(encoding="utf-8") for p in report.folder().glob("*"))

    def test_a_line_is_a_kind_and_a_reason(self):
        report.add("warn", "Rejected job job-1: Looking at your screen is switched off.")
        line = next(report.folder().glob("????-??-??.txt")).read_text(encoding="utf-8")
        self.assertRegex(line, r"^\d\d:\d\d:\d\d warn: Rejected job job-1: Looking at your screen is switched off\.\n$")

    def test_nothing_of_his_reaches_it(self):
        report.add("warn", f'Email to {PLANTED[0]} failed: "{PLANTED[2]}" from {PLANTED[1]} at {PLANTED[3]} with {PLANTED[4]} and {PLANTED[5]}; he said “{PLANTED[6]}”')
        written = self.text()
        for secret in PLANTED:
            self.assertNotIn(secret, written)
        self.assertIn("[address]", written)
        self.assertIn("[words]", written)

    def test_his_choices_come_along_only_with_his_tick(self):
        report.add("warn", "x")
        kept = json.loads((report.folder() / "summary.json").read_text(encoding="utf-8"))
        self.assertEqual((kept["welcome_finished"], kept["desk_unit"]["link"]), (True, "connected"))
        self.assertNotIn("his_choices", kept)
        self.assertNotIn("I like short answers", self.text())
        self.cfg["share_setup"] = True
        report.write_summary()
        self.assertEqual(json.loads((report.folder() / "summary.json").read_text(encoding="utf-8"))["his_choices"]["about"], "I like short answers")

    def test_old_days_go_and_a_fault_in_writing_never_stops_him(self):
        (report.folder() / "2026-01-01.txt").write_text("old", encoding="utf-8")
        report.add("warn", "today")
        self.assertFalse((report.folder() / "2026-01-01.txt").exists())
        report.WORKER = object()
        report.add("warn", "still fine")              # no cfg at all: the line is written, nothing is raised
        self.assertIn("still fine", self.text())

    def test_it_sits_beside_his_other_data_and_the_tick_is_off_and_his_alone(self):
        from winston import preferences
        self.assertEqual(report.folder(), paths.sub("Report"))
        tick = preferences.BY_KEY["share_setup"]
        self.assertEqual((tick.default, tick.guarded), ("off", True))


if __name__ == "__main__":
    unittest.main()
