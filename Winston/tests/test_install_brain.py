"""Putting the local models on the Pi, against a stand-in Pi: a folder tree, made-up downloads and a pretend systemctl."""
from __future__ import annotations

import hashlib
import io
import json
import os
import re
import sys
import tarfile
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / "pi"), str(ROOT / "Winston" / "tools")]
import install_brain as i  # noqa: E402
import setup_local_brain  # noqa: E402


class Laptop(unittest.TestCase):
    def test_what_is_sent(self):
        with tarfile.open(fileobj=io.BytesIO(setup_local_brain.bundle())) as tar:
            self.assertEqual(set(tar.getnames()), set(setup_local_brain.FILES))
            self.assertNotIn(b"\r\n", tar.extractfile("install_brain.py").read())

    def test_check_never_installs(self):
        with patch.object(setup_local_brain.update_pi, "find_pi", return_value="pi"), patch.object(setup_local_brain.update_pi, "ssh", return_value=0) as ssh:
            self.assertEqual(setup_local_brain.main(["--check"]), 0)
        self.assertFalse([c for c in ssh.call_args_list if "sudo" in c.args[1]])

    def test_the_model_is_only_for_this_pi(self):
        unit = (ROOT / "pi" / "winston-brain.service").read_text(encoding="utf-8")
        for line in ("--host 127.0.0.1", "IPAddressDeny=any", "User=winston-brain", "NoNewPrivileges=true"):
            self.assertIn(line, unit)

    def test_every_model_has_a_fingerprint(self):
        for address, digest, *_ in [i.LLAMA, *i.MODELS.values(), *i.EARS.values()]:
            self.assertRegex(digest, r"^[0-9a-f]{64}$")
            self.assertTrue(address.startswith("https://") and not re.search(r"/main\b|latest", address))


class Choosing(unittest.TestCase):
    def test_by_memory(self):
        self.assertEqual([i.choose(16000, 14000), i.choose(8000, 6500), i.choose(4000, 3000), i.choose(8000, 2600), i.choose(2000, 1500)], ["2b", "2b", "0.8b", "0.8b", ""])

    def test_a_wrong_file_is_thrown_away(self):
        with tempfile.TemporaryDirectory() as folder:
            target = Path(folder) / "model.gguf"
            for digest, good in (("0" * 64, False), (hashlib.sha256(b"model").hexdigest(), True)):
                with patch.object(i.urllib.request, "urlopen", return_value=io.BytesIO(b"model")):
                    if good:
                        i.fetch("https://x/model.gguf", digest, target, lambda _: None)
                    else:
                        with self.assertRaises(i.Problem):
                            i.fetch("https://x/model.gguf", digest, target, lambda _: None)
                self.assertEqual([p.name for p in Path(folder).iterdir()], ["model.gguf"] if good else [])


@unittest.skipUnless(os.name == "posix", "the Pi's half needs Linux")
class Pi(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root, self.ran, self.said = Path(folder.name), [], []
        (self.root / "opt/winston").mkdir(parents=True)
        (self.root / "etc/systemd/system").mkdir(parents=True)
        for what in (patch.object(i, "memory", return_value=(8000, 6000)), patch.object(i.shutil, "disk_usage", return_value=SimpleNamespace(free=20e9)),
                     patch.object(i.Installer, "_wait", lambda _self: self.wait())):
            what.start()
            self.addCleanup(what.stop)
        self.wait = lambda: None
        self.pi = i.Installer(self.root, get=self.get, run=self.run_, say=self.said.append)

    def get(self, url, digest, target, say):
        if target.name.endswith(".tar.gz"):
            with tarfile.open(target, "w:gz") as tar:
                info = tarfile.TarInfo("llama-b1/llama-server")
                tar.addfile(info, io.BytesIO())
        else:
            target.write_text(url)

    def run_(self, args, **_more):
        self.ran.append(" ".join(map(str, args)))
        return SimpleNamespace(returncode=0)

    def test_installing_and_removing(self):
        self.pi.apply()
        now = self.root / "opt/winston/brain/current"
        self.assertTrue((now / "llama/llama-server").exists() and (now / "model.gguf").exists())
        self.assertEqual(json.loads((now / "version.json").read_text())["model"], "2b")
        self.assertIn("MemoryMax=2600M", self.pi.unit.read_text())
        self.assertTrue((self.root / "opt/winston/ears/model/model.bin").exists() and self.pi.names.exists())
        self.pi.names.write_text("his own")
        with patch.object(i.time, "strftime", return_value="later"):
            self.pi.apply()
            with self.assertRaises(FileExistsError):       # twice in one second: the one in use stays
                self.pi.apply()
        self.assertTrue((now / "model.gguf").exists())
        self.assertEqual(self.pi.names.read_text(), "his own")
        self.pi.remove()
        self.assertFalse(self.pi.brain.exists() or self.pi.ears.exists() or self.pi.unit.exists())

    def test_a_first_try_that_fails_leaves_nothing(self):
        self.wait = lambda: (_ for _ in ()).throw(i.Problem("no answer"))
        with self.assertRaises(i.Problem):
            self.pi.apply()
        self.assertFalse(self.pi.unit.exists() or self.pi.ears.exists() or (self.pi.brain / "current").is_symlink())
        self.assertEqual(list(self.pi.brain.iterdir()), [])

    def test_a_later_try_that_fails_keeps_the_old_one(self):
        self.pi.apply()
        before = (self.pi.brain / "current").resolve()
        self.wait = lambda: (_ for _ in ()).throw(i.Problem("no answer"))
        with patch.object(i.time, "strftime", return_value="later"), self.assertRaises(i.Problem):
            self.pi.apply("0.8b")
        self.assertEqual((self.pi.brain / "current").resolve(), before)
        self.assertIn("MemoryMax=2600M", self.pi.unit.read_text())
        self.assertTrue((self.pi.ears / "model/model.bin").exists())

    def test_too_little_memory_changes_nothing(self):
        with patch.object(i, "memory", return_value=(8000, 1500)), self.assertRaises(i.Problem):
            self.pi.apply()
        self.assertFalse(self.pi.brain.exists())

    def test_it_only_touches_its_own_service(self):
        self.pi.apply()
        self.pi.remove()
        for line in self.ran:
            if line.startswith("systemctl"):
                self.assertTrue(line == "systemctl daemon-reload" or line.endswith(i.UNIT), line)


if __name__ == "__main__":
    unittest.main()
