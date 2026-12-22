"""Everything the app imports is on the install list, so a fresh build has it too.

The working .venv can hold a package nobody listed. Then all the tests pass here and the built app doesn't start.
"""
from __future__ import annotations

import ast
import re
import sys
import unittest
from importlib.metadata import packages_distributions
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OURS = {"winston", "winston_core"}
MADE_BY_WINDOWS = {"comtypes.gen"}
BELONGS_TO = {"win32con": ["pywin32"]}        # pywin32 doesn't say so itself


def imported() -> dict:
    found = {}
    for path in [*(ROOT / "winston").rglob("*.py"), *(ROOT.parent / "core" / "winston_core").rglob("*.py")]:
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            names = [a.name for a in node.names] if isinstance(node, ast.Import) else [node.module] if isinstance(node, ast.ImportFrom) and node.module and not node.level else []
            for name in names:
                if name not in MADE_BY_WINDOWS:
                    found.setdefault(name.split(".")[0], path.name)
    return found


class RequirementTests(unittest.TestCase):
    def test_every_import_is_on_the_install_list(self):
        plain = lambda name: re.sub(r"[-_.]+", "-", name).casefold()
        listed = {plain(line.split("==")[0]) for line in (ROOT / "requirements-runtime.txt").read_text(encoding="utf-8").splitlines()
                  if line.strip() and not line.startswith(("#", "-"))}
        owners = packages_distributions()
        missing = {name: where for name, where in imported().items()
                   if name not in sys.stdlib_module_names and name not in OURS
                   and not {plain(d) for d in BELONGS_TO.get(name) or owners.get(name, [name])} & listed}
        self.assertEqual(missing, {}, "add these to requirements-runtime.txt")


if __name__ == "__main__":
    unittest.main()
