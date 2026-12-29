"""Where Winston may look on the PC: several folders chosen by his dad, never Windows' or programs' own, and never a bare "can't find"."""
import os
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "Winston"))
from winston import paths, reach  # noqa: E402

PAGE = (ROOT / "Winston" / "winston" / "ui" / "index.html").read_text(encoding="utf-8")


class Folders(unittest.TestCase):
    def test_the_usual_folders_are_offered_only_where_they_exist(self):
        with tempfile.TemporaryDirectory() as home:
            for name in ("Documents", "Downloads", "OneDrive"):
                (Path(home) / name).mkdir()
            self.assertEqual([folder.name for folder in reach.usual(home)], ["Documents", "Downloads", "OneDrive"])

    def test_windows_programs_keys_and_whole_drives_are_never_added(self):
        with tempfile.TemporaryDirectory() as home:
            home = Path(home)
            for name in ("Documents", ".ssh", "AppData/Local/Winston", "Windows/System32", "Program Files/App"):
                (home / name).mkdir(parents=True)
            places = {"SystemRoot": "Windows", "ProgramFiles": "Program Files", "ProgramFiles(x86)": "Program Files", "ProgramData": "ProgramData",
                      "APPDATA": "AppData/Roaming", "LOCALAPPDATA": "AppData/Local"}
            with patch.dict(os.environ, {name: str(home / place) for name, place in places.items()}):
                self.assertEqual(reach.refuse(home / "Documents", home), "")
                for bad in (home, home / ".ssh", home / "AppData" / "Local" / "Winston", home / "Windows" / "System32", home / "Program Files" / "App", home / "missing", Path(home.anchor)):
                    self.assertTrue(reach.refuse(bad, home), bad)

    def test_each_folder_gets_its_own_name_and_the_first_keeps_its_old_one(self):
        roots = {"sample": {}}
        first = reach.name_for("C:/Users/x/Documents", roots)
        roots[first] = {}
        self.assertEqual((first, reach.name_for("D:/Work/Documents", roots), reach.name_for("C:/x/sample", roots)), ("documents", "documents-2", "sample-2"))

    def test_the_page_offers_more_than_one_folder(self):
        for label in ("Add another folder", "Add Documents, Desktop, Downloads and OneDrive", "as many as you like"):
            self.assertIn(label, PAGE)
        self.assertNotIn("I only look in the folder you choose,", PAGE)


class NotFound(unittest.TestCase):
    def test_he_says_where_he_looked_what_he_was_not_given_and_how_to_give_more(self):
        said = reach.not_found(["Documents", "Fuzio"])
        for part in ("I looked in Documents and Fuzio.", "any other folder on this PC", "OneDrive online, SharePoint or Teams", "open that setting"):
            self.assertIn(part, said)
        self.assertIn("haven’t been given any folder", reach.not_found([]))

    def test_a_search_that_finds_nothing_never_ends_in_a_bare_no(self):
        from winston.jobs import files
        asked = []
        ctx = SimpleNamespace(w=SimpleNamespace(store=SimpleNamespace(enqueue_desktop_request=lambda mark, kind, payload: asked.append((kind, payload)))))
        said = files._nowhere("j1", ctx, ["C:/Users/x/Documents"])
        self.assertIn("I looked in Documents.", said)
        self.assertEqual(asked, [("blocked_setting", {"card": "files"})])          # "open that setting" then opens Your documents


class Kept(unittest.TestCase):
    def test_his_settings_and_keys_live_outside_the_build_so_a_new_build_keeps_them(self):
        with tempfile.TemporaryDirectory() as local:
            env = {k: v for k, v in os.environ.items() if k != "WINSTON_HOME"} | {"LOCALAPPDATA": local}
            with patch.dict(os.environ, env, clear=True):
                here = paths.data_dir()
            self.assertIn("Companion", here.parts)
            self.assertNotIn("Releases", here.parts)


if __name__ == "__main__":
    unittest.main()
